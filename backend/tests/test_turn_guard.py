"""turn_guard: every event of a turn, judged against the whole conversation.

`answer_guard` holds the two §6c rules; this module decides what they are
applied to. Each test is a way paper text or an unretrieved citation reached
a browser past a guard that looked at one text of one turn (found 2026-12-27).
"""

import json
import sqlite3

import pytest

from askrag import telemetry
from askrag.agent.loop import AgentEvent, EventKind
from askrag.api.turn_guard import FAILED_STEP, TurnGuard
from askrag.config import Settings
from askrag.traces import Citation, ToolCallRecord

PAPER = "2505.09388"
# 200 distinct words, so any run of them is verbatim overlap and nothing else.
PASSAGE = " ".join(f"alpha{i}" for i in range(200))
READ = ToolCallRecord(name="read_paper", args={"paper_id": PAPER}, ok=True)


@pytest.fixture
def settings(tmp_path):
    conn = sqlite3.connect(tmp_path / "corpus.db")
    conn.execute("CREATE TABLE chunks (chunk_id TEXT, paper_id TEXT, text TEXT)")
    conn.execute("INSERT INTO chunks VALUES (?, ?, ?)", (f"{PAPER}#0", PAPER, PASSAGE))
    conn.commit()
    conn.close()
    return Settings(corpus_dir=tmp_path, _env_file=None)  # ty: ignore[unknown-argument]


def words(start: int, count: int) -> str:
    return " ".join(PASSAGE.split()[start : start + count])


def passage_words(value: object) -> int:
    """How many words of the passage a payload carries, wherever they sit."""
    return json.dumps(value).count("alpha")


def text(body: str, tool_calls=()) -> AgentEvent:
    return AgentEvent(EventKind.TEXT, {"text": body, "tool_calls": tuple(tool_calls)})


def tool_call(name: str, args: dict, tool_calls=()) -> AgentEvent:
    return AgentEvent(
        EventKind.TOOL_CALL, {"name": name, "args": args, "tool_calls": tuple(tool_calls)}
    )


def tool_result(name: str, *, ok: bool, error: str | None = None) -> AgentEvent:
    return AgentEvent(
        EventKind.TOOL_RESULT, {"name": name, "ok": ok, "error": error, "tool_calls": ()}
    )


# --- the conversation, not the turn ----------------------------------------


def test_text_read_in_an_earlier_turn_is_still_capped(settings):
    """The hole: the paper stays in the model's context, so the next turn can
    print it without calling a tool."""
    guard = TurnGuard(settings=settings, prior=(READ,))
    out = guard.apply(text(PASSAGE))
    assert passage_words(out.data["text"]) == settings.quote_max_words


def test_a_paper_found_in_an_earlier_turn_may_still_be_cited(settings):
    found = ToolCallRecord(
        name="search_corpus", args={"query": "q"}, ok=True, citations=(Citation(PAPER, "c"),)
    )
    guard = TurnGuard(settings=settings, prior=(found,))
    out = guard.apply(text(f"That was arXiv:{PAPER}."))
    assert out.data["text"] == f"That was arXiv:{PAPER}."


def test_an_id_no_turn_retrieved_is_still_stripped(settings):
    guard = TurnGuard(settings=settings, prior=(READ,))
    assert "1234.56789" not in guard.apply(text("See arXiv:1234.56789.")).data["text"]


# --- one quote budget per answer -------------------------------------------


def test_the_quote_count_carries_across_the_texts_of_one_answer(settings):
    """A turn writes one text per step, up to nine. Restarting the count at
    each let every one of them spend three more quotes."""
    guard = TurnGuard(settings=settings)
    shipped = [
        passage_words(guard.apply(text(f'It says "{words(i * 30, 20)}".', (READ,))).data["text"])
        for i in range(5)
    ]
    assert shipped == [20, 20, 20, 0, 0]


def test_a_new_turn_gets_a_new_quote_budget(settings):
    for _ in range(2):
        guard = TurnGuard(settings=settings, prior=(READ,))
        assert passage_words(guard.apply(text(f'"{words(0, 20)}"')).data["text"]) == 20


# --- tool arguments ---------------------------------------------------------


def test_paper_text_in_a_search_query_is_capped(settings):
    guard = TurnGuard(settings=settings, prior=(READ,))
    out = guard.apply(tool_call("search_corpus", {"query": PASSAGE, "k": 5}))
    assert passage_words(out.data["args"]) == settings.quote_max_words
    assert out.data["args"]["k"] == 5


def test_quotes_in_arguments_spend_the_answers_budget(settings):
    guard = TurnGuard(settings=settings, prior=(READ,))
    for i in range(3):
        guard.apply(tool_call("search_corpus", {"query": words(i * 30, 20)}))
    assert passage_words(guard.apply(text(words(120, 20))).data["text"]) == 0


@pytest.mark.parametrize(
    "args",
    [
        {"op": "corpus_stats", "note": PASSAGE},  # a field the schema has no room for
        {"op": "corpus_stats", PASSAGE: 1},  # the text as a key
        {"op": PASSAGE},
        {"op": "corpus_stats", "words": PASSAGE.split()},  # one word per string
        {"op": "corpus_stats", "deep": {"er": [PASSAGE]}},
    ],
)
def test_arguments_the_schema_refuses_never_reach_the_browser(settings, args):
    guard = TurnGuard(settings=settings, prior=(READ,))
    assert guard.apply(tool_call("query_metadata", args)).data["args"] == {}


def test_a_tool_that_does_not_exist_is_not_named(settings):
    guard = TurnGuard(settings=settings)
    out = guard.apply(tool_call("alpha1_alpha2", {"x": PASSAGE}))
    assert (out.data["name"], out.data["args"]) == ("unknown", {})
    assert guard.apply(tool_result("alpha1_alpha2", ok=False, error="x")).data["name"] == "unknown"


def test_ordinary_arguments_pass_through_unchanged(settings):
    """`drive_ui` args are acted on, and a paper id asked for before it is
    retrieved is a request, not a citation: neither may be rewritten."""
    guard = TurnGuard(settings=settings)
    for name, args in [
        ("search_corpus", {"query": "speculative decoding", "category": "cs.CL"}),
        ("read_paper", {"paper_id": "2401.00001", "page_start": 2}),
        ("query_metadata", {"op": "count_papers", "group_by": "year"}),
        ("drive_ui", {"action": "goto_page", "paper_id": "2401.00001", "page": 3}),
    ]:
        assert guard.apply(tool_call(name, args)).data["args"] == args


# --- tool errors ------------------------------------------------------------


def test_a_tool_error_reaches_the_browser_as_one_fixed_sentence(settings):
    """Tool errors quote what the model sent (`no paper with id '...'`), in
    repr form, where escapes hide a verbatim run from the overlap check."""
    guard = TurnGuard(settings=settings, prior=(READ,))
    out = guard.apply(tool_result("read_paper", ok=False, error=f"no paper with id {PASSAGE!r}"))
    assert out.data["error"] == FAILED_STEP
    assert guard.apply(tool_result("read_paper", ok=True)).data["error"] is None


def test_an_unreadable_corpus_still_verifies_citations(tmp_path):
    """The recorded partial-open: quote caps need corpus.db, ids do not."""
    guard = TurnGuard(settings=Settings(corpus_dir=tmp_path / "absent", _env_file=None))  # ty: ignore[unknown-argument]
    assert "1234.56789" not in guard.apply(text("See arXiv:1234.56789.")).data["text"]


# --- what a trace may hold: the browser's version, never the model's ---------------


@pytest.fixture
def traced(settings, capsys):
    """Runs events inside one span and gives back the spans they left."""
    telemetry.init(settings, force=True)

    def run(*events):
        guard = TurnGuard(settings=settings)
        with telemetry.get_tracer("test").start_as_current_span("turn"):
            for event in events:
                guard.apply(event)
        lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
        return {line["name"]: line["attributes"] for line in lines if line["type"] == "span"}

    yield run
    telemetry.shutdown()


def test_a_traced_answer_is_the_capped_one(traced, settings):
    spans = traced(text(f"It says {words(0, 120)}.", [READ]))
    shown = spans["turn"]["gen_ai.output.messages"]
    assert "It says" in shown
    assert 0 < passage_words(shown) <= settings.quote_max_words


def test_traced_arguments_are_the_capped_ones(traced, settings):
    spans = traced(tool_call("search_corpus", {"query": words(0, 120)}, [READ]))
    shown = spans["turn"]["gen_ai.tool.call.arguments"]
    assert 0 < passage_words(shown) <= settings.quote_max_words


def test_arguments_the_tool_refuses_are_not_traced(traced):
    spans = traced(tool_call("search_corpus", {"query": "q", "note": words(0, 120)}, [READ]))
    assert spans["turn"]["gen_ai.tool.call.arguments"] == "{}"


def test_a_trace_says_what_the_boundary_took_out(traced):
    spans = traced(text(f"See 2401.99999. {words(0, 120)}", [READ]))
    guard = spans["askrag.guard.answer"]
    assert guard["askrag.stripped_ids"] == ["2401.99999"]
    assert guard["askrag.capped_quotes"] == 1
    assert passage_words(guard) == 0


def test_the_last_text_written_on_a_span_is_the_one_it_keeps(traced):
    spans = traced(text("Let me look."), text("Here it is."))
    assert "Here it is." in spans["turn"]["gen_ai.output.messages"]
    assert "Let me look." not in spans["turn"]["gen_ai.output.messages"]

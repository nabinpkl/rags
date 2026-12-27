"""turn_trace: one question is one trace (D15, amendment 2026-12-27).

Read back from the JSON lines on stdout, which carry the same spans a collector
gets. What may never be in one is tested where the text comes from
(test_turn_guard.py) and on the wire (test_routes_chat.py).
"""

import json
from dataclasses import dataclass

import pytest

from askrag import telemetry, traces
from askrag.agent import loop, turn_trace
from askrag.config import Settings
from askrag.tools import registry
from askrag.traces import Citation


@dataclass
class Usage:
    input_tokens: int
    output_tokens: int
    cache_read_input_tokens: int | None = None
    cache_creation_input_tokens: int | None = None


@dataclass
class Text:
    text: str
    type: str = "text"


@dataclass
class ToolUse:
    id: str
    name: str
    input: dict
    type: str = "tool_use"


@dataclass
class Response:
    content: list
    stop_reason: str
    usage: Usage


class Scripted:
    model = "claude-haiku-5-5"

    def __init__(self, *responses):
        self._responses = list(responses)

    def create(self, *, system, messages, tools):
        response = self._responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


@dataclass
class Passage:
    doc_id: str
    chunk_id: str


class Found:
    usd = 0.001

    def __init__(self, *passages):
        self.chunks = passages

    def to_model_payload(self):
        return {"text": "what the paper says"}


def asks_for(name="search_corpus", args=None, usage=None):
    return Response(
        [ToolUse("call-1", name, args or {"query": "decoding"})],
        "tool_use",
        usage or Usage(1000, 20),
    )


def says(text="Two papers do.", usage=None):
    return Response([Text(text)], "end_turn", usage or Usage(1200, 30))


@pytest.fixture
def settings(tmp_path):
    yield Settings(traces_db_path=tmp_path / "traces.db", _env_file=None)  # ty: ignore[unknown-argument]
    telemetry.shutdown()


@pytest.fixture
def search(monkeypatch):
    found = Found(
        Passage("2505.09388", "a#1"), Passage("2505.09388", "a#2"), Passage("2601.1", "b")
    )
    monkeypatch.setattr(registry, "dispatch", lambda name, args, *, scope=None: found)


def ask(settings, *responses, session_id="s1", question="Which papers do it?", on_event=None):
    # Here and not in a fixture: pytest swaps stdout between setup and the test,
    # and the log handler writes to the one it was given.
    telemetry.init(settings, force=True)
    return loop.run_turn(
        [],
        question,
        session_id=session_id,
        ip="203.0.113.9",
        client=Scripted(*responses),
        settings=settings,
        on_event=on_event or (lambda event: None),
    )


def spans(capsys) -> list[dict]:
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    return [line for line in lines if line["type"] == "span"]


def test_a_question_is_one_trace_with_each_step_under_it(settings, search, capsys):
    ask(settings, asks_for(), says())
    got = spans(capsys)
    root = next(s for s in got if s["name"] == "invoke_agent askrag")
    assert "parent_span_id" not in root
    children = [s for s in got if s is not root]
    assert [s["name"] for s in children] == [
        "chat claude-haiku-5-5",
        "execute_tool search_corpus",
        "chat claude-haiku-5-5",
    ]
    assert {s["parent_span_id"] for s in children} == {root["span_id"]}
    assert {s["trace_id"] for s in got} == {root["trace_id"]}


def test_the_question_says_how_it_ended_and_where_its_record_is(settings, search, capsys):
    result = ask(settings, asks_for(), says(), session_id="abc")
    root = next(s for s in spans(capsys) if s["name"] == "invoke_agent askrag")
    at = root["attributes"]
    assert root["status"] == "OK"
    assert at["gen_ai.conversation.id"] == "abc"
    assert "Which papers do it?" in at["gen_ai.input.messages"]
    assert at["askrag.stop_reason"] == "end_turn"
    assert at["askrag.run_id"] == result.run_id
    assert at["askrag.cost_usd"] == pytest.approx(result.cost_usd)
    assert at["askrag.model_calls"] == 2


def test_a_capped_question_says_which_cap(settings, search, capsys):
    capped = settings.model_copy(update={"max_tool_steps_per_message": 1})
    ask(capped, asks_for(), asks_for(), says())
    root = next(s for s in spans(capsys) if s["name"] == "invoke_agent askrag")
    assert root["attributes"]["askrag.stop_reason"] == "step_cap"


def test_model_calls_carry_every_token_tier_and_their_own_cost(settings, search, capsys):
    result = ask(settings, asks_for(usage=Usage(100, 20, 3000, 500)), says(usage=Usage(400, 30)))
    first, second = [s["attributes"] for s in spans(capsys) if s["name"].startswith("chat ")]
    # The GenAI names count cached tokens inside the input total.
    assert first["gen_ai.usage.input_tokens"] == 3600
    assert first["gen_ai.usage.cache_read.input_tokens"] == 3000
    assert first["gen_ai.usage.cache_creation.input_tokens"] == 500
    assert first["gen_ai.usage.output_tokens"] == 20
    assert first["gen_ai.response.finish_reasons"] == ["tool_use"]
    # What the calls and the tools cost is what the question cost.
    assert first["gen_ai.usage.cost"] + second["gen_ai.usage.cost"] + Found.usd == pytest.approx(
        result.cost_usd
    )


def test_each_model_call_holds_the_question_and_what_was_shown_of_its_reply(
    settings, search, capsys
):
    """What a viewer needs to lay a trace out as a conversation. The loop leaves
    the reply to the output boundary, which is the `on_event` here."""

    def boundary(event):
        if event.kind is loop.EventKind.TEXT:
            turn_trace.note_answer(f"shown: {event.data['text']}")

    looking = asks_for()
    looking.content.insert(0, Text("Let me look."))
    ask(settings, looking, says("Two do."), on_event=boundary)
    got = spans(capsys)
    first, second = [s["attributes"] for s in got if s["name"].startswith("chat ")]
    assert "Which papers do it?" in first["gen_ai.input.messages"]
    assert "Which papers do it?" in second["gen_ai.input.messages"]
    assert "shown: Let me look." in first["gen_ai.output.messages"]
    assert "shown: Two do." in second["gen_ai.output.messages"]


def test_the_loop_itself_never_writes_what_the_model_said(settings, search, capsys):
    ask(settings, asks_for(), says("words of the model"))
    assert "words of the model" not in capsys.readouterr().out


def test_a_tool_call_names_the_papers_it_found(settings, search, capsys):
    ask(settings, asks_for(), says())
    tool = next(s for s in spans(capsys) if s["name"].startswith("execute_tool"))
    assert tool["attributes"]["gen_ai.tool.name"] == "search_corpus"
    assert json.loads(tool["attributes"]["gen_ai.tool.call.result"]) == {
        "passages": 3,
        "papers": ["2505.09388", "2601.1"],
    }


def test_a_failed_tool_call_gives_its_class_and_never_its_words(settings, monkeypatch, capsys):
    def fail(name, args, *, scope=None):
        raise LookupError("text the model wrote")

    monkeypatch.setattr(registry, "dispatch", fail)
    ask(settings, asks_for(), says())
    got = spans(capsys)
    tool = next(s for s in got if s["name"].startswith("execute_tool"))
    assert tool["status"] == "ERROR"
    assert tool["attributes"]["error.type"] == "LookupError"
    assert "text the model wrote" not in json.dumps(got)
    # The model saw the error and answered: the question itself did not fail.
    assert next(s for s in got if s["name"].startswith("invoke_agent"))["status"] == "OK"


def test_a_tool_name_the_model_made_up_is_not_repeated(settings, capsys):
    ask(settings, asks_for(name="whatever the paper said"), says())
    out = json.dumps(spans(capsys))
    assert "execute_tool unknown" in out
    assert "whatever the paper said" not in out


def test_a_refused_extra_tool_call_leaves_no_step(settings, search, capsys):
    one_each = settings.model_copy(update={"max_tool_calls_per_step": 1})
    both = Response(
        [ToolUse("1", "search_corpus", {}), ToolUse("2", "search_corpus", {})],
        "tool_use",
        Usage(10, 5),
    )
    ask(one_each, both, says())
    assert sum(s["name"].startswith("execute_tool") for s in spans(capsys)) == 1


def test_a_question_that_dies_says_so_and_still_finds_its_record(settings, search, capsys):
    with pytest.raises(ConnectionError):
        ask(settings, asks_for(), ConnectionError("provider said something"))
    got = spans(capsys)
    root = next(s for s in got if s["name"] == "invoke_agent askrag")
    assert root["status"] == "ERROR"
    assert root["attributes"]["error.type"] == "ConnectionError"
    assert root["attributes"]["askrag.stop_reason"] == "error"
    assert traces.get_run(root["attributes"]["askrag.run_id"], settings=settings) is not None
    failed_call = [s for s in got if s["name"].startswith("chat ")][-1]
    assert failed_call["status"] == "ERROR"


def test_the_error_that_ended_a_question_is_logged_in_its_trace(settings, search, capsys):
    with pytest.raises(ConnectionError):
        ask(settings, asks_for(), ConnectionError("provider said something"))
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    root = next(line for line in lines if line.get("name") == "invoke_agent askrag")
    errors = [line for line in lines if line.get("level") == "ERROR"]
    assert len(errors) == 1  # one failure, one alert
    assert errors[0]["trace_id"] == root["trace_id"]
    assert "provider said something" in errors[0]["exception"]


def test_a_question_whose_first_call_fails_is_still_a_failed_trace(settings, capsys):
    with pytest.raises(ConnectionError):
        ask(settings, ConnectionError("no"))
    root = next(s for s in spans(capsys) if s["name"] == "invoke_agent askrag")
    assert root["status"] == "ERROR"
    assert root["attributes"]["askrag.stop_reason"] == "error"
    assert "askrag.run_id" not in root["attributes"]


def test_turned_off_costs_the_question_nothing(tmp_path, search, capsys):
    off = Settings(
        traces_db_path=tmp_path / "t.db",
        telemetry_enabled=False,
        _env_file=None,  # ty: ignore[unknown-argument]
    )
    assert ask(off, asks_for(), says()).text == "Two papers do."
    assert capsys.readouterr().out == ""


def test_citation_ids_are_all_a_search_leaves_behind(settings, search, capsys):
    ask(settings, asks_for(), says())
    assert "what the paper says" not in capsys.readouterr().out
    assert (
        Citation("2505.09388", "a#1")
        in traces.recent_runs(1, settings=settings)[0].tool_calls[0].citations
    )

"""Tests for askrag.api.replay — reconstructs the SSE event sequence for a
showcase trace (#30). Pure/synchronous: no model call, no live loop, so a
`Run` maps directly onto the expected serialized event list. Every event goes
through a `TurnGuard`, as a live turn's do."""

import sqlite3
from pathlib import Path

from askrag.agent.loop import StopReason
from askrag.api import replay
from askrag.api.turn_guard import FAILED_STEP, TurnGuard
from askrag.config import Settings
from askrag.traces import Citation, Run, ToolCallRecord


def replayed(run: Run, *, corpus_dir: Path = Path("/nonexistent"), prior=()) -> list[dict]:
    settings = Settings(corpus_dir=corpus_dir, _env_file=None)  # ty: ignore[unknown-argument]
    return list(replay.replay_events(run, TurnGuard(settings=settings, prior=prior)))


def make_run(
    *,
    run_id: str = "r1",
    created_at: str = "2026-07-08T00:00:00+00:00",
    day: str = "2026-07-08",
    session_id: str = "demo",
    ip_hash: str = "hash",
    question: str = "what is chain of thought?",
    answer_text: str = "Chain of thought prompting elicits step-by-step reasoning.",
    tokens_in: int = 1000,
    tokens_out: int = 200,
    cost_usd: float = 0.012,
    latency_ms: float = 850.0,
    tool_calls: tuple[ToolCallRecord, ...] = (),
    showcase: bool = True,
) -> Run:
    # Named parameters (not **dict overrides): a dataclass constructor's
    # per-field types don't survive a **dict unpack under `ty` (each field
    # widens to the dict's value-type union) — explicit kwargs keep this
    # fixture type-checked.
    return Run(
        run_id=run_id,
        created_at=created_at,
        day=day,
        session_id=session_id,
        ip_hash=ip_hash,
        question=question,
        answer_text=answer_text,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        cost_usd=cost_usd,
        latency_ms=latency_ms,
        tool_calls=tool_calls,
        showcase=showcase,
    )


def test_replay_with_no_tool_calls_yields_text_cost_done():
    run = make_run()
    events = replayed(run)
    assert events == [
        {"type": "text", "text": run.answer_text},
        {"type": "cost", "cost_usd": 0.012, "tokens_in": 1000, "tokens_out": 200},
        {
            "type": "done",
            "stop_reason": StopReason.END_TURN.value,
            "run_id": "r1",
            "citations": (),
            "retrieved": False,
        },
    ]


def test_replay_emits_citations_aggregated_from_recorded_tool_calls():
    call = ToolCallRecord(
        name="search_corpus",
        args={"query": "cot"},
        ok=True,
        citations=(
            Citation(paper_id="2401.00001", chunk_id="2401.00001#0"),
            Citation(paper_id="2401.00001", chunk_id="2401.00001#1"),
        ),
    )
    run = make_run(tool_calls=(call,))
    events = replayed(run)
    assert events[-1]["citations"] == (
        {"paper_id": "2401.00001", "chunk_ids": ("2401.00001#0", "2401.00001#1")},
    )


def test_replay_emits_a_tool_call_and_result_pair_per_recorded_call():
    call = ToolCallRecord(name="search_corpus", args={"query": "cot"}, ok=True)
    run = make_run(tool_calls=(call,))
    events = replayed(run)
    assert events[0] == {"type": "tool_call", "name": "search_corpus", "args": {"query": "cot"}}
    assert events[1] == {
        "type": "tool_result_summary",
        "name": "search_corpus",
        "ok": True,
        "error": None,
    }
    assert events[2]["type"] == "text"
    assert events[-1]["type"] == "done"


def test_replay_reports_a_failed_recorded_call_without_its_error_text():
    call = ToolCallRecord(
        name="read_paper", args={"paper_id": "bogus"}, ok=False, error="no such paper"
    )
    run = make_run(tool_calls=(call,))
    events = replayed(run)
    assert events[1] == {
        "type": "tool_result_summary",
        "name": "read_paper",
        "ok": False,
        "error": FAILED_STEP,
    }


def test_replay_orders_multiple_tool_calls_before_the_text_event():
    calls = (
        ToolCallRecord(name="search_corpus", args={"query": "a"}, ok=True),
        ToolCallRecord(name="read_paper", args={"paper_id": "2401.00001"}, ok=True),
    )
    run = make_run(tool_calls=calls)
    events = replayed(run)
    types = [e["type"] for e in events]
    assert types == [
        "tool_call",
        "tool_result_summary",
        "tool_call",
        "tool_result_summary",
        "text",
        "cost",
        "done",
    ]


def test_replay_emits_a_recorded_drive_ui_call_as_ui_action():
    call = ToolCallRecord(
        name="drive_ui", args={"action": "open_paper", "paper_id": "2401.00001"}, ok=True
    )
    run = make_run(tool_calls=(call,))
    events = replayed(run)
    assert events[0] == {
        "type": "ui_action",
        "action": "open_paper",
        "args": {"action": "open_paper", "paper_id": "2401.00001"},
    }
    assert events[1] == {
        "type": "tool_result_summary",
        "name": "drive_ui",
        "ok": True,
        "error": None,
    }


def test_replay_events_are_already_serialized_plain_dicts():
    run = make_run()
    for event in replayed(run):
        assert isinstance(event, dict)
        assert "type" in event


def test_a_replayed_answer_is_capped_and_its_citations_checked(tmp_path):
    """traces.db stores the model's own words, before the guard: replaying the
    stored text raw let 629 words of a paper out (2026-12-27)."""
    passage = " ".join(f"alpha{i}" for i in range(200))
    conn = sqlite3.connect(tmp_path / "corpus.db")
    conn.execute("CREATE TABLE chunks (chunk_id TEXT, paper_id TEXT, text TEXT)")
    conn.execute("INSERT INTO chunks VALUES ('c0', '2401.00001', ?)", (passage,))
    conn.commit()
    conn.close()
    read = ToolCallRecord(name="read_paper", args={"paper_id": "2401.00001"}, ok=True)
    answer = f"{passage} (arXiv:2401.00001, arXiv:1234.56789)"

    for calls, prior in (((read,), ()), ((), (read,))):  # read this turn, or in an earlier one
        events = replayed(
            make_run(answer_text=answer, tool_calls=calls), corpus_dir=tmp_path, prior=prior
        )
        shipped = next(e["text"] for e in events if e["type"] == "text")
        assert shipped.count("alpha") == 50
        assert "2401.00001" in shipped
        assert "1234.56789" not in shipped

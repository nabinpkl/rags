"""Tests for askrag.showcase — choosing the recorded runs the site replays
once the day's live budget is spent (D11)."""

import pytest

from askrag import showcase, traces
from askrag.config import Settings

OK_STEP = traces.ToolCallRecord(name="search_corpus", args={"query": "x"}, ok=True)
FAILED_STEP = traces.ToolCallRecord(name="search_corpus", args={"query": "x"}, ok=False, error="e")


@pytest.fixture
def settings(tmp_path):
    return Settings(traces_db_path=tmp_path / "traces.db", _env_file=None)  # ty: ignore[unknown-argument]


def record(settings, *, answer="An answer.", tool_calls=(OK_STEP,)) -> str:
    return traces.record_run(
        session_id="s1",
        ip="203.0.113.7",
        question="what is chain of thought?",
        answer_text=answer,
        tokens_in=10,
        tokens_out=5,
        cost_usd=0.001,
        latency_ms=1.0,
        tool_calls=list(tool_calls),
        showcase=False,
        settings=settings,
    )


def pool(settings) -> list[str]:
    return [run.run_id for run in traces.get_showcase_traces(settings=settings)]


def test_mark_puts_a_run_in_the_replay_pool_and_unmark_takes_it_out(settings):
    run_id = record(settings)
    showcase.mark(run_id, settings=settings)
    assert pool(settings) == [run_id]
    showcase.unmark(run_id, settings=settings)
    assert pool(settings) == []


@pytest.mark.parametrize(
    "bad",
    [
        {"answer": ""},  # how the loop records a turn that died midway
        {"answer": "  \n"},
        {"answer": "The search tool is failing.", "tool_calls": (FAILED_STEP, FAILED_STEP)},
    ],
)
def test_a_failed_or_empty_run_is_refused(settings, bad):
    run_id = record(settings, **bad)
    with pytest.raises(showcase.NotReplayableError):
        showcase.mark(run_id, settings=settings)
    assert pool(settings) == []


def test_a_run_that_answered_with_no_tools_or_recovered_from_a_failed_step_is_fine(settings):
    for calls in ((), (FAILED_STEP, OK_STEP)):
        showcase.mark(record(settings, tool_calls=calls), settings=settings)
    assert len(pool(settings)) == 2


def test_an_unknown_run_id_is_an_error_not_a_silent_no_op(settings):
    for act in (showcase.mark, showcase.unmark):
        with pytest.raises(traces.UnknownRunError):
            act("nope", settings=settings)


def test_the_command_reports_a_refusal_and_exits_nonzero(settings, monkeypatch, capsys):
    monkeypatch.setattr(showcase, "get_settings", lambda: settings)
    good, bad = record(settings), record(settings, answer="")

    assert showcase.main(["mark", good]) == 0
    assert showcase.main(["mark", bad]) == 1
    assert "no answer" in capsys.readouterr().err

    assert showcase.main([]) == 0  # bare: the list, newest first
    lines = capsys.readouterr().out.splitlines()
    assert [good in line for line in lines if good in line or bad in line] == [False, True]
    assert next(line for line in lines if good in line).startswith("*")

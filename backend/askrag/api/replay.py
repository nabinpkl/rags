"""Reconstructs the SSE event sequence for one showcase trace (#30, D11: the
global-cap-exhausted degrade path). A synchronous generator over an
already-persisted `traces.Run` — no model call, no live loop — so serving a
replay can never spend budget.

Streams "through the same endpoint shape" (spec §4c) as a live turn, by
rebuilding the loop's own events from the record and sending them the same
way: through a `TurnGuard`, then `sse_events.translate`. traces.db holds the
model's words from before the guard, so a replay that skipped it would be an
uncapped copy of whatever the live turn was not allowed to show.
"""

from collections.abc import Iterator
from typing import Any

from askrag.agent.loop import AgentEvent, EventKind, StopReason
from askrag.api import sse_events
from askrag.api.turn_guard import TurnGuard
from askrag.traces import Run


def _recorded_events(run: Run) -> Iterator[AgentEvent]:
    """The events `run_turn` emitted, each carrying the calls made by then."""
    for i, call in enumerate(run.tool_calls):
        yield AgentEvent(
            EventKind.TOOL_CALL,
            {"name": call.name, "args": call.args, "tool_calls": run.tool_calls[:i]},
        )
        yield AgentEvent(
            EventKind.TOOL_RESULT,
            {
                "name": call.name,
                "ok": call.ok,
                "error": call.error,
                "tool_calls": run.tool_calls[: i + 1],
            },
        )
    yield AgentEvent(EventKind.TEXT, {"text": run.answer_text, "tool_calls": run.tool_calls})


def replay_events(run: Run, guard: TurnGuard) -> Iterator[dict[str, Any]]:
    """Yield `run`'s SSE events, already `sse_events.serialize()`d.

    Showcase traces are curated, COMPLETE turns (D11: "a still-good demo") —
    `traces.Run` has no stored `stop_reason` to reproduce (`loop.py` never
    persists one), so the replayed `done` event always reports `END_TURN`.
    """
    for event in _recorded_events(run):
        sse = sse_events.translate(guard.apply(event))
        if sse is not None:
            yield sse_events.serialize(sse)
    yield sse_events.serialize(
        sse_events.CostEvent(
            cost_usd=run.cost_usd, tokens_in=run.tokens_in, tokens_out=run.tokens_out
        )
    )
    yield sse_events.serialize(
        sse_events.DoneEvent(
            stop_reason=StopReason.END_TURN.value,
            run_id=run.run_id,
            # Same aggregator a live turn's done_event() uses (D-1, issue
            # #27) — a replayed citations list can never drift from a live
            # one's shape. Pre-#27 showcase traces have no per-call
            # citations recorded (traces.py's .get() fallback), so this is
            # empty for them, same as any other field #30's schema added.
            citations=sse_events.citations_from_tool_calls(run.tool_calls),
            retrieved=sse_events.retrieved_content(run.tool_calls),
        )
    )

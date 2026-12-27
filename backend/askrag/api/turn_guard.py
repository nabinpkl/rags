"""One turn's output boundary: every event the browser sees passes through here.

`answer_guard` knows the two §6c rules; this module knows what a turn is made
of, and closes the ways around a guard that looks at one answer text at a time:

- The model can print a paper it read in an EARLIER turn without calling a
  tool, so text is judged against the whole conversation's tool calls.
- A turn writes several texts, so the quote count runs across all of them.
- Tool arguments are written by the model and shown in the timeline, so they
  carry only fields the tool's schema accepts, under the same quote budget.
- Tool errors quote what the model sent, so the browser gets a fixed sentence;
  the detail stays in traces.db.

Live turns (`routes_chat.py`) and replayed ones (`replay.py`) use the same
class: traces.db stores the model's own words, from before this boundary. A
trace gets the words from after it, written to the span here (D15).
"""

import logging
import sqlite3
from collections.abc import Sequence
from typing import Any

from askrag import db, telemetry
from askrag.agent import turn_trace
from askrag.agent.loop import AgentEvent, EventKind
from askrag.api import answer_guard
from askrag.config import Settings
from askrag.tools import registry
from askrag.traces import ToolCallRecord

_logger = logging.getLogger(__name__)

FAILED_STEP = "This step failed."


class TurnGuard:
    """Holds one turn's quote budget; build a new one per turn. `prior` is
    every tool call of the conversation before this turn."""

    def __init__(self, *, settings: Settings, prior: Sequence[ToolCallRecord] = ()) -> None:
        self._settings = settings
        self._prior = tuple(prior)
        self._budget = answer_guard.QuoteBudget()

    def apply(self, event: AgentEvent) -> AgentEvent:
        """The event as the browser may see it."""
        if event.kind is EventKind.TEXT:
            return self._answer_text(event)
        if event.kind is EventKind.TOOL_CALL:
            return self._tool_call(event)
        if event.kind is EventKind.TOOL_RESULT:
            return self._tool_result(event)
        return event

    def _answer_text(self, event: AgentEvent) -> AgentEvent:
        shown = self._shown(event)
        with telemetry.step("askrag.api", "askrag.guard.answer") as span:
            hardened = answer_guard.harden(
                event.data["text"],
                tool_calls=shown,
                sources=self._sources(shown),
                settings=self._settings,
                budget=self._budget,
            )
            span.set_attributes(hardened.removed)
        turn_trace.note_answer(hardened.text)
        return AgentEvent(event.kind, {**event.data, "text": hardened.text})

    def _tool_call(self, event: AgentEvent) -> AgentEvent:
        name = event.data["name"]
        args = registry.displayable_args(name, event.data["args"])
        # A paper id in arguments is a request, not a citation: only the quote
        # rule applies. A string too short to be a quote needs no lookup.
        long = {
            key: value
            for key, value in args.items()
            if isinstance(value, str) and len(value.split()) >= self._settings.quote_min_words
        }
        if long:
            sources = self._sources(self._shown(event))
            for key, value in long.items():
                capped = answer_guard.cap_quotes(
                    value, sources=sources, settings=self._settings, budget=self._budget
                )
                if capped.changed:
                    _logger.warning(
                        "askrag.api.turn_guard: capped paper text in tool arguments",
                        extra={"askrag.tool": name, "askrag.argument": key},
                    )
                args[key] = capped.text
        turn_trace.note_arguments(args)
        return AgentEvent(
            event.kind, {**event.data, "name": registry.known_name(name), "args": args}
        )

    def _tool_result(self, event: AgentEvent) -> AgentEvent:
        data: dict[str, Any] = {**event.data, "name": registry.known_name(event.data["name"])}
        data["error"] = None if event.data["ok"] else FAILED_STEP
        return AgentEvent(event.kind, data)

    def _shown(self, event: AgentEvent) -> tuple[ToolCallRecord, ...]:
        return (*self._prior, *event.data["tool_calls"])

    def _sources(self, shown: Sequence[ToolCallRecord]) -> dict[str, list[str]]:
        """On a corpus read failure the quote caps have nothing to compare
        with, and this degrades to verified-but-UNCAPPED, and says so in the
        log. That is a deliberate partial-open, not a fail-closed: dropping the
        answer would turn a transient db error into a broken turn. If that
        trade ever stops being acceptable, the fix is to raise here, which
        fails the turn, and the log line is what would justify it.
        """
        try:
            conn = db.connect_corpus(self._settings.corpus_db_path)
            try:
                return answer_guard.fetch_sources(conn, shown)
            finally:
                conn.close()
        except sqlite3.Error:
            _logger.exception("askrag.api.turn_guard: sources unavailable; quote caps not applied")
            return {}

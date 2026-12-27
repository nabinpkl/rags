"""What one question leaves in a trace (D15, amendment 2026-12-27).

`run_turn` opens `question()`, and each model call and tool call opens a span
under it. Names and attributes are the OpenTelemetry GenAI ones where one
exists, so a viewer reads tokens, cost and sessions without being told how;
everything else is `askrag.*`.

Text is the thing to be careful with. The spans here take counts, ids, class
names and the visitor's own question. What the model or a paper wrote reaches a
span only through `note_arguments` and `note_answer`, which `api/turn_guard.py`
calls with the version the browser gets, after the §6c caps.
"""

import json
import logging
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any

from opentelemetry import trace
from opentelemetry.trace import Span, SpanKind, StatusCode

from askrag import telemetry
from askrag.agent.pricing import CallTokens

_logger = logging.getLogger(__name__)

_AGENT = "askrag"
_PROVIDER = "anthropic"
_TRACER = "askrag.agent"


@contextmanager
def _span(
    name: str, attributes: dict[str, Any], kind: SpanKind = SpanKind.INTERNAL
) -> Iterator[Span]:
    """A span that names a failure by its class. The SDK's own recording would
    copy the exception's message, which can quote what the model wrote; the
    log and traces.db have the detail."""
    with telemetry.get_tracer(_TRACER).start_as_current_span(
        name,
        kind=kind,
        attributes={"gen_ai.agent.name": _AGENT, **attributes},
        record_exception=False,
        set_status_on_exception=False,
    ) as span:
        try:
            yield span
        except BaseException as exc:
            failed(span, exc)
            raise


def failed(span: Span, exc: BaseException) -> None:
    kind = type(exc).__name__
    span.set_attribute("error.type", kind)
    span.set_status(StatusCode.ERROR, kind)


@contextmanager
def question(text: str, *, session_id: str) -> Iterator[Span]:
    """The root: everything one question causes hangs under it."""
    with _span(
        f"invoke_agent {_AGENT}",
        {
            "gen_ai.operation.name": "invoke_agent",
            "gen_ai.provider.name": _PROVIDER,
            "gen_ai.conversation.id": session_id,
            "gen_ai.input.messages": _message("user", text),
        },
    ) as span:
        try:
            yield span
        except BaseException as exc:
            # Said here and not only in `recorded`: a question whose first
            # model call fails cost nothing and leaves no record to point at.
            span.set_attribute("askrag.stop_reason", "error")
            # Logged while the trace is open, so the traceback is one click
            # from the question. A caller logging it later would be outside.
            _logger.error("askrag.agent: a question failed", exc_info=exc)
            raise


def recorded(*, run_id: str, stop_reason: str, cost_usd: float, model_calls: int) -> None:
    """How the question ended, on its own span, with the way to its full record."""
    trace.get_current_span().set_attributes(
        {
            "askrag.run_id": run_id,
            "askrag.stop_reason": stop_reason,
            "askrag.cost_usd": cost_usd,
            "askrag.model_calls": model_calls,
        }
    )


@contextmanager
def model_call(model: str, *, question: str, session_id: str) -> Iterator[Span]:
    """The input is the visitor's question alone. The rest of what the model was
    sent is tool results, which are paper text."""
    with _span(
        f"chat {model}",
        {
            "gen_ai.operation.name": "chat",
            "gen_ai.provider.name": _PROVIDER,
            "gen_ai.request.model": model,
            "gen_ai.conversation.id": session_id,
            "gen_ai.input.messages": _message("user", question),
        },
        SpanKind.CLIENT,
    ) as span:
        yield span


def model_answered(span: Span, call: CallTokens, *, usd: float, stop_reason: str | None) -> None:
    span.set_attributes(
        {
            "gen_ai.usage.input_tokens": call.prompt,
            "gen_ai.usage.cache_read.input_tokens": call.cache_read,
            "gen_ai.usage.cache_creation.input_tokens": call.cache_write,
            "gen_ai.usage.output_tokens": call.out,
            # Ours, so the viewer shows the number the caps count.
            "gen_ai.usage.cost": usd,
            "gen_ai.response.finish_reasons": [stop_reason or "unknown"],
        }
    )


@contextmanager
def tool_call(name: str, call_id: str) -> Iterator[Span]:
    """`name` must already be one of ours: a made-up one is the model's words."""
    with _span(
        f"execute_tool {name}",
        {
            "gen_ai.operation.name": "execute_tool",
            "gen_ai.tool.name": name,
            "gen_ai.tool.call.id": call_id,
        },
    ) as span:
        yield span


def tool_found(span: Span, paper_ids: Sequence[str]) -> None:
    """The result is which papers, best first, and never what they say.
    `paper_ids` has one id per passage found."""
    if paper_ids:
        found = {"passages": len(paper_ids), "papers": list(dict.fromkeys(paper_ids))}
        span.set_attribute("gen_ai.tool.call.result", json.dumps(found))


def note_arguments(args: dict[str, Any]) -> None:
    trace.get_current_span().set_attribute(
        "gen_ai.tool.call.arguments", json.dumps(args, ensure_ascii=False)
    )


def note_answer(text: str) -> None:
    """What the browser was sent of a model call's reply, on that call's span."""
    trace.get_current_span().set_attribute("gen_ai.output.messages", _message("assistant", text))


def _message(role: str, text: str) -> str:
    return json.dumps(
        [{"role": role, "parts": [{"type": "text", "content": text}]}], ensure_ascii=False
    )

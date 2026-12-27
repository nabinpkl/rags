"""What one turn cost, in dollars (D3/§7, feeding D11's caps).

Two sources of truth, in priority order:

1. **The provider's own number.** OpenRouter returns `usage.cost` — the exact
   amount it billed — on every response, and the Anthropic SDK preserves it as
   a pydantic extra. When it is there, it IS the cost: no rate table to keep in
   sync with a model id, no drift when a model is repriced.
2. **`config.py`'s rate table.** Real Anthropic sends no cost field (D3, the
   prod path), so Haiku turns are priced from `agent_usd_per_mtok_*`, or from
   `agent_long_usd_per_mtok_*` for a call whose prompt passes
   `agent_long_prompt_tokens`. The provider bills each call by its own prompt
   size, so the table is applied call by call, never to a turn's totals.

Tool spend (the search's query embedding and rerank, D8 amendment
2026-10-14) is always the provider's billed figure and is added on top of
the model's cost, whichever source priced the model.

Mixed turns price from the table, never a half-provider/half-table sum: a
partial provider total silently *under*-reports, and under-reporting is the one
error direction D11's caps cannot tolerate (spend passes the gate that should
have stopped it).
"""

import math
from dataclasses import dataclass, field
from typing import Any

from askrag.config import Settings


@dataclass(frozen=True)
class CallTokens:
    """One model call's usage, split the way it is billed."""

    fresh: int
    cache_write: int
    cache_read: int
    out: int
    # What the provider said it billed for this call, when it says.
    provider_usd: float | None = None

    @property
    def prompt(self) -> int:
        """What the provider sizes the call by: everything it read, cached or not."""
        return self.fresh + self.cache_write + self.cache_read

    def usd(self, settings: Settings) -> float:
        if self.prompt > settings.agent_long_prompt_tokens:
            fresh, write, read, out = (
                settings.agent_long_usd_per_mtok_in,
                settings.agent_long_usd_per_mtok_cache_write,
                settings.agent_long_usd_per_mtok_cache_read,
                settings.agent_long_usd_per_mtok_out,
            )
        else:
            fresh, write, read, out = (
                settings.agent_usd_per_mtok_in,
                settings.agent_usd_per_mtok_cache_write,
                settings.agent_usd_per_mtok_cache_read,
                settings.agent_usd_per_mtok_out,
            )
        return (
            self.fresh * fresh + self.cache_write * write + self.cache_read * read + self.out * out
        ) / 1_000_000

    def charged(self, settings: Settings) -> float:
        """This one call in dollars, for its span. A turn is priced by
        `TurnCost.usd`, which never mixes the two sources."""
        return self.provider_usd if self.provider_usd is not None else self.usd(settings)


def _reported_usd(usage: Any) -> float | None:
    """The provider's own `usage.cost`, or None when there is none to trust.

    A dollar figure must be a finite, non-negative number. bool is an int
    subclass; a negative cost is a provider bug rather than a discount; NaN
    would poison every comparison D11's caps make (NaN > cap is False, so a
    poisoned turn would never trip a limit). Each is treated as "did not
    report", falling the turn back to the rate table.
    """
    reported = getattr(usage, "cost", None)
    if (
        isinstance(reported, bool)
        or not isinstance(reported, int | float)
        or not math.isfinite(reported)
        or reported < 0
    ):
        return None
    return float(reported)


@dataclass
class TurnCost:
    """Accumulates one turn's usage, call by call."""

    per_call: list[CallTokens] = field(default_factory=list)
    provider_usd: float = 0.0
    tool_usd: float = 0.0
    # Vacuously true; the first unpriced response falsifies it for the turn.
    every_call_priced: bool = field(default=True)

    def add(self, usage: Any) -> CallTokens:
        reported = _reported_usd(usage)
        call = CallTokens(
            fresh=usage.input_tokens,
            cache_write=usage.cache_creation_input_tokens or 0,
            cache_read=usage.cache_read_input_tokens or 0,
            out=usage.output_tokens,
            provider_usd=reported,
        )
        self.per_call.append(call)
        if reported is None:
            self.every_call_priced = False
        else:
            self.provider_usd += reported
        return call

    def add_tool_spend(self, usd: float) -> None:
        if not math.isfinite(usd) or usd < 0:
            # Under-reporting is the error D11 cannot absorb, so a bad figure
            # is a bug to surface, not a zero to swallow.
            raise ValueError(f"tool spend must be a finite, non-negative dollar amount: {usd!r}")
        self.tool_usd += usd

    @property
    def calls(self) -> int:
        return len(self.per_call)

    @property
    def out(self) -> int:
        return sum(call.out for call in self.per_call)

    @property
    def tokens_in(self) -> int:
        """The persisted/reported input total, billing-tier-agnostic."""
        return sum(call.prompt for call in self.per_call)

    @property
    def tokens_total(self) -> int:
        """Everything the provider read and wrote this turn, the re-sent
        conversation counted once per call."""
        return self.tokens_in + self.out

    @property
    def tokens_added(self) -> int:
        """What this question put into its own context, which is what the
        per-message budget holds it to: every prompt's growth past the first
        one (system prompt, tools, conversation so far), and every reply. The
        starting point is bounded by `carried_history_tokens`, and all of it
        is still paid for: `usd` prices each call whole."""
        if not self.per_call:
            return 0
        start = self.per_call[0].prompt
        return sum(max(call.prompt - start, 0) + call.out for call in self.per_call)

    def usd(self, settings: Settings) -> float:
        return self._model_usd(settings) + self.tool_usd

    def _model_usd(self, settings: Settings) -> float:
        if self.every_call_priced:
            return self.provider_usd
        return sum(call.usd(settings) for call in self.per_call)

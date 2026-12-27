"""Tests for askrag.agent.pricing — what a turn cost, in dollars.

Security-relevant per §6 (denial-of-wallet): this number is what D11's caps
are compared against, so the failure that matters is UNDER-reporting — a turn
priced below what it really cost lets spend past a gate that should have
stopped it. Every case below pins which of the two sources won.
"""

from dataclasses import dataclass

import pytest

from askrag.agent.pricing import TurnCost
from askrag.config import Settings


def settings(**overrides):
    """One price tier unless a test asks for two: most cases here use a
    million tokens to make the arithmetic readable, far past the real line."""
    overrides.setdefault("agent_long_prompt_tokens", 10_000_000)
    return Settings(_env_file=None, **overrides)  # ty: ignore[unknown-argument]


@dataclass
class FakeUsage:
    """The Anthropic-shaped usage object. `cost` is OpenRouter's extra, which
    the SDK preserves as a pydantic extra field (verified 2026-08-11); real
    Anthropic responses simply have no such attribute."""

    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int | None = None
    cache_creation_input_tokens: int | None = None


@dataclass
class FakeUsageWithCost(FakeUsage):
    cost: object = 0.0


def test_no_calls_costs_nothing():
    assert TurnCost().usd(settings()) == 0.0


def test_provider_reported_cost_wins_over_the_rate_table():
    # Rates that would compute a wildly different number, so the assertion can
    # only pass if the provider's figure is the one used.
    cost = TurnCost()
    cost.add(FakeUsageWithCost(input_tokens=1_000_000, output_tokens=1_000_000, cost=0.000021))
    assert cost.usd(settings(agent_usd_per_mtok_in=1.0, agent_usd_per_mtok_out=5.0)) == 0.000021


def test_provider_costs_sum_across_steps():
    cost = TurnCost()
    for _ in range(3):
        cost.add(FakeUsageWithCost(input_tokens=10, output_tokens=5, cost=0.001))
    assert cost.usd(settings()) == 0.003
    assert cost.calls == 3


def test_falls_back_to_the_rate_table_when_the_provider_is_silent():
    """The prod path (D3): real Anthropic sends no cost field."""
    cost = TurnCost()
    cost.add(FakeUsage(input_tokens=1_000_000, output_tokens=1_000_000))
    s = settings(agent_usd_per_mtok_in=1.0, agent_usd_per_mtok_out=5.0)
    assert cost.usd(s) == 6.0


def test_cache_tiers_price_separately_in_the_fallback():
    cost = TurnCost()
    cost.add(
        FakeUsage(
            input_tokens=1_000_000,
            output_tokens=0,
            cache_creation_input_tokens=1_000_000,
            cache_read_input_tokens=2_000_000,
        )
    )
    s = settings(
        agent_usd_per_mtok_in=1.0,
        agent_usd_per_mtok_out=5.0,
        agent_usd_per_mtok_cache_read=0.1,
        agent_usd_per_mtok_cache_write=1.25,
    )
    # 1M input @ $1, 1M written to the cache @ $1.25, 2M read from it @ $0.10
    assert cost.usd(s) == pytest.approx(1.0 + 1.25 + 0.2)


def test_a_mixed_turn_prices_from_the_table_not_a_partial_sum():
    """One unpriced call falsifies the whole turn: summing only the calls that
    reported would under-report, which is the one direction D11 can't take."""
    cost = TurnCost()
    cost.add(FakeUsageWithCost(input_tokens=1_000_000, output_tokens=0, cost=0.000001))
    cost.add(FakeUsage(input_tokens=1_000_000, output_tokens=0))
    assert cost.usd(settings(agent_usd_per_mtok_in=1.0)) == 2.0


def test_unusable_cost_values_are_treated_as_unreported():
    """bool is an int subclass, and a negative cost is a provider bug rather
    than a discount — neither may be trusted as a dollar figure."""
    # NaN matters most: `nan > cap` is False, so a poisoned turn would never
    # trip a limit.
    for bad in (None, "0.01", True, -0.5, float("nan"), float("inf")):
        cost = TurnCost()
        cost.add(FakeUsageWithCost(input_tokens=1_000_000, output_tokens=0, cost=bad))
        assert cost.usd(settings(agent_usd_per_mtok_in=1.0)) == 1.0, bad


def test_zero_is_a_real_reported_cost_not_a_missing_one():
    """A free/promotional generation genuinely costs nothing; that must not be
    mistaken for 'the provider said nothing' and re-priced at Haiku rates."""
    cost = TurnCost()
    cost.add(FakeUsageWithCost(input_tokens=1_000_000, output_tokens=0, cost=0.0))
    assert cost.usd(settings(agent_usd_per_mtok_in=1.0)) == 0.0


def test_token_totals_are_billing_tier_agnostic():
    cost = TurnCost()
    cost.add(
        FakeUsage(
            input_tokens=100,
            output_tokens=10,
            cache_creation_input_tokens=5,
            cache_read_input_tokens=20,
        )
    )
    assert cost.tokens_in == 125
    assert cost.out == 10
    assert cost.tokens_total == 135


def test_tokens_added_leaves_out_what_the_question_started_from():
    """Every call re-sends the conversation so far. A question is held to what
    it adds to that, or a long session would use up its budget unasked."""
    cost = TurnCost()
    assert cost.tokens_added == 0
    cost.add(FakeUsage(60_000, 100))
    assert cost.tokens_added == 100
    cost.add(FakeUsage(70_000, 200))  # 10,000 of tool results came back
    assert cost.tokens_added == 10_300
    cost.add(FakeUsage(50_000, 0))  # older results were dropped mid-turn
    assert cost.tokens_added == 10_300


def test_tool_spend_adds_to_a_provider_priced_turn():
    cost = TurnCost()
    cost.add(FakeUsageWithCost(input_tokens=10, output_tokens=5, cost=0.002))
    cost.add_tool_spend(0.0007)
    assert cost.usd(settings()) == pytest.approx(0.0027)


def test_tool_spend_adds_to_a_table_priced_turn():
    cost = TurnCost()
    cost.add(FakeUsage(input_tokens=1_000_000))
    cost.add_tool_spend(0.0007)
    assert cost.usd(settings(agent_usd_per_mtok_in=1.0)) == pytest.approx(1.0007)


@pytest.mark.parametrize("bad", [-0.001, float("nan"), float("inf")])
def test_an_unusable_tool_spend_raises(bad):
    # Swallowing it as zero would under-report, the one direction D11's caps
    # cannot absorb.
    with pytest.raises(ValueError):
        TurnCost().add_tool_spend(bad)


# --- the long-prompt tier: Haiku 5.5 charges 5x past 100K prompt tokens -----

TWO_TIERS = {
    "agent_long_prompt_tokens": 100_000,
    "agent_usd_per_mtok_in": 1.0,
    "agent_usd_per_mtok_out": 2.0,
    "agent_usd_per_mtok_cache_read": 3.0,
    "agent_usd_per_mtok_cache_write": 4.0,
    "agent_long_usd_per_mtok_in": 10.0,
    "agent_long_usd_per_mtok_out": 20.0,
    "agent_long_usd_per_mtok_cache_read": 30.0,
    "agent_long_usd_per_mtok_cache_write": 40.0,
}


@pytest.mark.parametrize(
    ("usage", "usd"),
    [
        # Up to and including the line: the base rate.
        (FakeUsage(input_tokens=100_000), 0.1),
        # One token past it, and the whole prompt is long, not the excess.
        (FakeUsage(input_tokens=100_001), 1.00001),
        # The line is on the prompt, cached parts included, never on output.
        (
            FakeUsage(
                input_tokens=1,
                output_tokens=1_000,
                cache_read_input_tokens=60_000,
                cache_creation_input_tokens=40_000,
            ),
            0.00001 + 0.02 + 1.8 + 1.6,
        ),
        (FakeUsage(input_tokens=1_000, output_tokens=100_000), 0.001 + 0.2),
    ],
)
def test_a_call_is_priced_by_its_own_prompt_size(usage, usd):
    cost = TurnCost()
    cost.add(usage)
    assert cost.usd(settings(**TWO_TIERS)) == pytest.approx(usd)


def test_the_tier_is_per_call_not_per_turn():
    """Three 60K prompts are three short calls, though the turn read 180K; one
    long call must not reprice the short ones around it."""
    cost = TurnCost()
    for _ in range(3):
        cost.add(FakeUsage(input_tokens=60_000))
    assert cost.usd(settings(**TWO_TIERS)) == pytest.approx(0.18)
    cost.add(FakeUsage(input_tokens=200_000))
    assert cost.usd(settings(**TWO_TIERS)) == pytest.approx(0.18 + 2.0)


def test_the_shipped_rate_card_is_haiku_5_5s():
    """platform.claude.com/docs/en/models/haiku-5-5/overview, read 2026-12-27.
    The caps are only as true as these numbers."""
    shipped = Settings(_env_file=None)  # ty: ignore[unknown-argument]
    assert shipped.agent_model == "claude-haiku-5-5"
    assert shipped.agent_long_prompt_tokens == 100_000
    short = FakeUsage(10_000, 1_000, 50_000, 20_000)
    long = FakeUsage(40_000, 1_000, 50_000, 20_000)
    for usage, (fresh, out, read, write) in (
        (short, (0.10, 0.50, 0.01, 0.125)),
        (long, (0.50, 2.50, 0.05, 0.625)),
    ):
        cost = TurnCost()
        cost.add(usage)
        expected = usage.input_tokens * fresh + 1_000 * out + 50_000 * read + 20_000 * write
        assert cost.usd(shipped) == pytest.approx(expected / 1_000_000)

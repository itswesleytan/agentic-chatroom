"""A hard spend guard for the chatroom.

A public link that calls Claude on every turn can run up a real bill if lots of
people use it. This module tracks the approximate USD spent on model calls and
refuses new work once a *daily* cap is reached.

How it works:
  - Every Claude response carries a `usage` object (input/output token counts).
  - After each call we convert those tokens to dollars using PRICING and add to
    a running total.
  - `check()` raises once the total crosses MAX_SPEND_USD; the chatroom loop
    catches that and stops gracefully.
  - The total resets at the start of each new UTC day.

The counter is in-memory, so it resets if the process restarts (e.g. a Cloud
Run cold start or redeploy). It's a safety net, not exact accounting — pair it
with billing alerts in the Anthropic console for real protection.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone

# Approximate prices in USD per 1,000,000 tokens: (input, output).
# Keep in sync with https://platform.claude.com/docs/en/pricing
PRICING: dict[str, tuple[float, float]] = {
    "claude-opus-4-8": (5.0, 25.0),
    "claude-opus-4-7": (5.0, 25.0),
    "claude-opus-4-6": (5.0, 25.0),
    "claude-sonnet-4-6": (3.0, 15.0),
    "claude-haiku-4-5": (1.0, 5.0),
}
# Unknown model? Assume the priciest tier so the guard errs on the safe side.
DEFAULT_PRICE = (5.0, 25.0)

# The daily cap, in USD. Override per-deployment with the MAX_SPEND_USD env var.
MAX_SPEND_USD = float(os.getenv("MAX_SPEND_USD", "5.0"))


class BudgetExceeded(Exception):
    """Raised when the daily spend cap has been reached."""


_spent_usd: float = 0.0
_day = None  # the UTC date the counter currently tracks


def _maybe_reset() -> None:
    global _spent_usd, _day
    today = datetime.now(timezone.utc).date()
    if _day != today:
        _day, _spent_usd = today, 0.0


def cost_of(model: str, usage) -> float:
    """Convert a response's token usage into approximate USD."""
    in_price, out_price = PRICING.get(model, DEFAULT_PRICE)
    # Count every input-side token (incl. cache) at the input price — slightly
    # conservative, which is what we want for a guard.
    input_tokens = (
        (getattr(usage, "input_tokens", 0) or 0)
        + (getattr(usage, "cache_read_input_tokens", 0) or 0)
        + (getattr(usage, "cache_creation_input_tokens", 0) or 0)
    )
    output_tokens = getattr(usage, "output_tokens", 0) or 0
    return input_tokens / 1_000_000 * in_price + output_tokens / 1_000_000 * out_price


def record(model: str, usage) -> None:
    """Add one call's cost to today's running total."""
    global _spent_usd
    _maybe_reset()
    _spent_usd += cost_of(model, usage)


def spent() -> float:
    _maybe_reset()
    return _spent_usd


def remaining() -> float:
    return max(0.0, MAX_SPEND_USD - spent())


def check() -> None:
    """Raise BudgetExceeded if today's cap has been reached."""
    if spent() >= MAX_SPEND_USD:
        raise BudgetExceeded(
            f"Daily spend cap of ${MAX_SPEND_USD:.2f} reached "
            f"(~${spent():.2f} used today). Try again tomorrow."
        )

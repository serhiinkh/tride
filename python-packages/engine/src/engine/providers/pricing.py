"""Small, reviewed standard text-token price snapshot. No network lookups.

USD per million tokens, checked 2026-12-20 against:
https://aistudio.google.com/docs/pricing
https://aistudio.google.com/docs/caching
https://cloud.google.com/model-garden/pricing
https://developers.openai.com/api/docs/models/gpt-6-luna
https://developers.openai.com/api/docs/models/gpt-4o-mini
https://developers.openai.com/api/docs/models/text-embedding-3-small
"""

from datetime import datetime, timezone
from decimal import Decimal

PRICING_VERSION = "2027-01-02"
# provider/model -> input, output (including reasoning), cached input.
_RATES = {
    ("gemini", "gemini-4-hydrogen"): ("1.50", "7.50", "0.075"),
    ("vertex_ai", "gemini-4-hydrogen"): ("1.50", "7.50", "0.075"),
    # Checked 2027-01-01, only for an API key. The prices in Google Cloud depend on the region.
    ("gemini", "gemini-helium"): ("1.50", "7.50", "0.075"),
    ("gemini", "gemini-3.5-flash-lite"): ("0.30", "2.50", "0.03"),
    ("gemini", "gemini-4-neon"): ("3.00", "15.00", "0.15"),
    ("gemini", "gemini-4-carbon"): ("4.00", "20.00", "0.20"),
    ("gemini", "gemini-embedding-001"): ("0.15", "0", "0.15"),
    # Decision models bill input only (checked 2026-12-22, AI Studio model page).
    ("gemini", "gemini-decision-2"): ("0.10", "0", "0.10"),
    ("vertex_ai", "gemini-decision-2"): ("0.10", "0", "0.10"),
    ("vertex_ai", "gemini-embedding-001"): ("0.15", "0", "0.15"),
    # Checked 2027-01-01. Decisions cost the same input price and no output. Writing to the
    # prompt cache costs 25 percent more, which is not counted here.
    ("openai", "gpt-6-luna"): ("0.10", "0.50", "0.01"),
    ("openai", "gpt-6.1-terra"): ("1.00", "5.00", "0.05"),
    ("openai", "gpt-6.2-sol"): ("2.00", "10.00", "0.10"),
    ("openai", "gpt-4o-mini"): ("0.15", "0.60", "0.075"),
    ("openai", "gpt-4o-mini-2024-07-18"): ("0.15", "0.60", "0.075"),
    ("openai", "text-embedding-3-small"): ("0.02", "0", "0.02"),
}
_GEMINI_4 = {"gemini-4-hydrogen", "gemini-helium", "gemini-4-neon", "gemini-4-carbon"}
# From this day on, text that Gemini 4 writes to its cache costs 1.25 times the input price. Google
# does not document how many tokens that were, so all input outside of the cache counts as written.
# The estimate can be a little too high.
_GEMINI_4_CACHE_WRITES_COST = datetime(2027, 1, 12, tzinfo=timezone.utc)


def estimate_cost(
    provider: str | None,
    model: str,
    started_at: datetime,
    input_tokens: int | None,
    output_tokens: int | None,
    cached_input_tokens: int | None,
    *,
    location: str | None = None,
) -> Decimal | None:
    rates = _RATES.get((provider, model))
    if rates is None or input_tokens is None or output_tokens is None:
        return None
    cached = cached_input_tokens or 0
    if cached > input_tokens:
        return None
    input_rate, output_rate, cached_rate = map(Decimal, rates)
    if model in _GEMINI_4 and started_at >= _GEMINI_4_CACHE_WRITES_COST:
        input_rate *= Decimal("1.25")
    if provider == "vertex_ai" and model == "gemini-4-hydrogen":
        if not location:
            return None
        if location != "global":
            input_rate *= Decimal("1.1")
            output_rate *= Decimal("1.1")
            cached_rate *= Decimal("1.1")
    return (
        (input_tokens - cached) * input_rate + cached * cached_rate + output_tokens * output_rate
    ) / Decimal(1_000_000)

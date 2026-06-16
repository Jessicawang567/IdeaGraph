"""
model_cost.py — Port of src/utils/modelCost.ts

Pricing tables and cost calculation for all supported Claude models.
Costs are in USD per 1M tokens (or per request for web search).

Reference: https://platform.claude.com/docs/en/about-claude/pricing
"""

from __future__ import annotations

from dataclasses import dataclass, field


# ---------------------------------------------------------------------------
# ModelCosts dataclass
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ModelCosts:
    """
    Per-model pricing in USD.

    All token-based fields are cost per 1,000,000 tokens.
    *web_search_requests* is cost per individual web-search request.
    """
    input_tokens: float            # per 1M input tokens
    output_tokens: float           # per 1M output tokens
    prompt_cache_write_tokens: float  # per 1M cache-creation tokens
    prompt_cache_read_tokens: float   # per 1M cache-read tokens
    web_search_requests: float = 0.0  # per request


# ---------------------------------------------------------------------------
# Standard pricing tiers  (mirrors COST_TIER_* consts in modelCost.ts)
# ---------------------------------------------------------------------------

# Haiku 3.5: $0.80/$4 per Mtok
COST_HAIKU_35 = ModelCosts(
    input_tokens=0.8,
    output_tokens=4.0,
    prompt_cache_write_tokens=1.0,
    prompt_cache_read_tokens=0.08,
    web_search_requests=0.01,
)

# Haiku 4.5: $1/$5 per Mtok
COST_HAIKU_45 = ModelCosts(
    input_tokens=1.0,
    output_tokens=5.0,
    prompt_cache_write_tokens=1.25,
    prompt_cache_read_tokens=0.1,
    web_search_requests=0.01,
)

# Standard Sonnet tier: $3/$15 per Mtok
COST_TIER_3_15 = ModelCosts(
    input_tokens=3.0,
    output_tokens=15.0,
    prompt_cache_write_tokens=3.75,
    prompt_cache_read_tokens=0.3,
    web_search_requests=0.01,
)

# Opus 4 / 4.1 tier: $15/$75 per Mtok
COST_TIER_15_75 = ModelCosts(
    input_tokens=15.0,
    output_tokens=75.0,
    prompt_cache_write_tokens=18.75,
    prompt_cache_read_tokens=1.5,
    web_search_requests=0.01,
)

# Opus 4.5 / 4.6 (normal mode) tier: $5/$25 per Mtok
COST_TIER_5_25 = ModelCosts(
    input_tokens=5.0,
    output_tokens=25.0,
    prompt_cache_write_tokens=6.25,
    prompt_cache_read_tokens=0.5,
    web_search_requests=0.01,
)

# Opus 4.6 fast mode: $30/$150 per Mtok
COST_TIER_30_150 = ModelCosts(
    input_tokens=30.0,
    output_tokens=150.0,
    prompt_cache_write_tokens=37.5,
    prompt_cache_read_tokens=3.0,
    web_search_requests=0.01,
)

# Default fallback when model is unknown — use Opus 4.5 pricing
DEFAULT_UNKNOWN_MODEL_COST = COST_TIER_5_25


# ---------------------------------------------------------------------------
# MODEL_COSTS: canonical short-name → ModelCosts
#
# Keys are the canonical short names produced by first_party_name_to_canonical().
# This dict mirrors MODEL_COSTS in modelCost.ts exactly.
# @[MODEL LAUNCH]: add a new entry below when a new model launches.
# ---------------------------------------------------------------------------

MODEL_COSTS: dict[str, ModelCosts] = {
    # Haiku
    "claude-3-5-haiku": COST_HAIKU_35,
    "claude-haiku-4-5": COST_HAIKU_45,
    # Sonnet
    "claude-3-5-sonnet": COST_TIER_3_15,
    "claude-3-7-sonnet": COST_TIER_3_15,
    "claude-sonnet-4":   COST_TIER_3_15,
    "claude-sonnet-4-5": COST_TIER_3_15,
    "claude-sonnet-4-6": COST_TIER_3_15,
    # Opus
    "claude-opus-4":     COST_TIER_15_75,
    "claude-opus-4-1":   COST_TIER_15_75,
    "claude-opus-4-5":   COST_TIER_5_25,
    "claude-opus-4-6":   COST_TIER_5_25,  # fast-mode variant handled in get_model_costs()
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _is_fast_mode_enabled() -> bool:
    """Return True when the user has opted into Opus 4.6 fast mode."""
    import os
    return os.environ.get("CLAUDE_CODE_FAST_MODE", "").strip().lower() in {
        "1", "true", "yes"
    }


def get_opus46_cost_tier(fast_mode: bool) -> ModelCosts:
    """
    Return the correct cost tier for Opus 4.6 based on fast mode status.

    Mirrors getOpus46CostTier in modelCost.ts.
    """
    if _is_fast_mode_enabled() and fast_mode:
        return COST_TIER_30_150
    return COST_TIER_5_25


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def get_model_costs(
    model: str,
    usage: dict | None = None,
) -> ModelCosts | None:
    """
    Return the ModelCosts for *model*, or None if not found.

    *usage* is an optional dict with a ``speed`` field.  When the model is
    Opus 4.6 and ``usage["speed"] == "fast"``, the fast-mode tier is returned.

    Mirrors getModelCosts in modelCost.ts.
    """
    from claude_code.model.model import get_canonical_name

    canonical = get_canonical_name(model)

    # Opus 4.6 fast-mode check
    if canonical == "claude-opus-4-6":
        is_fast = (usage or {}).get("speed") == "fast"
        return get_opus46_cost_tier(is_fast)

    return MODEL_COSTS.get(canonical)


def calculate_cost(
    model: str,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    cache_creation_tokens: int = 0,
    web_search_requests: int = 0,
    fast_mode: bool = False,
) -> float:
    """
    Calculate the USD cost for a completed API call.

    Returns 0.0 when the model's pricing is unknown (logs warning).
    Mirrors calculateUSDCost / calculateCostFromTokens in modelCost.ts.
    """
    from claude_code.model.model import get_canonical_name

    canonical = get_canonical_name(model)

    # Resolve Opus 4.6 fast-mode pricing
    if canonical == "claude-opus-4-6":
        costs = get_opus46_cost_tier(fast_mode)
    else:
        costs = MODEL_COSTS.get(canonical)
        if costs is None:
            import warnings
            warnings.warn(
                f"Unknown model cost for '{model}' (canonical: '{canonical}'). "
                "Falling back to default pricing.",
                stacklevel=2,
            )
            costs = DEFAULT_UNKNOWN_MODEL_COST

    return (
        (input_tokens / 1_000_000) * costs.input_tokens
        + (output_tokens / 1_000_000) * costs.output_tokens
        + (cache_read_tokens / 1_000_000) * costs.prompt_cache_read_tokens
        + (cache_creation_tokens / 1_000_000) * costs.prompt_cache_write_tokens
        + web_search_requests * costs.web_search_requests
    )


def calculate_cost_from_usage(model: str, usage: dict) -> float:
    """
    Calculate USD cost from a usage dict returned by the API.

    Expected keys (all optional except input_tokens / output_tokens):
    - input_tokens
    - output_tokens
    - cache_read_input_tokens
    - cache_creation_input_tokens
    - server_tool_use.web_search_requests
    - speed   ("fast" triggers Opus 4.6 fast-mode pricing)

    Note: some Anthropic-compatible proxies (e.g. copilot-api) emit cache
    token fields as explicit ``None`` rather than omitting them, so we coerce
    ``None`` → ``0`` here instead of relying on ``dict.get(..., 0)``.
    """
    server_tool_use = usage.get("server_tool_use") or {}
    return calculate_cost(
        model=model,
        input_tokens=usage.get("input_tokens") or 0,
        output_tokens=usage.get("output_tokens") or 0,
        cache_read_tokens=usage.get("cache_read_input_tokens") or 0,
        cache_creation_tokens=usage.get("cache_creation_input_tokens") or 0,
        web_search_requests=server_tool_use.get("web_search_requests") or 0,
        fast_mode=usage.get("speed") == "fast",
    )


def format_cost(cost_usd: float, max_decimal_places: int = 4) -> str:
    """
    Format a USD cost value for display.

    - Values > $0.50 are shown with 2 decimal places: "$1.23"
    - Smaller values use up to *max_decimal_places*: "$0.0042"

    Mirrors formatCost in cost-tracker.ts.
    """
    if cost_usd > 0.5:
        # Round to 2 decimal places
        rounded = round(cost_usd * 100) / 100
        return f"${rounded:.2f}"
    return f"${cost_usd:.{max_decimal_places}f}"


def _format_price(price: float) -> str:
    """Format per-Mtok price: integer → '$3', otherwise '$0.80'."""
    if price == int(price):
        return f"${int(price)}"
    return f"${price:.2f}"


def format_model_pricing(costs: ModelCosts) -> str:
    """Return a display string like '$3/$15 per Mtok'."""
    return f"{_format_price(costs.input_tokens)}/{_format_price(costs.output_tokens)} per Mtok"


def get_model_pricing_string(model: str) -> str | None:
    """
    Return formatted pricing string for *model*, or None if not found.
    Accepts either a short canonical name or a full model ID.
    """
    costs = get_model_costs(model)
    if costs is None:
        return None
    return format_model_pricing(costs)

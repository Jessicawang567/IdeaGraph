"""
cost_tracker.py — Port of src/cost-tracker.ts

Session cost aggregation. Tracks total USD spend, per-model token usage, and
provides save/restore for cost state across session boundaries.

All state is module-level (mirrors bootstrap/state.ts in the TS source). Call
reset_cost_state() between test runs.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

@dataclass
class ModelUsage:
    """Per-model accumulated usage for a session."""
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0
    web_search_requests: int = 0
    cost_usd: float = 0.0


# ---------------------------------------------------------------------------
# Module-level session state
# ---------------------------------------------------------------------------

_total_cost_usd: float = 0.0
_model_usage: dict[str, ModelUsage] = {}  # keyed by full model name
_has_unknown_model_cost: bool = False


def reset_cost_state() -> None:
    """Reset all session cost state (use between tests or on session start)."""
    global _total_cost_usd, _model_usage, _has_unknown_model_cost
    _total_cost_usd = 0.0
    _model_usage = {}
    _has_unknown_model_cost = False


# ---------------------------------------------------------------------------
# Accumulators
# ---------------------------------------------------------------------------

def add_to_total_session_cost(
    model: str,
    usage: dict,
    cost: float,
) -> None:
    """
    Add a completed API call's cost and usage to the running session totals.

    *model*  — full model name as returned by the API (e.g. 'claude-sonnet-4-6')
    *usage*  — usage dict with keys: input_tokens, output_tokens,
               cache_read_input_tokens, cache_creation_input_tokens,
               server_tool_use.web_search_requests
    *cost*   — pre-calculated USD cost (from model_cost.calculate_cost_from_usage)

    Mirrors addToTotalSessionCost in cost-tracker.ts.
    """
    global _total_cost_usd

    existing = _model_usage.get(model)
    if existing is None:
        existing = ModelUsage()
        _model_usage[model] = existing

    existing.input_tokens += usage.get("input_tokens", 0)
    existing.output_tokens += usage.get("output_tokens", 0)
    existing.cache_read_input_tokens += usage.get("cache_read_input_tokens", 0)
    existing.cache_creation_input_tokens += usage.get(
        "cache_creation_input_tokens", 0
    )
    server_tool_use = usage.get("server_tool_use") or {}
    existing.web_search_requests += server_tool_use.get("web_search_requests", 0)
    existing.cost_usd += cost

    _total_cost_usd += cost


def set_has_unknown_model_cost() -> None:
    """Mark that an unknown model was encountered (cost accuracy warning)."""
    global _has_unknown_model_cost
    _has_unknown_model_cost = True


# ---------------------------------------------------------------------------
# Getters
# ---------------------------------------------------------------------------

def get_total_cost() -> float:
    """Return total accumulated cost in USD for the current session."""
    return _total_cost_usd


def get_model_usage() -> dict[str, ModelUsage]:
    """Return per-model usage dict (keyed by full model name)."""
    return dict(_model_usage)


def has_unknown_model_cost() -> bool:
    """Return True when at least one unknown model was encountered."""
    return _has_unknown_model_cost


# ---------------------------------------------------------------------------
# Formatting
# ---------------------------------------------------------------------------

def _format_cost(cost: float, max_decimal_places: int = 4) -> str:
    """Format a USD cost for display."""
    if cost > 0.5:
        rounded = round(cost * 100) / 100
        return f"${rounded:.2f}"
    return f"${cost:.{max_decimal_places}f}"


def _format_number(n: int | float) -> str:
    """Format a number with thousand separators."""
    return f"{n:,}"


def _format_model_usage() -> str:
    """Build a human-readable per-model usage table."""
    if not _model_usage:
        return "Usage:                 0 input, 0 output, 0 cache read, 0 cache write"

    from claude_code.model.model import get_canonical_name

    # Accumulate by canonical (short) name
    usage_by_short: dict[str, ModelUsage] = {}
    for model, usage in _model_usage.items():
        short = get_canonical_name(model)
        if short not in usage_by_short:
            usage_by_short[short] = ModelUsage()
        acc = usage_by_short[short]
        acc.input_tokens += usage.input_tokens
        acc.output_tokens += usage.output_tokens
        acc.cache_read_input_tokens += usage.cache_read_input_tokens
        acc.cache_creation_input_tokens += usage.cache_creation_input_tokens
        acc.web_search_requests += usage.web_search_requests
        acc.cost_usd += usage.cost_usd

    lines = ["Usage by model:"]
    for short, usage in usage_by_short.items():
        usage_str = (
            f"  {_format_number(usage.input_tokens)} input, "
            f"{_format_number(usage.output_tokens)} output, "
            f"{_format_number(usage.cache_read_input_tokens)} cache read, "
            f"{_format_number(usage.cache_creation_input_tokens)} cache write"
        )
        if usage.web_search_requests > 0:
            usage_str += f", {_format_number(usage.web_search_requests)} web search"
        usage_str += f" ({_format_cost(usage.cost_usd)})"
        lines.append(f"{short + ':':>21}{usage_str}")
    return "\n".join(lines)


def format_total_cost() -> str:
    """
    Return a human-readable summary of the session's total cost and usage.

    Mirrors formatTotalCost in cost-tracker.ts.
    """
    cost_display = _format_cost(_total_cost_usd)
    if _has_unknown_model_cost:
        cost_display += " (costs may be inaccurate due to usage of unknown models)"

    model_usage_display = _format_model_usage()

    return (
        f"Total cost:            {cost_display}\n"
        f"{model_usage_display}"
    )


# ---------------------------------------------------------------------------
# Persistence: save / restore across session boundaries
# ---------------------------------------------------------------------------

def _session_cost_file(session_id: str, project_root: str) -> Path:
    """Return the path to the session cost JSON file."""
    claude_dir = Path(project_root) / ".claude"
    return claude_dir / f"session-costs-{session_id}.json"


def save_current_session_costs(session_id: str, project_root: str) -> None:
    """
    Persist the current session's cost state to disk.

    Call this before switching sessions to avoid losing accumulated costs.
    Mirrors saveCurrentSessionCosts in cost-tracker.ts.
    """
    cost_file = _session_cost_file(session_id, project_root)
    cost_file.parent.mkdir(parents=True, exist_ok=True)

    serialised_usage = {
        model: {
            "input_tokens": u.input_tokens,
            "output_tokens": u.output_tokens,
            "cache_read_input_tokens": u.cache_read_input_tokens,
            "cache_creation_input_tokens": u.cache_creation_input_tokens,
            "web_search_requests": u.web_search_requests,
            "cost_usd": u.cost_usd,
        }
        for model, u in _model_usage.items()
    }

    data = {
        "session_id": session_id,
        "total_cost_usd": _total_cost_usd,
        "model_usage": serialised_usage,
        "has_unknown_model_cost": _has_unknown_model_cost,
    }
    cost_file.write_text(json.dumps(data, indent=2), encoding="utf-8")


def restore_cost_state_for_session(session_id: str, project_root: str) -> bool:
    """
    Restore cost state from disk for a previously saved session.

    Returns True if the state was restored, False if no matching file was found.
    Mirrors restoreCostStateForSession in cost-tracker.ts.
    """
    global _total_cost_usd, _model_usage, _has_unknown_model_cost

    cost_file = _session_cost_file(session_id, project_root)
    if not cost_file.exists():
        return False

    try:
        data = json.loads(cost_file.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return False

    if data.get("session_id") != session_id:
        return False

    _total_cost_usd = float(data.get("total_cost_usd", 0.0))
    _has_unknown_model_cost = bool(data.get("has_unknown_model_cost", False))

    raw_usage = data.get("model_usage", {})
    _model_usage = {}
    for model, u in raw_usage.items():
        _model_usage[model] = ModelUsage(
            input_tokens=int(u.get("input_tokens", 0)),
            output_tokens=int(u.get("output_tokens", 0)),
            cache_read_input_tokens=int(u.get("cache_read_input_tokens", 0)),
            cache_creation_input_tokens=int(u.get("cache_creation_input_tokens", 0)),
            web_search_requests=int(u.get("web_search_requests", 0)),
            cost_usd=float(u.get("cost_usd", 0.0)),
        )

    return True


def get_usage_for_model(model: str) -> ModelUsage | None:
    """Return the accumulated ModelUsage for a specific model, or None."""
    return _model_usage.get(model)

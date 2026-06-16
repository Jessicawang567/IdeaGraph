"""Global session state singleton.

Port of src/bootstrap/state.ts.

The TypeScript original uses a single process-wide module-level singleton.
The Python port stores state in a ``contextvars.ContextVar`` so that multiple
concurrent async sessions (e.g. SDK usage with asyncio tasks) each maintain
isolated state without clobbering each other.

Usage::

    state = init_session_state(session_id=str(uuid.uuid4()), cwd=os.getcwd())
    add_to_total_cost(0.005)
    print(get_total_cost_usd())
"""

from __future__ import annotations

import asyncio
import time
import uuid
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any


# ---------------------------------------------------------------------------
# Core state container
# ---------------------------------------------------------------------------


@dataclass
class SessionState:
    """All mutable per-session state.

    Never access this directly from outside this module — always use the
    module-level getter/setter functions so the ContextVar indirection is
    respected.
    """

    # --- Identity ---
    session_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    original_cwd: str = ""
    project_root: str | None = None
    cwd: str = ""

    # --- Cost / timing accumulators ---
    total_cost_usd: float = 0.0
    total_duration_ms: float = 0.0
    total_api_duration_ms: float = 0.0
    total_lines_added: int = 0
    total_lines_removed: int = 0

    # --- Token accumulators ---
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_cache_read_tokens: int = 0
    total_cache_creation_tokens: int = 0

    # --- Per-model token/cost breakdown ---
    # Keys are model identifiers; values mirror the TS ModelUsage shape:
    # {"inputTokens": int, "outputTokens": int, "cacheReadInputTokens": int,
    #  "cacheCreationInputTokens": int, "webSearchRequests": int, "costUSD": float}
    model_usage: dict[str, dict[str, Any]] = field(default_factory=dict)

    # --- Model selection ---
    # Overrides the default model for this session when set.
    model: str | None = None

    # --- Mode flags ---
    is_plan_mode: bool = False
    is_auto_mode: bool = False

    # --- Hook registry (populated by higher-level code) ---
    hooks: dict[str, Any] = field(default_factory=dict)

    # --- Cancellation ---
    # Set this event to signal an in-progress turn to abort.
    abort_controller: asyncio.Event | None = None

    # --- Timing ---
    session_start_time: float = field(default_factory=time.time)

    # --- Turn tracking ---
    turn_count: int = 0
    current_turn_input_tokens: int = 0
    current_turn_output_tokens: int = 0

    # --- Prompt-cache beta-header latches ---
    # Keys: "afkMode", "fastMode", "cacheEditing", "thinkingClear".
    # Latched to True once activated; stays True for the session lifetime so
    # that toggling modes does not bust the server-side prompt cache.
    beta_header_latch: dict[str, bool] = field(default_factory=dict)

    # --- Feature flags (GrowthBook / Statsig values, loaded at startup) ---
    feature_flags: dict[str, Any] = field(default_factory=dict)

    # --- Auth ---
    oauth_token: str | None = None

    # --- Cost metadata ---
    has_unknown_model_cost: bool = False


# ---------------------------------------------------------------------------
# ContextVar storage
# ---------------------------------------------------------------------------

# The sentinel is a lazily initialised default so that code that calls
# get_session_state() before init_session_state() gets a usable (empty)
# state rather than a LookupError.  In production callers should always
# call init_session_state() first.
_SESSION_STATE: ContextVar[SessionState] = ContextVar(
    "session_state",
    default=None,  # type: ignore[arg-type]
)


def get_session_state() -> SessionState:
    """Return the SessionState for the current context.

    Raises ``RuntimeError`` if ``init_session_state`` has not been called in
    this context (or any ancestor context).
    """
    state = _SESSION_STATE.get(None)
    if state is None:
        raise RuntimeError(
            "Session state has not been initialised.  "
            "Call init_session_state() before accessing state."
        )
    return state


def set_session_state(state: SessionState) -> None:
    """Replace the SessionState for the current context."""
    _SESSION_STATE.set(state)


def init_session_state(
    session_id: str,
    cwd: str,
    model: str | None = None,
) -> SessionState:
    """Create and install a fresh SessionState for the current context."""
    state = SessionState(
        session_id=session_id,
        original_cwd=cwd,
        project_root=cwd,
        cwd=cwd,
        model=model,
    )
    _SESSION_STATE.set(state)
    return state


# ---------------------------------------------------------------------------
# Identity getters / setters
# ---------------------------------------------------------------------------


def get_session_id() -> str:
    return get_session_state().session_id


def set_session_id(v: str) -> None:
    get_session_state().session_id = v


def get_original_cwd() -> str:
    return get_session_state().original_cwd


def set_original_cwd(v: str) -> None:
    get_session_state().original_cwd = v


def get_project_root() -> str | None:
    return get_session_state().project_root


def set_project_root(v: str | None) -> None:
    get_session_state().project_root = v


def get_cwd() -> str:
    return get_session_state().cwd


def set_cwd(v: str) -> None:
    get_session_state().cwd = v


# ---------------------------------------------------------------------------
# Model getters / setters
# ---------------------------------------------------------------------------


def get_model() -> str | None:
    return get_session_state().model


def set_model(v: str | None) -> None:
    get_session_state().model = v


# ---------------------------------------------------------------------------
# Mode flags
# ---------------------------------------------------------------------------


def get_is_plan_mode() -> bool:
    return get_session_state().is_plan_mode


def set_is_plan_mode(v: bool) -> None:
    get_session_state().is_plan_mode = v


def get_is_auto_mode() -> bool:
    return get_session_state().is_auto_mode


def set_is_auto_mode(v: bool) -> None:
    get_session_state().is_auto_mode = v


# ---------------------------------------------------------------------------
# Hooks
# ---------------------------------------------------------------------------


def get_hooks() -> dict[str, Any]:
    return get_session_state().hooks


def set_hooks(v: dict[str, Any]) -> None:
    get_session_state().hooks = v


# ---------------------------------------------------------------------------
# Cancellation
# ---------------------------------------------------------------------------


def get_abort_controller() -> asyncio.Event | None:
    return get_session_state().abort_controller


def set_abort_controller(v: asyncio.Event | None) -> None:
    get_session_state().abort_controller = v


# ---------------------------------------------------------------------------
# Timing
# ---------------------------------------------------------------------------


def get_session_start_time() -> float:
    return get_session_state().session_start_time


def get_total_duration_ms() -> float:
    """Elapsed wall-clock time since session start, in milliseconds."""
    return (time.time() - get_session_state().session_start_time) * 1000.0


# ---------------------------------------------------------------------------
# Turn tracking
# ---------------------------------------------------------------------------


def get_turn_count() -> int:
    return get_session_state().turn_count


def set_turn_count(v: int) -> None:
    get_session_state().turn_count = v


def increment_turn_count() -> int:
    s = get_session_state()
    s.turn_count += 1
    return s.turn_count


def get_current_turn_input_tokens() -> int:
    return get_session_state().current_turn_input_tokens


def set_current_turn_input_tokens(v: int) -> None:
    get_session_state().current_turn_input_tokens = v


def get_current_turn_output_tokens() -> int:
    return get_session_state().current_turn_output_tokens


def set_current_turn_output_tokens(v: int) -> None:
    get_session_state().current_turn_output_tokens = v


# ---------------------------------------------------------------------------
# Beta-header latches
# ---------------------------------------------------------------------------


def get_beta_header_latch() -> dict[str, bool]:
    return get_session_state().beta_header_latch


def set_beta_header_latch(v: dict[str, bool]) -> None:
    get_session_state().beta_header_latch = v


def latch_beta_header(key: str) -> None:
    """Sticky-set a single latch key to True.  Once set it never resets."""
    get_session_state().beta_header_latch[key] = True


def clear_beta_header_latches() -> None:
    """Reset all latches to empty (called on /clear and /compact)."""
    get_session_state().beta_header_latch.clear()


# ---------------------------------------------------------------------------
# Feature flags
# ---------------------------------------------------------------------------


def get_feature_flags() -> dict[str, Any]:
    return get_session_state().feature_flags


def set_feature_flags(v: dict[str, Any]) -> None:
    get_session_state().feature_flags = v


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------


def get_oauth_token() -> str | None:
    return get_session_state().oauth_token


def set_oauth_token(v: str | None) -> None:
    get_session_state().oauth_token = v


# ---------------------------------------------------------------------------
# Cost metadata
# ---------------------------------------------------------------------------


def get_has_unknown_model_cost() -> bool:
    return get_session_state().has_unknown_model_cost


def set_has_unknown_model_cost(v: bool = True) -> None:
    get_session_state().has_unknown_model_cost = v


# ---------------------------------------------------------------------------
# Cost / token helpers (the most frequently called paths)
# ---------------------------------------------------------------------------


def add_to_total_cost(cost_usd: float) -> None:
    """Add ``cost_usd`` to the running session total."""
    get_session_state().total_cost_usd += cost_usd


def add_tokens(
    input: int,
    output: int,
    cache_read: int,
    cache_creation: int,
) -> None:
    """Increment all four session-level token counters atomically."""
    s = get_session_state()
    s.total_input_tokens += input
    s.total_output_tokens += output
    s.total_cache_read_tokens += cache_read
    s.total_cache_creation_tokens += cache_creation


def update_model_usage(model: str, usage: dict[str, Any]) -> None:
    """Merge per-model usage data (mirrors TS addToTotalCostState).

    ``usage`` should follow the ModelUsage shape:
    ``{"inputTokens": int, "outputTokens": int, "cacheReadInputTokens": int,
       "cacheCreationInputTokens": int, "webSearchRequests": int,
       "costUSD": float}``
    """
    get_session_state().model_usage[model] = usage


def add_to_total_lines_changed(added: int, removed: int) -> None:
    s = get_session_state()
    s.total_lines_added += added
    s.total_lines_removed += removed


def get_total_lines_added() -> int:
    return get_session_state().total_lines_added


def get_total_lines_removed() -> int:
    return get_session_state().total_lines_removed


def reset_cost_state() -> None:
    """Zero all cost/duration/token accumulators (mirrors TS resetCostState).

    Called on /clear and /compact to start fresh accounting for the new
    conversation context.
    """
    s = get_session_state()
    s.total_cost_usd = 0.0
    s.total_duration_ms = 0.0
    s.total_api_duration_ms = 0.0
    s.total_lines_added = 0
    s.total_lines_removed = 0
    s.total_input_tokens = 0
    s.total_output_tokens = 0
    s.total_cache_read_tokens = 0
    s.total_cache_creation_tokens = 0
    s.has_unknown_model_cost = False
    s.model_usage = {}
    s.session_start_time = time.time()


def get_total_cost_usd() -> float:
    return get_session_state().total_cost_usd


def get_model_usage() -> dict[str, dict[str, Any]]:
    return get_session_state().model_usage


def get_total_input_tokens() -> int:
    return get_session_state().total_input_tokens


def get_total_output_tokens() -> int:
    return get_session_state().total_output_tokens


def get_total_cache_read_tokens() -> int:
    return get_session_state().total_cache_read_tokens


def get_total_cache_creation_tokens() -> int:
    return get_session_state().total_cache_creation_tokens

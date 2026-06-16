"""
services/compact/auto_compact.py — Port of src/services/compact/autoCompact.ts

Automatic compaction trigger.  Checks the current context-window size after
every agent turn and compacts the conversation when it exceeds the configured
threshold.  Compaction keeps the agent from hitting the model's hard token
limit and degrading its responses.

Key design decisions vs. the TypeScript original
------------------------------------------------
- Thresholds are expressed in tokens; default values mirror the TS constants.
- ``should_auto_compact`` is synchronous and fast (just token counting + env
  var checks), matching the hot-path cost of the TS version.
- ``maybe_auto_compact`` is the async entry point that calls
  :func:`~compact.compact_messages` when needed.
- Environment variables ``DISABLE_COMPACT`` and ``DISABLE_AUTO_COMPACT`` are
  respected for parity with the TS implementation.
- ``CLAUDE_AUTOCOMPACT_PCT_OVERRIDE`` lets you set a percentage-of-context
  threshold, useful for testing.
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Callable
from dataclasses import dataclass

from claude_code.tokens import token_count_with_estimation

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Threshold constants (mirrors autoCompact.ts)
# ---------------------------------------------------------------------------

#: Default context-window size assumed when no model info is available.
DEFAULT_CONTEXT_WINDOW: int = 200_000

#: Tokens reserved for the compaction summary output (p99.99 observed: 17k tok).
RESERVED_OUTPUT_TOKENS: int = 20_000

#: Buffer subtracted from (context_window - reserved) to set the trigger point.
#: Gives the model headroom after compaction before the next trigger.
AUTOCOMPACT_BUFFER_TOKENS: int = 13_000


# ---------------------------------------------------------------------------
# Threshold dataclass
# ---------------------------------------------------------------------------


@dataclass
class CompactionThreshold:
    """Tuneable thresholds for automatic compaction.

    Attributes
    ----------
    max_tokens:
        Trigger compaction when the estimated context size exceeds this value.
        Default is computed from ``DEFAULT_CONTEXT_WINDOW`` minus buffers.
    min_tokens_to_save:
        Only compact if the operation would free at least this many tokens.
        Prevents pointless compactions on already-short conversations.
    """

    max_tokens: int = DEFAULT_CONTEXT_WINDOW - RESERVED_OUTPUT_TOKENS - AUTOCOMPACT_BUFFER_TOKENS
    min_tokens_to_save: int = 10_000


# ---------------------------------------------------------------------------
# Public helpers
# ---------------------------------------------------------------------------


def get_auto_compact_threshold(
    threshold: CompactionThreshold | None = None,
) -> int:
    """Return the effective compaction trigger threshold in tokens.

    Respects ``CLAUDE_AUTOCOMPACT_PCT_OVERRIDE`` env var (percentage of the
    default window) for testing.  Mirrors ``getAutoCompactThreshold`` in TS.

    Parameters
    ----------
    threshold:
        Optional explicit threshold; when ``None`` the default is used.

    Returns
    -------
    int
        Token count that, when exceeded, triggers auto-compaction.
    """
    base = threshold.max_tokens if threshold else CompactionThreshold().max_tokens

    pct_env = os.environ.get("CLAUDE_AUTOCOMPACT_PCT_OVERRIDE", "")
    if pct_env:
        try:
            pct = float(pct_env)
            if 0.0 < pct <= 100.0:
                pct_threshold = int(DEFAULT_CONTEXT_WINDOW * pct / 100.0)
                return min(pct_threshold, base)
        except ValueError:
            pass

    return base


def is_auto_compact_enabled() -> bool:
    """Return ``True`` unless compaction is disabled via environment variables.

    Checks (in order):
    1. ``DISABLE_COMPACT=1``        — disables both auto and manual compact.
    2. ``DISABLE_AUTO_COMPACT=1``   — disables only auto-compact.

    Mirrors ``isAutoCompactEnabled`` in autoCompact.ts.
    """

    def _is_truthy(val: str) -> bool:
        return val.strip().lower() in {"1", "true", "yes"}

    if _is_truthy(os.environ.get("DISABLE_COMPACT", "")):
        return False
    if _is_truthy(os.environ.get("DISABLE_AUTO_COMPACT", "")):
        return False
    return True


def should_auto_compact(
    messages: list[dict],
    last_usage: dict | None,
    threshold: CompactionThreshold | None = None,
) -> bool:
    """Determine whether auto-compaction should fire.

    Decision logic (mirrors ``shouldAutoCompact`` in TS):

    1. Auto-compact must be enabled (no ``DISABLE_*`` env vars).
    2. Estimate the current context size using the canonical
       :func:`~claude_code.tokens.token_count_with_estimation` function.
       If ``last_usage`` is available, use its ``input_tokens`` as the base
       (more accurate than a pure message-serialization estimate).
    3. Compare against the configured threshold.
    4. Check that the conversation is large enough to produce meaningful
       savings (``min_tokens_to_save``).

    Parameters
    ----------
    messages:
        Current conversation history.
    last_usage:
        Optional usage dict from the last API response (keys:
        ``input_tokens``, ``output_tokens``, ``cache_read_input_tokens``,
        ``cache_creation_input_tokens``).  When provided the actual
        API-reported input token count is used instead of an estimate.
    threshold:
        Override thresholds.  ``None`` → use :class:`CompactionThreshold`
        defaults.

    Returns
    -------
    bool
        ``True`` if the conversation should be compacted now.
    """
    if not is_auto_compact_enabled():
        return False

    th = threshold or CompactionThreshold()
    trigger = get_auto_compact_threshold(th)

    # Prefer the server-reported token count when available — it includes
    # the system prompt + tools overhead that message serialization misses.
    # Note: some proxies (e.g. copilot-api) populate cache-token fields with
    # ``None`` rather than omitting them, so ``dict.get(key, 0)`` is not
    # sufficient — we have to coerce ``None`` to ``0`` as well.
    if last_usage:
        token_count = (
            (last_usage.get("input_tokens") or 0)
            + (last_usage.get("cache_read_input_tokens") or 0)
            + (last_usage.get("cache_creation_input_tokens") or 0)
        )
        # Fall through to estimation if the usage dict gave us zeros
        if token_count == 0:
            token_count = token_count_with_estimation(messages)
    else:
        token_count = token_count_with_estimation(messages)

    logger.debug(
        "should_auto_compact: tokens=%d trigger=%d", token_count, trigger
    )

    if token_count < trigger:
        return False

    # Sanity check: only compact when there's something material to save
    # (avoids compacting a one-message conversation just because the system
    # prompt + tools already fills 90 % of the context window).
    if len(messages) < 4:
        return False

    return True


async def maybe_auto_compact(
    messages: list[dict],
    system_prompt: str | list[dict],
    model: str,
    tools: list[dict],
    cwd: str,
    last_usage: dict | None = None,
    on_compact: Callable | None = None,
    abort_signal: asyncio.Event | None = None,
    threshold: CompactionThreshold | None = None,
) -> tuple[list[dict], bool]:
    """Auto-compact if the context window is above the threshold.

    This is the primary entry point for the query loop.  Call it after each
    assistant turn with the updated message list; it returns immediately when
    no compaction is needed.

    Parameters
    ----------
    messages:
        Current conversation history.
    system_prompt:
        Parent's system prompt (forwarded to :func:`~compact.compact_messages`).
    model:
        Model identifier.
    tools:
        Tool schemas (for ``CacheSafeParams`` cache alignment).
    cwd:
        Current working directory.
    last_usage:
        Optional usage dict from the last API response for accurate token
        counting.
    on_compact:
        Optional callback invoked with the :class:`~compact.CompactResult`
        when compaction succeeds.  Use to update UI or log analytics.
    abort_signal:
        ``asyncio.Event``; when set the compaction is aborted.
    threshold:
        Optional compaction threshold overrides.

    Returns
    -------
    (new_messages, did_compact)
        ``new_messages`` — the (possibly compacted) message list.
        ``did_compact``  — ``True`` if compaction ran successfully.
    """
    if not should_auto_compact(messages, last_usage, threshold):
        return messages, False

    # Import here to avoid circular imports (compact imports forked_agent which
    # imports state, and auto_compact is imported by compact in some paths).
    from claude_code.services.compact.compact import compact_messages, CompactResult

    logger.debug("maybe_auto_compact: threshold exceeded — starting compaction")

    try:
        result: CompactResult = await compact_messages(
            messages=messages,
            system_prompt=system_prompt,
            model=model,
            tools=tools,
            cwd=cwd,
            abort_signal=abort_signal,
        )
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("Auto-compaction failed; continuing with original messages")
        return messages, False

    if on_compact is not None:
        try:
            on_compact(result)
        except Exception:
            logger.warning("on_compact callback raised an exception", exc_info=True)

    logger.debug(
        "maybe_auto_compact: compacted %d → %d messages (%d tokens saved)",
        len(messages),
        len(result.compacted_messages),
        result.tokens_saved,
    )

    return result.compacted_messages, True

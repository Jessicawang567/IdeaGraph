"""
tokens.py — Port of src/utils/tokens.ts

Token counting utilities. The canonical function for measuring context window
size is ``token_count_with_estimation()``; use it for autocompact and session
memory thresholds rather than cumulative counting.
"""

from __future__ import annotations

import json
from typing import Any

# ---------------------------------------------------------------------------
# Sentinel values (mirrors SYNTHETIC_MODEL / SYNTHETIC_MESSAGES in TS)
# ---------------------------------------------------------------------------

# The synthetic model name used for injected placeholder messages.
SYNTHETIC_MODEL = "__synthetic__"

# Set of text values that mark a message as synthetic (injected, not from API).
SYNTHETIC_MESSAGE_TEXTS: frozenset[str] = frozenset(
    {
        "__synthetic_tool_result__",
        "__synthetic_compact__",
    }
)


# ---------------------------------------------------------------------------
# Usage extraction
# ---------------------------------------------------------------------------

def get_token_usage(message: dict) -> dict | None:
    """
    Extract the usage dict from an assistant message.

    Returns None when:
    - The message type is not 'assistant'
    - The message has no 'usage' field
    - The message is synthetic (placeholder / compact marker)

    Mirrors getTokenUsage in tokens.ts.
    """
    if message.get("type") != "assistant":
        return None

    inner = message.get("message", {})

    # Skip synthetic messages — they don't carry real API usage
    model = inner.get("model", "")
    if model == SYNTHETIC_MODEL:
        return None

    content = inner.get("content", [])
    if content:
        first = content[0]
        if (
            isinstance(first, dict)
            and first.get("type") == "text"
            and first.get("text") in SYNTHETIC_MESSAGE_TEXTS
        ):
            return None

    return inner.get("usage") or None


def get_token_count_from_usage(usage: dict) -> int:
    """
    Calculate total context window tokens from an API usage dict.

    Includes input_tokens + cache_creation_input_tokens +
    cache_read_input_tokens + output_tokens.

    Mirrors getTokenCountFromUsage in tokens.ts.
    """
    return (
        usage.get("input_tokens", 0)
        + usage.get("cache_creation_input_tokens", 0)
        + usage.get("cache_read_input_tokens", 0)
        + usage.get("output_tokens", 0)
    )


# ---------------------------------------------------------------------------
# Context-window estimation
# ---------------------------------------------------------------------------

def _rough_token_count_for_messages(messages: list[dict]) -> int:
    """
    Rough token estimate for a list of messages: total character length / 4.

    This intentionally mirrors roughTokenCountEstimationForMessages from
    tokenEstimation.ts — the heuristic is fast and good enough for threshold
    comparisons.
    """
    total_chars = 0
    for msg in messages:
        try:
            total_chars += len(json.dumps(msg))
        except (TypeError, ValueError):
            total_chars += len(str(msg))
    return total_chars // 4


def _get_assistant_message_id(message: dict) -> str | None:
    """Return the API response id for a non-synthetic assistant message."""
    if message.get("type") != "assistant":
        return None
    inner = message.get("message", {})
    if inner.get("model") == SYNTHETIC_MODEL:
        return None
    return inner.get("id") or None


def token_count_with_estimation(messages: list[dict]) -> int:
    """
    Get the current context window size in tokens.

    This is the CANONICAL function for measuring context size when checking
    thresholds (autocompact, session memory init, etc.).

    Algorithm:
    1. Walk backwards through messages looking for the last usage-bearing
       assistant record.
    2. When found, walk further back to the first sibling with the same
       message.id (handles parallel tool-call splits).
    3. Return getTokenCountFromUsage(usage) + rough estimate for any
       messages added since that anchor.
    4. If no usage found, return a rough estimate of the whole list.

    Mirrors tokenCountWithEstimation in tokens.ts.
    """
    i = len(messages) - 1
    while i >= 0:
        message = messages[i]
        usage = get_token_usage(message) if message else None
        if message and usage:
            # Walk back past any earlier sibling records from the same API
            # response (same message.id) so interleaved tool_results between
            # parallel tool-call splits are counted in the estimation slice.
            response_id = _get_assistant_message_id(message)
            if response_id:
                j = i - 1
                while j >= 0:
                    prior = messages[j]
                    prior_id = (
                        _get_assistant_message_id(prior) if prior else None
                    )
                    if prior_id == response_id:
                        i = j  # anchor moves back to the earlier sibling
                    elif prior_id is not None:
                        break  # hit a different API response — stop
                    j -= 1

            return get_token_count_from_usage(usage) + _rough_token_count_for_messages(
                messages[i + 1 :]
            )
        i -= 1

    return _rough_token_count_for_messages(messages)


# ---------------------------------------------------------------------------
# Convenience accessors that walk the message list
# ---------------------------------------------------------------------------

def token_count_from_last_api_response(messages: list[dict]) -> int:
    """
    Return the full context size (input + cache + output) from the last
    usage-bearing assistant message.  Returns 0 when no usage is found.
    """
    for message in reversed(messages):
        usage = get_token_usage(message) if message else None
        if usage:
            return get_token_count_from_usage(usage)
    return 0


def message_token_count_from_last_api_response(messages: list[dict]) -> int:
    """
    Return only the output_tokens from the last assistant message.

    WARNING: Do NOT use this for threshold comparisons — it only counts
    what Claude generated, not the full context window size.  Use
    token_count_with_estimation() for that.
    """
    for message in reversed(messages):
        usage = get_token_usage(message) if message else None
        if usage:
            return usage.get("output_tokens", 0)
    return 0


def get_current_usage(messages: list[dict]) -> dict | None:
    """
    Return the last assistant usage dict normalised to four integer fields,
    or None when no usage is found.

    Fields: input_tokens, output_tokens, cache_creation_input_tokens,
    cache_read_input_tokens.
    """
    for message in reversed(messages):
        usage = get_token_usage(message) if message else None
        if usage:
            return {
                "input_tokens": usage.get("input_tokens", 0),
                "output_tokens": usage.get("output_tokens", 0),
                "cache_creation_input_tokens": usage.get(
                    "cache_creation_input_tokens", 0
                ),
                "cache_read_input_tokens": usage.get("cache_read_input_tokens", 0),
            }
    return None


def does_most_recent_assistant_message_exceed_200k(messages: list[dict]) -> bool:
    """
    Return True when the last assistant message's context window exceeds 200k tokens.

    Mirrors doesMostRecentAssistantMessageExceed200k in tokens.ts.
    """
    threshold = 200_000
    last_asst = next(
        (m for m in reversed(messages) if m.get("type") == "assistant"), None
    )
    if last_asst is None:
        return False
    usage = get_token_usage(last_asst)
    if usage is None:
        return False
    return get_token_count_from_usage(usage) > threshold


def final_context_tokens_from_last_response(messages: list[dict]) -> int:
    """
    Return the final context window size from the last response's iterations.

    Falls back to input_tokens + output_tokens when no server-side tool loop
    occurred (no 'iterations' field).

    Mirrors finalContextTokensFromLastResponse in tokens.ts.
    """
    for message in reversed(messages):
        usage = get_token_usage(message) if message else None
        if usage:
            iterations = usage.get("iterations")
            if iterations and len(iterations) > 0:
                last = iterations[-1]
                return last.get("input_tokens", 0) + last.get("output_tokens", 0)
            return usage.get("input_tokens", 0) + usage.get("output_tokens", 0)
    return 0

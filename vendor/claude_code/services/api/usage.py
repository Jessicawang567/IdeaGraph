"""
services/api/usage.py — Port of src/services/api/emptyUsage.ts usage tracking.

Simple usage accumulation helpers for streaming API responses. Each
MessageStartEvent and MessageDeltaEvent from the Anthropic SDK carries
partial usage counters; this module merges them into a running total.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass


# ---------------------------------------------------------------------------
# Usage dataclass
# ---------------------------------------------------------------------------

@dataclass
class Usage:
    """Accumulated token usage for a single API call."""

    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def accumulate_usage(current: Usage, new: dict) -> Usage:
    """
    Merge *new* usage counters (from a streaming API event) into *current*.

    *new* is typically the raw ``usage`` dict from:
    - ``MessageStartEvent.message.usage``
    - ``MessageDeltaEvent.usage``

    Missing keys in *new* are treated as 0, so partial updates are safe.
    Returns a new Usage instance; *current* is not mutated.
    """
    return Usage(
        input_tokens=(
            current.input_tokens
            + int(new.get("input_tokens") or 0)
        ),
        output_tokens=(
            current.output_tokens
            + int(new.get("output_tokens") or 0)
        ),
        cache_read_input_tokens=(
            current.cache_read_input_tokens
            + int(new.get("cache_read_input_tokens") or 0)
        ),
        cache_creation_input_tokens=(
            current.cache_creation_input_tokens
            + int(new.get("cache_creation_input_tokens") or 0)
        ),
    )


def usage_to_dict(usage: Usage) -> dict:
    """Convert *usage* to a plain dict for JSON serialisation."""
    return asdict(usage)

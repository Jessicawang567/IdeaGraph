"""
model/model.py — Port of src/utils/model/model.ts and src/utils/model/configs.ts

Model selection, canonical-name resolution, and alias expansion.

@[MODEL LAUNCH]: When a new model launches, update:
  1. ALL_MODEL_CONFIGS — add the provider-specific IDs
  2. first_party_name_to_canonical() — add the canonical name mapping
  3. MODEL_COSTS in model_cost.py
"""

from __future__ import annotations

import os
import re
from typing import Any


# ---------------------------------------------------------------------------
# Model config tables  (from src/utils/model/configs.ts)
# Keys match the TypeScript ALL_MODEL_CONFIGS object (camelCase short names).
# ---------------------------------------------------------------------------

ALL_MODEL_CONFIGS: dict[str, dict[str, str]] = {
    "haiku35": {
        "firstParty": "claude-3-5-haiku-20241022",
        "bedrock":    "us.anthropic.claude-3-5-haiku-20241022-v1:0",
        "vertex":     "claude-3-5-haiku@20241022",
        "foundry":    "claude-3-5-haiku",
    },
    "haiku45": {
        "firstParty": "claude-haiku-4-5-20251001",
        "bedrock":    "us.anthropic.claude-haiku-4-5-20251001-v1:0",
        "vertex":     "claude-haiku-4-5@20251001",
        "foundry":    "claude-haiku-4-5",
    },
    "sonnet35": {
        "firstParty": "claude-3-5-sonnet-20241022",
        "bedrock":    "anthropic.claude-3-5-sonnet-20241022-v2:0",
        "vertex":     "claude-3-5-sonnet-v2@20241022",
        "foundry":    "claude-3-5-sonnet",
    },
    "sonnet37": {
        "firstParty": "claude-3-7-sonnet-20250219",
        "bedrock":    "us.anthropic.claude-3-7-sonnet-20250219-v1:0",
        "vertex":     "claude-3-7-sonnet@20250219",
        "foundry":    "claude-3-7-sonnet",
    },
    "sonnet40": {
        "firstParty": "claude-sonnet-4-20250514",
        "bedrock":    "us.anthropic.claude-sonnet-4-20250514-v1:0",
        "vertex":     "claude-sonnet-4@20250514",
        "foundry":    "claude-sonnet-4",
    },
    "sonnet45": {
        "firstParty": "claude-sonnet-4-5-20250929",
        "bedrock":    "us.anthropic.claude-sonnet-4-5-20250929-v1:0",
        "vertex":     "claude-sonnet-4-5@20250929",
        "foundry":    "claude-sonnet-4-5",
    },
    "sonnet46": {
        "firstParty": "claude-sonnet-4-6",
        "bedrock":    "us.anthropic.claude-sonnet-4-6",
        "vertex":     "claude-sonnet-4-6",
        "foundry":    "claude-sonnet-4-6",
    },
    "opus40": {
        "firstParty": "claude-opus-4-20250514",
        "bedrock":    "us.anthropic.claude-opus-4-20250514-v1:0",
        "vertex":     "claude-opus-4@20250514",
        "foundry":    "claude-opus-4",
    },
    "opus41": {
        "firstParty": "claude-opus-4-1-20250805",
        "bedrock":    "us.anthropic.claude-opus-4-1-20250805-v1:0",
        "vertex":     "claude-opus-4-1@20250805",
        "foundry":    "claude-opus-4-1",
    },
    "opus45": {
        "firstParty": "claude-opus-4-5-20251101",
        "bedrock":    "us.anthropic.claude-opus-4-5-20251101-v1:0",
        "vertex":     "claude-opus-4-5@20251101",
        "foundry":    "claude-opus-4-5",
    },
    "opus46": {
        "firstParty": "claude-opus-4-6",
        "bedrock":    "us.anthropic.claude-opus-4-6-v1",
        "vertex":     "claude-opus-4-6",
        "foundry":    "claude-opus-4-6",
    },
}

# Canonical first-party IDs indexed by short key for fast lookup
_CANONICAL_IDS: dict[str, str] = {
    k: v["firstParty"] for k, v in ALL_MODEL_CONFIGS.items()
}

# Reverse mapping: canonical first-party ID → short key
_CANONICAL_TO_KEY: dict[str, str] = {v: k for k, v in _CANONICAL_IDS.items()}


# ---------------------------------------------------------------------------
# Defaults  (mirrors getDefaultOpusModel / getDefaultSonnetModel / etc.)
# ---------------------------------------------------------------------------

DEFAULT_MODEL = "claude-sonnet-4-6"   # default for PAYG / API key users
DEFAULT_OPUS_MODEL = "claude-opus-4-6"
DEFAULT_SONNET_MODEL = "claude-sonnet-4-6"  # 3P may use sonnet45
DEFAULT_HAIKU_MODEL = "claude-haiku-4-5"


def get_default_opus_model() -> str:
    """Return the current default Opus model ID."""
    return os.environ.get("ANTHROPIC_DEFAULT_OPUS_MODEL") or ALL_MODEL_CONFIGS["opus46"]["firstParty"]


def get_default_sonnet_model() -> str:
    """Return the current default Sonnet model ID (provider-aware)."""
    if os.environ.get("ANTHROPIC_DEFAULT_SONNET_MODEL"):
        return os.environ["ANTHROPIC_DEFAULT_SONNET_MODEL"]
    from claude_code.model.providers import get_provider_from_env, Provider
    if get_provider_from_env() != Provider.ANTHROPIC:
        return ALL_MODEL_CONFIGS["sonnet45"]["firstParty"]
    return ALL_MODEL_CONFIGS["sonnet46"]["firstParty"]


def get_default_haiku_model() -> str:
    """Return the current default Haiku model ID."""
    return os.environ.get("ANTHROPIC_DEFAULT_HAIKU_MODEL") or ALL_MODEL_CONFIGS["haiku45"]["firstParty"]


# ---------------------------------------------------------------------------
# User-visible model aliases  (from src/utils/model/aliases.ts)
# ---------------------------------------------------------------------------

# The canonical alias list.  Note: 'opusplan' resolves to Sonnet by default
# and switches to Opus when the permission mode is 'plan'.
MODEL_ALIASES: list[str] = [
    "sonnet",
    "opus",
    "haiku",
    "best",
    "sonnet[1m]",
    "opus[1m]",
    "opusplan",
]

# Family aliases that act as wildcards in the availableModels allowlist
MODEL_FAMILY_ALIASES: list[str] = ["sonnet", "opus", "haiku"]


def is_model_alias(model: str) -> bool:
    """Return True when *model* is a known alias string."""
    return model.lower() in MODEL_ALIASES


# ---------------------------------------------------------------------------
# Canonical-name resolution  (mirrors firstPartyNameToCanonical in model.ts)
# ---------------------------------------------------------------------------

def first_party_name_to_canonical(name: str) -> str:
    """
    Strip date/provider suffixes and return a canonical short name.

    Input must already be a first-party-format ID or close to it (e.g.
    'claude-3-7-sonnet-20250219', 'us.anthropic.claude-opus-4-6-v1:0').
    Does NOT read settings; safe at module top-level.

    Mirrors firstPartyNameToCanonical in model.ts.
    Order matters: check more-specific versions before less-specific ones.
    """
    n = name.lower()

    # Claude 4+ models — check versioned variants first
    if "claude-opus-4-6" in n:    return "claude-opus-4-6"
    if "claude-opus-4-5" in n:    return "claude-opus-4-5"
    if "claude-opus-4-1" in n:    return "claude-opus-4-1"
    if "claude-opus-4" in n:      return "claude-opus-4"

    if "claude-sonnet-4-6" in n:  return "claude-sonnet-4-6"
    if "claude-sonnet-4-5" in n:  return "claude-sonnet-4-5"
    if "claude-sonnet-4" in n:    return "claude-sonnet-4"

    if "claude-haiku-4-5" in n:   return "claude-haiku-4-5"

    # Claude 3.x models
    if "claude-3-7-sonnet" in n:  return "claude-3-7-sonnet"
    if "claude-3-5-sonnet" in n:  return "claude-3-5-sonnet"
    if "claude-3-5-haiku" in n:   return "claude-3-5-haiku"
    if "claude-3-opus" in n:      return "claude-3-opus"
    if "claude-3-sonnet" in n:    return "claude-3-sonnet"
    if "claude-3-haiku" in n:     return "claude-3-haiku"

    # Generic fallback: extract leading 'claude-...' segment
    m = re.match(r"(claude-(\d+-\d+-)?\w+)", n)
    if m and m.group(1):
        return m.group(1)
    return n


def get_canonical_name(full_model_name: str) -> str:
    """
    Map a full model name to its canonical short name, unified across providers.

    e.g. 'claude-3-5-haiku-20241022' and
         'us.anthropic.claude-3-5-haiku-20241022-v1:0'
    both map to 'claude-3-5-haiku'.

    Mirrors getCanonicalName in model.ts.
    """
    # Strip any [1m] / [2m] suffix before resolution
    name = re.sub(r"\[(\d+)m\]", "", full_model_name, flags=re.IGNORECASE).strip()
    return first_party_name_to_canonical(name)


# ---------------------------------------------------------------------------
# Model-string resolver  (mirrors parseUserSpecifiedModel in model.ts)
# ---------------------------------------------------------------------------

_LEGACY_OPUS_FIRST_PARTY: frozenset[str] = frozenset(
    {
        "claude-opus-4-20250514",
        "claude-opus-4-1-20250805",
        "claude-opus-4-0",
        "claude-opus-4-1",
    }
)


def resolve_model(name: str) -> str:
    """
    Return a full model name for use in API calls, resolving aliases.

    Supports:
    - Alias strings: 'sonnet', 'opus', 'haiku', 'best', 'opusplan'
    - [1m] suffix on any alias: 'opus[1m]', 'sonnet[1m]'
    - Full model IDs pass through unchanged (with [1m] stripped for the base)

    Mirrors parseUserSpecifiedModel in model.ts.
    """
    trimmed = name.strip()
    normalized = trimmed.lower()

    has_1m = "[1m]" in normalized
    base = normalized.replace("[1m]", "").strip() if has_1m else normalized
    suffix = "[1m]" if has_1m else ""

    if is_model_alias(base):
        if base == "opusplan":
            return get_default_sonnet_model() + suffix
        if base == "sonnet":
            return get_default_sonnet_model() + suffix
        if base == "haiku":
            return get_default_haiku_model() + suffix
        if base in ("opus", "best"):
            return get_default_opus_model() + suffix

    # Silently remap legacy Opus 4.0/4.1 on first-party to current default
    from claude_code.model.providers import get_provider_from_env, Provider
    if (
        get_provider_from_env() == Provider.ANTHROPIC
        and base in _LEGACY_OPUS_FIRST_PARTY
        and not _is_env_truthy(os.environ.get("CLAUDE_CODE_DISABLE_LEGACY_MODEL_REMAP"))
    ):
        return get_default_opus_model() + suffix

    # Preserve original case for custom deployment IDs (e.g. Azure Foundry)
    if has_1m:
        base_orig = trimmed.replace("[1m]", "").replace("[1M]", "").strip()
        return base_orig + "[1m]"
    return trimmed


# ---------------------------------------------------------------------------
# Model-family predicates
# ---------------------------------------------------------------------------

def is_claude_model(model: str) -> bool:
    """Return True when *model* is any Claude model."""
    return "claude" in model.lower()


def is_claude_4_model(model: str) -> bool:
    """Return True when *model* belongs to the Claude 4.x family."""
    canonical = get_canonical_name(model)
    return bool(
        re.search(r"claude-(opus|sonnet|haiku)-4", canonical)
    )


def is_claude_3_7_model(model: str) -> bool:
    """Return True when *model* is a Claude 3.7 model."""
    return "claude-3-7" in get_canonical_name(model)


def is_claude_3_5_model(model: str) -> bool:
    """Return True when *model* is a Claude 3.5 model."""
    return "claude-3-5" in get_canonical_name(model)


def get_model_family(model: str) -> str:
    """
    Return the high-level family name for *model*.

    Possible return values: 'opus', 'sonnet', 'haiku', 'unknown'.
    """
    canonical = get_canonical_name(model)
    if "opus" in canonical:
        return "opus"
    if "sonnet" in canonical:
        return "sonnet"
    if "haiku" in canonical:
        return "haiku"
    return "unknown"


def normalize_model_string_for_api(model: str) -> str:
    """Strip [1m] / [2m] suffixes before sending to the API."""
    return re.sub(r"\[(\d+)m\]", "", model, flags=re.IGNORECASE)


# ---------------------------------------------------------------------------
# Utility
# ---------------------------------------------------------------------------

def _is_env_truthy(val: str | None) -> bool:
    if val is None:
        return False
    return val.strip().lower() in {"1", "true", "yes"}

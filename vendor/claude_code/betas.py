"""
betas.py — Port of src/utils/betas.ts and src/constants/betas.ts

Per-model beta header selection. The beta lists are CRITICAL for prompt-cache
parity — changing them causes cache misses. Keep in sync with the TS source.
"""

from __future__ import annotations

import functools
import os
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    pass

# ---------------------------------------------------------------------------
# Beta header string constants  (from src/constants/betas.ts)
# Keep these in sync with the TypeScript source — exact string values matter.
# ---------------------------------------------------------------------------

CLAUDE_CODE_20250219_BETA_HEADER: str = "claude-code-20250219"
INTERLEAVED_THINKING_BETA_HEADER: str = "interleaved-thinking-2025-05-14"
CONTEXT_1M_BETA_HEADER: str = "context-1m-2025-08-07"
CONTEXT_MANAGEMENT_BETA_HEADER: str = "context-management-2025-06-27"
STRUCTURED_OUTPUTS_BETA_HEADER: str = "structured-outputs-2025-12-15"
WEB_SEARCH_BETA_HEADER: str = "web-search-2025-03-05"

# Tool search beta headers differ by provider:
# - Claude API / Foundry: advanced-tool-use-2025-11-20
# - Vertex AI / Bedrock: tool-search-tool-2025-10-19
TOOL_SEARCH_BETA_HEADER_1P: str = "advanced-tool-use-2025-11-20"
TOOL_SEARCH_BETA_HEADER_3P: str = "tool-search-tool-2025-10-19"

EFFORT_BETA_HEADER: str = "effort-2025-11-24"
TASK_BUDGETS_BETA_HEADER: str = "task-budgets-2026-03-13"
PROMPT_CACHING_SCOPE_BETA_HEADER: str = "prompt-caching-scope-2026-01-05"
FAST_MODE_BETA_HEADER: str = "fast-mode-2026-02-01"
REDACT_THINKING_BETA_HEADER: str = "redact-thinking-2026-02-12"
TOKEN_EFFICIENT_TOOLS_BETA_HEADER: str = "token-efficient-tools-2026-03-28"
ADVISOR_BETA_HEADER: str = "advisor-tool-2026-03-01"

# OAuth beta header  (from src/constants/oauth.ts)
OAUTH_BETA_HEADER: str = "oauth-2025-04-20"

# Bedrock only supports a limited number of beta headers and only through
# extraBodyParams. This set maintains the beta strings that should be in
# Bedrock extraBodyParams *and not* in Bedrock headers.
BEDROCK_EXTRA_PARAMS_HEADERS: frozenset[str] = frozenset(
    {
        INTERLEAVED_THINKING_BETA_HEADER,
        CONTEXT_1M_BETA_HEADER,
        TOOL_SEARCH_BETA_HEADER_3P,
    }
)

# Betas allowed on Vertex countTokens API. Other betas cause 400 errors.
VERTEX_COUNT_TOKENS_ALLOWED_BETAS: frozenset[str] = frozenset(
    {
        CLAUDE_CODE_20250219_BETA_HEADER,
        INTERLEAVED_THINKING_BETA_HEADER,
        CONTEXT_MANAGEMENT_BETA_HEADER,
    }
)

# SDK-provided betas allowed for API-key users (allowlist for custom beta injection)
ALLOWED_SDK_BETAS: list[str] = [CONTEXT_1M_BETA_HEADER]


# ---------------------------------------------------------------------------
# Model capability helpers  (mirror modelSupports* functions in betas.ts)
# ---------------------------------------------------------------------------

def model_supports_isp(model: str) -> bool:
    """
    Return True when the model supports interleaved streaming / thinking (ISP).

    Mirrors modelSupportsISP in betas.ts:
    - firstParty: all non-claude-3-x models
    - bedrock/vertex: only claude-opus-4 / claude-sonnet-4 families
    - foundry: all models
    """
    from claude_code.model.model import get_canonical_name
    from claude_code.model.providers import get_provider, Provider

    canonical = get_canonical_name(model)
    provider = get_provider(model, None)  # type: ignore[arg-type]

    if provider == Provider.FOUNDRY:
        return True
    if provider == Provider.ANTHROPIC:
        return "claude-3-" not in canonical
    # Bedrock / Vertex
    return "claude-opus-4" in canonical or "claude-sonnet-4" in canonical


def _vertex_model_supports_web_search(model: str) -> bool:
    """Web search is supported on Claude 4.0+ models on Vertex."""
    from claude_code.model.model import get_canonical_name
    canonical = get_canonical_name(model)
    return (
        "claude-opus-4" in canonical
        or "claude-sonnet-4" in canonical
        or "claude-haiku-4" in canonical
    )


def model_supports_context_management(model: str) -> bool:
    """
    Return True when the model supports context management (thinking preservation).

    Claude 4+ models only. Foundry always returns True.
    """
    from claude_code.model.model import get_canonical_name
    from claude_code.model.providers import get_provider, Provider

    canonical = get_canonical_name(model)
    provider = get_provider(model, None)  # type: ignore[arg-type]

    if provider == Provider.FOUNDRY:
        return True
    if provider == Provider.ANTHROPIC:
        return "claude-3-" not in canonical
    return (
        "claude-opus-4" in canonical
        or "claude-sonnet-4" in canonical
        or "claude-haiku-4" in canonical
    )


def model_supports_structured_outputs(model: str) -> bool:
    """
    Return True when the model supports structured outputs (strict tool schemas).

    Only firstParty and Foundry providers currently; Bedrock/Vertex not yet.
    """
    from claude_code.model.model import get_canonical_name
    from claude_code.model.providers import get_provider, Provider

    canonical = get_canonical_name(model)
    provider = get_provider(model, None)  # type: ignore[arg-type]

    if provider not in (Provider.ANTHROPIC, Provider.FOUNDRY):
        return False
    return (
        "claude-sonnet-4-6" in canonical
        or "claude-sonnet-4-5" in canonical
        or "claude-opus-4-1" in canonical
        or "claude-opus-4-5" in canonical
        or "claude-opus-4-6" in canonical
        or "claude-haiku-4-5" in canonical
    )


def model_supports_auto_mode(model: str) -> bool:
    """
    Return True when the model supports auto mode (PI probes / transcript classifier).

    External (non-ant) users: firstParty only, claude-opus-4-6 / claude-sonnet-4-6+.
    """
    from claude_code.model.model import get_canonical_name
    from claude_code.model.providers import get_provider, Provider

    canonical = get_canonical_name(model)
    provider = get_provider(model, None)  # type: ignore[arg-type]

    if provider != Provider.ANTHROPIC:
        return False
    import re
    return bool(re.match(r"^claude-(opus|sonnet)-4-6", canonical))


# ---------------------------------------------------------------------------
# Provider routing helpers
# ---------------------------------------------------------------------------

def should_include_first_party_only_betas() -> bool:
    """Return True for firstParty or foundry providers when experimental betas are enabled."""
    from claude_code.model.providers import get_provider_from_env, Provider
    provider = get_provider_from_env()
    if provider not in (Provider.ANTHROPIC, Provider.FOUNDRY):
        return False
    return not _is_env_truthy(os.environ.get("CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS"))


def should_use_global_cache_scope() -> bool:
    """Global-scope prompt caching is firstParty only."""
    from claude_code.model.providers import get_provider_from_env, Provider
    return (
        get_provider_from_env() == Provider.ANTHROPIC
        and not _is_env_truthy(
            os.environ.get("CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS")
        )
    )


def get_tool_search_beta_header() -> str:
    """Return the correct tool-search beta header for the current API provider."""
    from claude_code.model.providers import get_provider_from_env, Provider
    provider = get_provider_from_env()
    if provider in (Provider.VERTEX, Provider.BEDROCK):
        return TOOL_SEARCH_BETA_HEADER_3P
    return TOOL_SEARCH_BETA_HEADER_1P


# ---------------------------------------------------------------------------
# Main beta selection function  (mirrors getAllModelBetas in betas.ts)
# ---------------------------------------------------------------------------

# Simple module-level cache keyed by (model, is_subscriber, provider, env fingerprint)
# The TS uses lodash memoize; we use a plain dict.  Call clear_betas_caches()
# after any auth or settings change.
_all_model_betas_cache: dict[str, list[str]] = {}
_model_betas_cache: dict[str, list[str]] = {}
_bedrock_extra_body_betas_cache: dict[str, list[str]] = {}


def clear_betas_caches() -> None:
    """Clear all cached beta lists. Call after auth or settings changes."""
    _all_model_betas_cache.clear()
    _model_betas_cache.clear()
    _bedrock_extra_body_betas_cache.clear()


def _is_claude_ai_subscriber() -> bool:
    """
    Thin shim — returns True when the user authenticated via Claude.ai OAuth.
    Reads the same env var path that auth.py's resolve_credentials uses.
    """
    from claude_code.auth import get_auth_type, AUTH_TYPE_CLAUDE_AI
    return get_auth_type() == AUTH_TYPE_CLAUDE_AI


def _has_1m_context(model: str) -> bool:
    """Return True when the model string carries a '[1m]' suffix."""
    return "[1m]" in model.lower()


def get_all_model_betas(model: str) -> list[str]:
    """
    Return the full list of beta headers for *model*, irrespective of provider.

    Mirrors getAllModelBetas (memoized) in betas.ts.  The list is cached per
    model string; call clear_betas_caches() after auth changes.
    """
    if model in _all_model_betas_cache:
        return list(_all_model_betas_cache[model])

    from claude_code.model.model import get_canonical_name
    from claude_code.model.providers import get_provider_from_env, Provider

    canonical = get_canonical_name(model)
    is_haiku = "haiku" in canonical
    provider = get_provider_from_env()
    include_1p_betas = should_include_first_party_only_betas()

    betas: list[str] = []

    # All non-Haiku models get the core claude-code beta header.
    if not is_haiku:
        betas.append(CLAUDE_CODE_20250219_BETA_HEADER)

    # Claude.ai OAuth subscribers get the oauth beta header.
    if _is_claude_ai_subscriber():
        betas.append(OAUTH_BETA_HEADER)

    # 1M context window beta.
    if _has_1m_context(model):
        betas.append(CONTEXT_1M_BETA_HEADER)

    # Interleaved thinking / streaming-prefill.
    if (
        not _is_env_truthy(os.environ.get("DISABLE_INTERLEAVED_THINKING"))
        and model_supports_isp(model)
    ):
        betas.append(INTERLEAVED_THINKING_BETA_HEADER)

    # Redact thinking on interactive sessions (firstParty / foundry only).
    # Omitted for non-interactive (SDK / print mode) so callers see summaries.
    if (
        include_1p_betas
        and model_supports_isp(model)
        and not _is_env_truthy(os.environ.get("CLAUDE_CODE_NON_INTERACTIVE"))
    ):
        betas.append(REDACT_THINKING_BETA_HEADER)

    # Context management (thinking preservation) for Claude 4+ models.
    if include_1p_betas and model_supports_context_management(model):
        betas.append(CONTEXT_MANAGEMENT_BETA_HEADER)

    # Structured outputs (firstParty / foundry, feature-gated).
    if (
        include_1p_betas
        and model_supports_structured_outputs(model)
        and _is_env_truthy(os.environ.get("CLAUDE_CODE_ENABLE_STRUCTURED_OUTPUTS"))
    ):
        betas.append(STRUCTURED_OUTPUTS_BETA_HEADER)

    # Web search on Vertex (Claude 4.0+ models only).
    if provider == Provider.VERTEX and _vertex_model_supports_web_search(model):
        betas.append(WEB_SEARCH_BETA_HEADER)

    # Foundry always supports web search.
    if provider == Provider.FOUNDRY:
        betas.append(WEB_SEARCH_BETA_HEADER)

    # Prompt caching scope (firstParty only; the header is a no-op without a scope field).
    if include_1p_betas:
        betas.append(PROMPT_CACHING_SCOPE_BETA_HEADER)

    # User-supplied betas via ANTHROPIC_BETAS env var (comma-separated).
    extra = os.environ.get("ANTHROPIC_BETAS", "")
    if extra:
        for b in extra.split(","):
            b = b.strip()
            if b:
                betas.append(b)

    _all_model_betas_cache[model] = betas
    return list(betas)


def get_model_betas(model: str) -> list[str]:
    """
    Return the beta headers to include in the API request *betas* field.

    For Bedrock, strips headers that must go in extraBodyParams instead.
    Mirrors getModelBetas in betas.ts.
    """
    if model in _model_betas_cache:
        return list(_model_betas_cache[model])

    from claude_code.model.providers import get_provider_from_env, Provider

    all_betas = get_all_model_betas(model)
    if get_provider_from_env() == Provider.BEDROCK:
        result = [b for b in all_betas if b not in BEDROCK_EXTRA_PARAMS_HEADERS]
    else:
        result = list(all_betas)

    _model_betas_cache[model] = result
    return list(result)


def get_bedrock_extra_body_params_betas(model: str) -> list[str]:
    """
    Return beta headers that must go into Bedrock's extraBodyParams, not headers.
    Mirrors getBedrockExtraBodyParamsBetas in betas.ts.
    """
    if model in _bedrock_extra_body_betas_cache:
        return list(_bedrock_extra_body_betas_cache[model])

    all_betas = get_all_model_betas(model)
    result = [b for b in all_betas if b in BEDROCK_EXTRA_PARAMS_HEADERS]
    _bedrock_extra_body_betas_cache[model] = result
    return list(result)


def get_merged_betas(model: str, is_agentic_query: bool = False) -> list[str]:
    """
    Merge SDK-provided betas with auto-detected model betas.

    *is_agentic_query*: When True, ensures claude-code beta headers are present
    even for Haiku (non-agentic Haiku calls omit them by default).

    Mirrors getMergedBetas in betas.ts.
    """
    base_betas = list(get_model_betas(model))

    if is_agentic_query:
        if CLAUDE_CODE_20250219_BETA_HEADER not in base_betas:
            base_betas.append(CLAUDE_CODE_20250219_BETA_HEADER)

    # SDK betas (user-injected via options) — filtered by filter_allowed_sdk_betas
    sdk_betas: list[str] | None = _get_sdk_betas_from_env()
    if sdk_betas:
        for b in sdk_betas:
            if b not in base_betas:
                base_betas.append(b)

    return base_betas


def filter_allowed_sdk_betas(sdk_betas: list[str] | None) -> list[str] | None:
    """
    Filter SDK-provided betas to only include allowed ones.

    Claude.ai subscribers may not inject custom betas. Returns None when no
    valid betas remain.  Mirrors filterAllowedSdkBetas in betas.ts.
    """
    if not sdk_betas:
        return None
    if _is_claude_ai_subscriber():
        return None
    allowed = [b for b in sdk_betas if b in ALLOWED_SDK_BETAS]
    return allowed if allowed else None


def _get_sdk_betas_from_env() -> list[str] | None:
    """Read user-injected SDK betas from CLAUDE_CODE_SDK_BETAS env var."""
    raw = os.environ.get("CLAUDE_CODE_SDK_BETAS", "")
    if not raw:
        return None
    betas = [b.strip() for b in raw.split(",") if b.strip()]
    return filter_allowed_sdk_betas(betas)


# ---------------------------------------------------------------------------
# Small utility
# ---------------------------------------------------------------------------

def _is_env_truthy(val: str | None) -> bool:
    if val is None:
        return False
    return val.strip().lower() in {"1", "true", "yes"}

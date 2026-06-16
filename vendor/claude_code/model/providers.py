"""
model/providers.py — Port of src/utils/model/providers.ts

Multi-provider routing: reads environment variables to determine which
inference provider is active, then returns the appropriate Anthropic SDK
client instance.
"""

from __future__ import annotations

import os
from enum import Enum
from typing import Any


# ---------------------------------------------------------------------------
# Provider enum
# ---------------------------------------------------------------------------

class Provider(str, Enum):
    """The inference provider to use for API requests."""
    ANTHROPIC = "anthropic"   # First-party Anthropic API (default)
    BEDROCK   = "bedrock"     # AWS Bedrock
    VERTEX    = "vertex"      # Google Cloud Vertex AI
    FOUNDRY   = "foundry"     # Azure AI Foundry / Anthropic Foundry
    # Alias kept for callers that use the "azure" label
    AZURE     = "foundry"     # resolves to foundry internally


# ---------------------------------------------------------------------------
# Environment-based provider resolution
# ---------------------------------------------------------------------------

def _is_env_truthy(val: str | None) -> bool:
    if val is None:
        return False
    return val.strip().lower() in {"1", "true", "yes"}


def get_provider_from_env() -> Provider:
    """
    Return the active Provider by inspecting environment variables.

    Priority (mirrors getAPIProvider in providers.ts):
    1. CLAUDE_CODE_USE_BEDROCK → Provider.BEDROCK
    2. CLAUDE_CODE_USE_VERTEX  → Provider.VERTEX
    3. CLAUDE_CODE_USE_FOUNDRY → Provider.FOUNDRY
    4. Default                 → Provider.ANTHROPIC
    """
    if _is_env_truthy(os.environ.get("CLAUDE_CODE_USE_BEDROCK")):
        return Provider.BEDROCK
    if _is_env_truthy(os.environ.get("CLAUDE_CODE_USE_VERTEX")):
        return Provider.VERTEX
    if _is_env_truthy(os.environ.get("CLAUDE_CODE_USE_FOUNDRY")):
        return Provider.FOUNDRY
    return Provider.ANTHROPIC


def get_provider(model: str, auth_type: str | None) -> Provider:
    """
    Return the Provider for *model* given the active *auth_type*.

    *auth_type* is the value returned by ``claude_code.auth.get_auth_type()``.
    When None, the provider is resolved purely from environment variables.
    """
    # Environment variables take precedence over auth_type
    env_provider = get_provider_from_env()
    if env_provider != Provider.ANTHROPIC:
        return env_provider

    # Auth-type hints (Claude.ai OAuth still uses first-party API)
    if auth_type in ("bedrock",):
        return Provider.BEDROCK
    if auth_type in ("vertex",):
        return Provider.VERTEX
    if auth_type in ("foundry", "azure"):
        return Provider.FOUNDRY

    return Provider.ANTHROPIC


def is_first_party_anthropic_base_url() -> bool:
    """
    Return True when ANTHROPIC_BASE_URL is unset or points to api.anthropic.com.

    Mirrors isFirstPartyAnthropicBaseUrl in providers.ts.
    """
    base_url = os.environ.get("ANTHROPIC_BASE_URL")
    if not base_url:
        return True
    try:
        from urllib.parse import urlparse
        host = urlparse(base_url).hostname or ""
        allowed = {"api.anthropic.com"}
        # Staging is allowed for internal (ant) users
        if os.environ.get("USER_TYPE") == "ant":
            allowed.add("api-staging.anthropic.com")
        return host in allowed
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Client factory
# ---------------------------------------------------------------------------

def get_client_for_provider(provider: Provider, **kwargs: Any) -> Any:
    """
    Return an Anthropic SDK client instance for *provider*.

    Extra *kwargs* are forwarded to the client constructor (e.g. api_key,
    aws_region, project_id).

    Raises ImportError when the required provider dependency is missing.
    """
    import anthropic  # type: ignore[import]

    if provider == Provider.ANTHROPIC:
        return anthropic.Anthropic(**kwargs)

    if provider == Provider.BEDROCK:
        return anthropic.AnthropicBedrock(**kwargs)

    if provider == Provider.VERTEX:
        return anthropic.AnthropicVertex(**kwargs)

    if provider in (Provider.FOUNDRY, Provider.AZURE):
        base_url = kwargs.pop(
            "base_url",
            os.environ.get("ANTHROPIC_BASE_URL")
            or os.environ.get("CLAUDE_CODE_FOUNDRY_BASE_URL", ""),
        )
        return anthropic.Anthropic(base_url=base_url, **kwargs)

    raise ValueError(f"Unsupported provider: {provider!r}")


def get_client_from_env(**kwargs: Any) -> Any:
    """
    Convenience wrapper: detect the active provider from env vars and return
    a pre-configured SDK client.

    Extra *kwargs* are forwarded to the underlying client constructor.
    """
    from claude_code.auth import (
        get_api_key,
        get_bedrock_client_kwargs,
        get_vertex_client_kwargs,
        get_auth_type,
        AUTH_TYPE_CLAUDE_AI,
    )

    provider = get_provider_from_env()

    if provider == Provider.BEDROCK:
        merged = {**get_bedrock_client_kwargs(), **kwargs}
        return get_client_for_provider(Provider.BEDROCK, **merged)

    if provider == Provider.VERTEX:
        merged = {**get_vertex_client_kwargs(), **kwargs}
        return get_client_for_provider(Provider.VERTEX, **merged)

    if provider == Provider.FOUNDRY:
        return get_client_for_provider(Provider.FOUNDRY, **kwargs)

    # Anthropic (first-party)
    auth_type = get_auth_type()
    if auth_type == AUTH_TYPE_CLAUDE_AI:
        oauth_token = (
            os.environ.get("CLAUDE_CODE_OAUTH_TOKEN")
            or os.environ.get("ANTHROPIC_AUTH_TOKEN", "")
        )
        return get_client_for_provider(
            Provider.ANTHROPIC, auth_token=oauth_token, **kwargs
        )

    api_key = get_api_key()
    if api_key:
        return get_client_for_provider(Provider.ANTHROPIC, api_key=api_key, **kwargs)

    return get_client_for_provider(Provider.ANTHROPIC, **kwargs)

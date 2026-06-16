"""
services/api/client.py — Port of src/services/api/client.ts

Multi-provider Anthropic SDK client factory.  Reads environment variables to
determine the active provider (Anthropic / Bedrock / Vertex / Foundry) and
returns the appropriate async client instance.

Environment variables (mirrors the TypeScript comments in client.ts):
    Direct API:
        ANTHROPIC_API_KEY

    AWS Bedrock:
        CLAUDE_CODE_USE_BEDROCK=1
        AWS_REGION / AWS_DEFAULT_REGION
        AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, AWS_SESSION_TOKEN

    Google Vertex AI:
        CLAUDE_CODE_USE_VERTEX=1
        ANTHROPIC_VERTEX_PROJECT_ID
        CLOUD_ML_REGION / ANTHROPIC_VERTEX_REGION

    Azure Foundry:
        CLAUDE_CODE_USE_FOUNDRY=1
        ANTHROPIC_FOUNDRY_API_KEY  (or DefaultAzureCredential)

    Common overrides:
        ANTHROPIC_BASE_URL         — override API base URL
        API_TIMEOUT_MS             — request timeout (default 600 000 ms)
"""

from __future__ import annotations

import os
from typing import Union

import anthropic

from claude_code.auth import (
    AuthError,
    get_api_key,
    get_bedrock_client_kwargs,
    get_vertex_client_kwargs,
)
from claude_code.model.providers import Provider, get_provider_from_env


# ---------------------------------------------------------------------------
# Type alias
# ---------------------------------------------------------------------------

AnyClient = Union[
    anthropic.AsyncAnthropic,
    "anthropic.AsyncAnthropicBedrock",
    "anthropic.AsyncAnthropicVertex",
]


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

def create_client(
    api_key: str | None = None,
    provider: Provider | None = None,
    base_url: str | None = None,
    timeout: float | None = None,
) -> AnyClient:
    """
    Create and return the appropriate async Anthropic client for *provider*.

    If *provider* is None, the active provider is read from environment
    variables via :func:`get_provider_from_env`.

    *timeout* defaults to ``API_TIMEOUT_MS`` env var / 600 s.
    """
    if provider is None:
        provider = get_provider_from_env()

    if timeout is None:
        timeout_env = os.environ.get("API_TIMEOUT_MS")
        timeout = float(timeout_env) / 1000.0 if timeout_env else 600.0

    # -----------------------------------------------------------------
    # AWS Bedrock
    # -----------------------------------------------------------------
    if provider == Provider.BEDROCK:
        try:
            from anthropic import AsyncAnthropicBedrock  # type: ignore[attr-defined]
        except ImportError as exc:
            raise ImportError(
                "anthropic[bedrock] extra is required for Bedrock provider. "
                "Install it with: pip install 'anthropic[bedrock]'"
            ) from exc

        bedrock_kwargs = get_bedrock_client_kwargs()
        return AsyncAnthropicBedrock(
            **bedrock_kwargs,
            timeout=timeout,
        )

    # -----------------------------------------------------------------
    # Google Vertex AI
    # -----------------------------------------------------------------
    if provider == Provider.VERTEX:
        try:
            from anthropic import AsyncAnthropicVertex  # type: ignore[attr-defined]
        except ImportError as exc:
            raise ImportError(
                "anthropic[vertex] extra is required for Vertex provider. "
                "Install it with: pip install 'anthropic[vertex]'"
            ) from exc

        vertex_kwargs = get_vertex_client_kwargs()
        return AsyncAnthropicVertex(
            **vertex_kwargs,
            timeout=timeout,
        )

    # -----------------------------------------------------------------
    # Azure / Anthropic Foundry
    # -----------------------------------------------------------------
    if provider == Provider.FOUNDRY:
        foundry_base_url = (
            base_url
            or _build_foundry_base_url()
        )
        resolved_key = api_key or os.environ.get("ANTHROPIC_FOUNDRY_API_KEY")
        if not resolved_key:
            raise AuthError(
                "ANTHROPIC_FOUNDRY_API_KEY is required for Foundry provider "
                "(Azure DefaultAzureCredential flow is not yet supported in "
                "the Python port)."
            )
        return anthropic.AsyncAnthropic(
            api_key=resolved_key,
            base_url=foundry_base_url,
            timeout=timeout,
        )

    # -----------------------------------------------------------------
    # Default: first-party Anthropic API
    # -----------------------------------------------------------------
    resolved_key = api_key or get_api_key()
    if not resolved_key:
        raise AuthError(
            "No Anthropic API key found. Set ANTHROPIC_API_KEY or run "
            "'claude' to authenticate via OAuth."
        )

    oauth_token = os.environ.get("CLAUDE_CODE_OAUTH_TOKEN")
    resolved_base_url = (
        base_url
        or os.environ.get("ANTHROPIC_BASE_URL")
    )

    if oauth_token:
        # Claude.ai OAuth path: pass auth_token instead of api_key.
        return anthropic.AsyncAnthropic(
            api_key=None,              # suppress key-required check
            auth_token=oauth_token,
            base_url=resolved_base_url,
            timeout=timeout,
        )

    return anthropic.AsyncAnthropic(
        api_key=resolved_key,
        base_url=resolved_base_url,
        timeout=timeout,
    )


# ---------------------------------------------------------------------------
# Singleton helpers
# ---------------------------------------------------------------------------

_client: AnyClient | None = None


def get_client(
    api_key: str | None = None,
    provider: Provider | None = None,
    base_url: str | None = None,
    timeout: float | None = None,
    *,
    force_new: bool = False,
) -> AnyClient:
    """
    Return the module-level singleton client, creating it on first call.

    Pass *force_new=True* to discard the cached instance (e.g. after an
    auth-error retry that requires a fresh token).
    """
    global _client
    if _client is None or force_new:
        _client = create_client(
            api_key=api_key,
            provider=provider,
            base_url=base_url,
            timeout=timeout,
        )
    return _client


def reset_client() -> None:
    """Discard the cached singleton (used in tests and after auth changes)."""
    global _client
    _client = None


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _build_foundry_base_url() -> str | None:
    """
    Construct the Foundry base URL from env vars, mirroring the TypeScript
    ANTHROPIC_FOUNDRY_RESOURCE / ANTHROPIC_FOUNDRY_BASE_URL logic.
    """
    explicit = os.environ.get("ANTHROPIC_FOUNDRY_BASE_URL")
    if explicit:
        return explicit
    resource = os.environ.get("ANTHROPIC_FOUNDRY_RESOURCE")
    if resource:
        return f"https://{resource}.services.ai.azure.com/anthropic/v1"
    return None

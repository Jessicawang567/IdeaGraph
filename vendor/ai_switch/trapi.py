"""TRAPI mode — route base_claude through Microsoft TRAPI with AAD bearer auth.

Wire shape
----------
TRAPI hosts Anthropic models under an Anthropic-Messages-compatible endpoint
that:

  * Authenticates with an Azure AD bearer token (``Authorization: Bearer ...``)
    rather than an Anthropic ``x-api-key`` header.
  * Requires the ``api-version`` query parameter on every request.

The Anthropic Python SDK supports both — its ``auth_token=`` kwarg produces a
Bearer header, and ``default_query=`` adds query params to every call. The
trick is getting base_claude to *use* such a custom client. base_claude's
``services.api.client.get_client(force_new=True)`` rebuilds the singleton on
every ``ClaudeCodeClient.query`` call when ``config.api_key`` is set, so
naive installation gets clobbered after the first turn.

The factory below dodges that by:

  1. Building a TRAPI-aware ``anthropic.AsyncAnthropic`` factory keyed on the
     current AAD token (the SDK caches connections per instance, so we hold
     onto one instance per token).
  2. Replacing ``claude_code.services.api.client.get_client`` with a closure
     that always returns the cached TRAPI client (and refreshes when the
     bearer token rotates).
  3. Setting ``config.api_key = None`` and clearing ``ANTHROPIC_API_KEY`` /
     ``CLAUDE_CODE_OAUTH_TOKEN`` for the client so the original ``get_client``
     code path is never reached.

Prereq:

    az login
    # TRAPI deployment URL is site-specific — set TRAPI_BASE_URL.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Callable, Optional

import anthropic

from claude_code import ClaudeCodeClient
from claude_code.services.api import client as _bc_client_module
from claude_code.types import ClientConfig

from .sandbox import apply_sandbox_defaults


# ---------------------------------------------------------------------------
# Defaults & env vars
# ---------------------------------------------------------------------------

# AAD scope used by Microsoft TRAPI (matches prototype/research/config.py).
DEFAULT_TRAPI_SCOPE = "api://trapi/.default"

# TRAPI requires an ``api-version`` query parameter on every request.
DEFAULT_TRAPI_API_VERSION = "v1"

# The Anthropic SDK appends ``/v1/messages`` to base_url internally, so
# the base_url should NOT include ``/v1`` already. Set this to your TRAPI
# deployment's Anthropic-Messages root (deployment-specific).
ENV_TRAPI_BASE_URL = "TRAPI_BASE_URL"
ENV_TRAPI_API_VERSION = "TRAPI_API_VERSION"
ENV_TRAPI_SCOPE = "TRAPI_SCOPE"
ENV_TRAPI_MODEL = "TRAPI_MODEL"

# Optional companion endpoint: TRAPI's Azure-OpenAI Responses deployment,
# used by ``claude_code.tools.web_search`` to enable the built-in
# ``web_search_preview`` tool. Shares ``TRAPI_SCOPE`` for AAD. When unset,
# WebSearch falls back to its other strategies (Anthropic beta / SerpAPI).
ENV_TRAPI_OAI_BASE_URL = "TRAPI_OAI_BASE_URL"
ENV_TRAPI_OAI_MODEL = "TRAPI_OAI_MODEL"


# Default model. Override via TRAPI_MODEL or the ``model=`` kwarg. TRAPI
# names tend to be canonical first-party Anthropic IDs.
DEFAULT_TRAPI_MODEL = "claude-opus-4.7-1m-internal"


# ---------------------------------------------------------------------------
# AAD token provider
# ---------------------------------------------------------------------------

def _default_token_provider(scope: str) -> Callable[[], str]:
    """Build a cached AAD bearer-token callable using ``azure-identity``."""
    try:
        from azure.identity import (
            AzureCliCredential,
            ChainedTokenCredential,
            ManagedIdentityCredential,
            get_bearer_token_provider,
        )
    except ImportError as exc:  # pragma: no cover - environment-specific
        raise ImportError(
            "TRAPI mode requires the 'azure-identity' package. Install with: "
            "pip install azure-identity"
        ) from exc

    credential = ChainedTokenCredential(
        AzureCliCredential(),
        ManagedIdentityCredential(),
    )
    return get_bearer_token_provider(credential, scope)


# ---------------------------------------------------------------------------
# Installer — patches base_claude's get_client to always return our TRAPI shim
# ---------------------------------------------------------------------------

def _install_trapi_get_client(
    *,
    base_url: str,
    api_version: str,
    token_provider: Callable[[], str],
    timeout: float = 600.0,
) -> None:
    """Monkey-patch ``claude_code.services.api.client.get_client`` so that
    every call inside base_claude returns an AAD-authenticated Anthropic
    client pointed at *base_url* with the right ``api-version`` query param.
    """
    cached: dict[str, Any] = {"token": None, "client": None}

    def _trapi_get_client(*args: Any, **kwargs: Any):
        # ``azure-identity``'s provider caches tokens internally; this call
        # is cheap when the cached token is still valid.
        token = token_provider()
        force_new = bool(kwargs.get("force_new"))
        if (
            cached["client"] is None
            or cached["token"] != token
            or force_new
        ):
            cached["client"] = anthropic.AsyncAnthropic(
                api_key=None,
                auth_token=token,
                base_url=base_url,
                default_query={"api-version": api_version},
                timeout=timeout,
            )
            cached["token"] = token
        return cached["client"]

    _bc_client_module.get_client = _trapi_get_client
    # Clear any stale singleton so the patched fn is the sole source of truth.
    _bc_client_module._client = None


# ---------------------------------------------------------------------------
# ClientConfig helpers
# ---------------------------------------------------------------------------

def _filter_client_kwargs(kwargs: dict[str, Any]) -> dict[str, Any]:
    allowed = {
        "permission_mode",
        "allowed_tools",
        "denied_tools",
        "max_tokens_per_turn",
        "max_cost_usd",
        "cwd",
        "system_prompt",
    }
    return {k: v for k, v in kwargs.items() if k in allowed}


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

def build_trapi_client(
    *,
    model: Optional[str] = None,
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
    scope: Optional[str] = None,
    api_version: Optional[str] = None,
    token_provider: Optional[Callable[[], str]] = None,
    timeout: float = 600.0,
    sandbox: bool = True,
    sandbox_dir: Optional[Path] = None,
    **kwargs: Any,
) -> ClaudeCodeClient:
    """Return a ``ClaudeCodeClient`` configured for Microsoft TRAPI.

    Parameters
    ----------
    base_url:
        TRAPI deployment URL that speaks the Anthropic Messages API.
        The Anthropic SDK appends ``/v1/messages`` automatically, so do NOT
        include that suffix. Falls back to the ``TRAPI_BASE_URL`` env var.
    model:
        Anthropic model ID hosted on your TRAPI deployment. Falls back to
        ``TRAPI_MODEL`` env var, then :data:`DEFAULT_TRAPI_MODEL`.
    api_key:
        Ignored when *token_provider* is None — AAD bearer auth is used
        instead. Accepted for signature parity with other modes.
    scope:
        AAD scope for token acquisition. Defaults to ``TRAPI_SCOPE`` env var
        then :data:`DEFAULT_TRAPI_SCOPE`.
    api_version:
        Value of the required ``api-version`` query param. Defaults to
        ``TRAPI_API_VERSION`` env var then :data:`DEFAULT_TRAPI_API_VERSION`.
    token_provider:
        Optional callable returning a fresh bearer token. When ``None`` a
        default AzureCliCredential / ManagedIdentityCredential chain is built
        (matches ``prototype/research/llm/trapi.py``).
    timeout:
        Per-request timeout in seconds. Defaults to ``600.0``.
    """
    # ----- Resolve required base URL --------------------------------------
    resolved_base_url = base_url or os.environ.get(ENV_TRAPI_BASE_URL)
    if not resolved_base_url:
        raise ValueError(
            "TRAPI mode requires a base URL. Pass base_url=... or set the "
            f"{ENV_TRAPI_BASE_URL} environment variable. The URL must point at "
            "an Anthropic-Messages-compatible endpoint (the SDK appends "
            "/v1/messages automatically)."
        )

    # ----- Resolve other params -------------------------------------------
    resolved_api_version = (
        api_version
        or os.environ.get(ENV_TRAPI_API_VERSION)
        or DEFAULT_TRAPI_API_VERSION
    )
    resolved_scope = (
        scope
        or os.environ.get(ENV_TRAPI_SCOPE)
        or DEFAULT_TRAPI_SCOPE
    )
    resolved_model = (
        model
        or os.environ.get(ENV_TRAPI_MODEL)
        or DEFAULT_TRAPI_MODEL
    )

    # Discard the irrelevant ``api_key`` arg with a friendly note. Caller
    # may have passed it for signature parity.
    _ = api_key  # noqa: F841 — intentionally unused; AAD supersedes.

    # ----- Build token provider & install shim ----------------------------
    if token_provider is None:
        token_provider = _default_token_provider(resolved_scope)

    _install_trapi_get_client(
        base_url=resolved_base_url,
        api_version=resolved_api_version,
        token_provider=token_provider,
        timeout=timeout,
    )

    # Hint when the OpenAI-Responses companion endpoint isn't wired —
    # WebSearch will silently fall through to its other strategies.
    if not os.environ.get(ENV_TRAPI_OAI_BASE_URL):
        import warnings
        warnings.warn(
            "trapi mode: TRAPI_OAI_BASE_URL is unset, so the WebSearch tool "
            "cannot use TRAPI's Azure-OpenAI web_search_preview backend. "
            "Set TRAPI_OAI_BASE_URL (e.g. "
            "https://trapi.research.microsoft.com/<host>/gcr/shared/openai/v1) "
            "and optionally TRAPI_OAI_MODEL to enable it.",
            stacklevel=2,
        )

    # ----- Ensure ClaudeCodeClient.query doesn't fight us -----------------
    # ``ClaudeCodeClient.query`` only calls ``get_client(force_new=True)``
    # when ``config.api_key or get_api_key()`` is truthy. We *want* it to
    # call our patched get_client (so the cache key check refreshes the
    # token), so we expose a sentinel that goes through but is ignored by
    # the patched function.
    cfg_kwargs = _filter_client_kwargs(kwargs)
    cfg_kwargs = apply_sandbox_defaults(
        cfg_kwargs,
        sandbox=sandbox,
        sandbox_dir=sandbox_dir,
    )
    config = ClientConfig(
        api_key="trapi-aad",  # sentinel; consumed by the patched get_client
        model=resolved_model,
        **cfg_kwargs,
    )
    return ClaudeCodeClient(config)

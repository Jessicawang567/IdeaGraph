"""API-key mode — talk directly to the first-party Anthropic API.

This is the simplest, most portable backend and the recommended one for
anyone running the app from a fresh clone: grab an API key from
https://console.anthropic.com/, set ``ANTHROPIC_API_KEY``, and the app calls
``api.anthropic.com`` directly. No local proxy, no Azure login.

base_claude's ``services.api.client.create_client`` already implements the
first-party Anthropic path — it reads ``ANTHROPIC_API_KEY`` and (optionally)
``ANTHROPIC_BASE_URL``. All this factory does is supply the key + a real model
name through ``ClientConfig`` and make sure no stale proxy ``base_url`` (e.g.
left over from copilot mode) leaks in.

Advanced: to route through an Anthropic-*compatible* gateway instead of
api.anthropic.com, set ``ANTHROPIC_BASE_URL`` (or pass ``base_url=``).
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional

from claude_code import ClaudeCodeClient
from claude_code.types import ClientConfig

from .sandbox import apply_sandbox_defaults


# Sensible default model. Anthropic's ``-latest`` alias keeps this working as
# new snapshots ship; override with ANTHROPIC_MODEL or the ``model=`` kwarg to
# pin a specific version or pick whatever your account has access to.
DEFAULT_ANTHROPIC_MODEL = "claude-3-5-sonnet-latest"


# Env-var names honored at build time.
ENV_ANTHROPIC_API_KEY = "ANTHROPIC_API_KEY"
ENV_ANTHROPIC_BASE_URL = "ANTHROPIC_BASE_URL"
ENV_ANTHROPIC_MODEL = "ANTHROPIC_MODEL"


def _filter_client_kwargs(kwargs: dict[str, Any]) -> dict[str, Any]:
    """Keep only kwargs that ``ClientConfig`` actually accepts."""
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


def build_apikey_client(
    *,
    model: Optional[str] = None,
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
    sandbox: bool = True,
    sandbox_dir: Optional[Path] = None,
    **kwargs: Any,
) -> ClaudeCodeClient:
    """Return a ``ClaudeCodeClient`` that calls the Anthropic API directly.

    Requires an Anthropic API key, resolved from (in order): the ``api_key``
    argument, then the ``ANTHROPIC_API_KEY`` environment variable. Raises
    ``RuntimeError`` with actionable guidance if none is found.
    """
    resolved_api_key = api_key or os.environ.get(ENV_ANTHROPIC_API_KEY)
    if not resolved_api_key:
        raise RuntimeError(
            "API-key mode requires an Anthropic API key. Set ANTHROPIC_API_KEY "
            "(get one at https://console.anthropic.com/) — for example in a "
            ".env file at the project root — then restart the backend."
        )

    resolved_model = (
        model
        or os.environ.get(ENV_ANTHROPIC_MODEL)
        or DEFAULT_ANTHROPIC_MODEL
    )

    # Default to the first-party Anthropic endpoint. Honor an explicit
    # Anthropic-compatible gateway via base_url / ANTHROPIC_BASE_URL, but
    # otherwise clear any stale value so we never accidentally inherit a
    # proxy URL set by a different mode in the same process.
    resolved_base_url = base_url or os.environ.get(ENV_ANTHROPIC_BASE_URL)
    if resolved_base_url:
        os.environ[ENV_ANTHROPIC_BASE_URL] = resolved_base_url
    else:
        os.environ.pop(ENV_ANTHROPIC_BASE_URL, None)

    cfg_kwargs = _filter_client_kwargs(kwargs)
    cfg_kwargs = apply_sandbox_defaults(
        cfg_kwargs,
        sandbox=sandbox,
        sandbox_dir=sandbox_dir,
    )
    config = ClientConfig(
        api_key=resolved_api_key,
        model=resolved_model,
        **cfg_kwargs,
    )
    return ClaudeCodeClient(config)

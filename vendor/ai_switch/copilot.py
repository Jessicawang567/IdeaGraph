"""Copilot mode — route base_claude through the local copilot-api proxy.

The proxy (https://github.com/ericc-ch/copilot-api) exposes an
Anthropic-Messages-compatible endpoint at ``/v1/messages``. base_claude's
``anthropic.AsyncAnthropic`` client speaks that protocol natively, so all we
have to do is point its ``base_url`` at the proxy and supply a placeholder
api_key (the proxy ignores the bearer but the SDK requires a non-empty one).

Prereq:

    npx copilot-api@latest start --account-type enterprise \\
        --port 4141 --rate-limit 2 --wait --verbose
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional

from claude_code import ClaudeCodeClient
from claude_code.types import ClientConfig, PermissionMode

from .sandbox import apply_sandbox_defaults


# Defaults — override via kwargs to :func:`build_copilot_client` or by setting
# the corresponding env vars before the function runs.
DEFAULT_COPILOT_BASE_URL = "http://localhost:4141"
DEFAULT_COPILOT_MODEL = "claude-opus-4.7-1m-internal"
DEFAULT_COPILOT_API_KEY = "copilot-proxy"


# Env-var names honored at build time (CLI / shell-driven overrides).
ENV_COPILOT_BASE_URL = "COPILOT_PROXY_BASE_URL"
ENV_COPILOT_MODEL = "COPILOT_PROXY_MODEL"
ENV_COPILOT_API_KEY = "COPILOT_PROXY_API_KEY"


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


def build_copilot_client(
    *,
    model: Optional[str] = None,
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
    sandbox: bool = True,
    sandbox_dir: Optional[Path] = None,
    **kwargs: Any,
) -> ClaudeCodeClient:
    """Return a ``ClaudeCodeClient`` configured for the local copilot-api proxy.

    Sandbox defaults
    ----------------
    When ``sandbox`` is true (the default), the client is configured with
    :data:`PermissionMode.AUTO` and an allow-rule that bypass-approves
    writes/edits under the sandbox directory (default:
    ``<workspace>/playground``).  Pass ``sandbox=False`` to skip this and
    rely entirely on caller-supplied permission settings.  See
    :mod:`ai_switch.sandbox` for details.
    """
    resolved_base_url = (
        base_url
        or os.environ.get(ENV_COPILOT_BASE_URL)
        or DEFAULT_COPILOT_BASE_URL
    )
    resolved_model = (
        model
        or os.environ.get(ENV_COPILOT_MODEL)
        or DEFAULT_COPILOT_MODEL
    )
    resolved_api_key = (
        api_key
        or os.environ.get(ENV_COPILOT_API_KEY)
        or DEFAULT_COPILOT_API_KEY
    )

    # base_claude reads ANTHROPIC_BASE_URL inside ``create_client`` every
    # time the singleton is rebuilt (which ``ClaudeCodeClient.query`` does
    # on each call when ``config.api_key`` is set). Setting the env var is
    # the cleanest way to redirect traffic without forking client.py.
    os.environ["ANTHROPIC_BASE_URL"] = resolved_base_url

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

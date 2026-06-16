"""ai_switch — pluggable AI-backend switch for base_claude (and future agents).

Public API:

    from ai_switch import get_base_claude_client, available_modes, register_mode

    client = get_base_claude_client("copilot")          # GitHub Copilot proxy
    client = get_base_claude_client("trapi")            # Microsoft TRAPI
    async for ev in client.query("Hello!"):
        ...

See ``prototype-v2/AI_SWITCH.md`` for full usage including the prereqs for
each mode and how testers can exercise the switch end-to-end.
"""
from __future__ import annotations

# Side-effect import: extends sys.path so callers don't have to think about
# where base_claude/ lives on disk.
from . import _paths  # noqa: F401

# Load prototype-v2/.env so TRAPI_*, ANTHROPIC_API_KEY, etc. are available to
# every consumer of ai_switch without each entry point repeating the dance.
# Located at prototype-v2/.env (two dirs up from this ai_switch/ copy).
try:
    from pathlib import Path as _Path
    from dotenv import load_dotenv as _load_dotenv
    _load_dotenv(_Path(__file__).resolve().parents[2] / ".env")
except ImportError:
    pass  # python-dotenv not installed; rely on real-env vars only.

from .sandbox import (
    DEFAULT_SANDBOX_DIR,
    ENV_SANDBOX_DIR,
    WORKSPACE_ROOT,
    apply_sandbox_defaults,
    make_sandbox_allow_rules,
    resolve_sandbox_dir,
)
from .switch import (
    DEFAULT_MODE,
    available_modes,
    get_base_claude_client,
    register_mode,
)

__all__ = [
    "DEFAULT_MODE",
    "DEFAULT_SANDBOX_DIR",
    "ENV_SANDBOX_DIR",
    "WORKSPACE_ROOT",
    "apply_sandbox_defaults",
    "available_modes",
    "get_base_claude_client",
    "make_sandbox_allow_rules",
    "register_mode",
    "resolve_sandbox_dir",
]

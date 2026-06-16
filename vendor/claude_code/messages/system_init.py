"""
messages/system_init.py — port of src/utils/messages/systemInit.ts

Builds the ``system/init`` metadata message that is injected at the start of
each session.  Remote clients (web, mobile, SDK consumers) read this message
to discover the active tools, model, cwd, and other session parameters before
the first conversation turn arrives.
"""

from __future__ import annotations

import uuid as _uuid_mod
from datetime import datetime, timezone
from typing import Any


# ---------------------------------------------------------------------------
# Tool-name compatibility shim
# ---------------------------------------------------------------------------

# In the TypeScript source the "Agent" tool was briefly renamed from "Task".
# To avoid breaking SDK consumers on patch releases, old consumers still
# receive the legacy name.  We replicate the same guard here so any Python
# consumer that registers tools under the old name still interoperates.
_AGENT_TOOL_NAME = "Agent"
_LEGACY_AGENT_TOOL_NAME = "Task"


def sdk_compat_tool_name(name: str) -> str:
    """Map ``"Agent"`` → ``"Task"`` for backward-compatible SDK consumers.

    All other tool names are returned unchanged.
    """
    return _LEGACY_AGENT_TOOL_NAME if name == _AGENT_TOOL_NAME else name


# ---------------------------------------------------------------------------
# System init message builder
# ---------------------------------------------------------------------------


def build_system_init_message(
    session_id: str,
    cwd: str,
    tools: list[dict[str, Any]],
    model: str,
    api_key_source: str | None = None,
    *,
    permission_mode: str = "default",
    mcp_servers: list[dict[str, str]] | None = None,
    slash_commands: list[str] | None = None,
    agents: list[str] | None = None,
    skills: list[str] | None = None,
    plugins: list[dict[str, str]] | None = None,
    version: str = "0.1.0",
) -> dict[str, Any]:
    """Build the initial metadata message injected at the start of each session.

    This mirrors the ``buildSystemInitMessage`` function in the TypeScript
    source (``src/utils/messages/systemInit.ts``).  The returned dict is
    **not** an Anthropic API message — it is a session-level envelope read
    by remote clients (web, mobile, SDK) to render tool pickers, gate UI
    features, and track session lineage.

    Args:
        session_id:      Unique identifier for the current session.
        cwd:             Absolute path of the working directory.
        tools:           List of tool dicts; each must have a ``"name"`` key.
        model:           Anthropic model string, e.g. ``"claude-opus-4-5"``.
        api_key_source:  Where the API key came from (``"environmentVariable"``,
                         ``"keychain"``, ``"config"``, …).  ``None`` if unknown.
        permission_mode: Active permission mode (``"default"``, ``"auto"``,
                         ``"plan"``, ``"bypass"``).
        mcp_servers:     Connected MCP server descriptors.
        slash_commands:  User-invocable slash-command names.
        agents:          Registered agent-type strings.
        skills:          User-invocable skill names.
        plugins:         Plugin descriptors (``name``, ``path``, ``source``).
        version:         Package version string for telemetry.

    Returns:
        A dict with ``type="system"`` and ``subtype="init"`` plus all the
        fields listed above.
    """
    return {
        "type": "system",
        "subtype": "init",
        "uuid": str(_uuid_mod.uuid4()),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "session_id": session_id,
        "cwd": cwd,
        "model": model,
        "claude_code_version": version,
        "api_key_source": api_key_source,
        "permission_mode": permission_mode,
        # Tool names are emitted through the compat shim to keep the wire
        # format stable for older SDK consumers.
        "tools": [
            sdk_compat_tool_name(t["name"])
            for t in tools
            if isinstance(t, dict) and t.get("name")
        ],
        "mcp_servers": mcp_servers or [],
        "slash_commands": slash_commands or [],
        "agents": agents or [],
        "skills": skills or [],
        "plugins": plugins or [],
    }


__all__ = [
    "build_system_init_message",
    "sdk_compat_tool_name",
]

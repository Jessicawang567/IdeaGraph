"""
constants/system.py — port of src/constants/system.ts

Defines the system-prompt prefix strings and helpers for building the
``x-anthropic-billing-header`` attribution header.
"""

from __future__ import annotations

import os

# ---------------------------------------------------------------------------
# System-prompt prefix constants
# ---------------------------------------------------------------------------

DEFAULT_PREFIX: str = (
    "You are Claude Code, Anthropic's official CLI for Claude."
)

AGENT_SDK_CLAUDE_CODE_PRESET_PREFIX: str = (
    "You are Claude Code, Anthropic's official CLI for Claude,"
    " running within the Claude Agent SDK."
)

AGENT_SDK_PREFIX: str = (
    "You are a Claude agent, built on Anthropic's Claude Agent SDK."
)

# Frozen set of all valid prefix values — mirrors CLI_SYSPROMPT_PREFIXES in TS.
CLI_SYSPROMPT_PREFIXES: frozenset[str] = frozenset(
    {
        DEFAULT_PREFIX,
        AGENT_SDK_CLAUDE_CODE_PRESET_PREFIX,
        AGENT_SDK_PREFIX,
    }
)


# ---------------------------------------------------------------------------
# Prefix selection helper
# ---------------------------------------------------------------------------

def get_cli_sysprompt_prefix(
    api_key_source: str | None,
    is_agent_sdk: bool = False,
) -> str:
    """Return the appropriate system-prompt prefix.

    Args:
        api_key_source: Where the API key originated (``"ANTHROPIC_API_KEY"``,
            ``"CLAUDE_CODE_API_KEY_HELPER"``, ``"vertex"``, etc.).
            Pass ``None`` if unknown.
        is_agent_sdk: ``True`` when the caller is a non-interactive agent-SDK
            session that supplies its own ``system`` prompt (i.e. the TS-side
            ``hasAppendSystemPrompt`` flag).

    Returns:
        One of the three prefix constants.
    """
    # Vertex AI — always use the plain default prefix.
    if api_key_source == "vertex":
        return DEFAULT_PREFIX

    # Non-interactive SDK usage.
    if is_agent_sdk:
        # The TS logic: if hasAppendSystemPrompt → PRESET, else plain SDK prefix.
        # We repurpose `is_agent_sdk` as the "has custom system prompt" flag here;
        # callers that want the bare AGENT_SDK_PREFIX should pass is_agent_sdk=False
        # and api_key_source="non_interactive".
        return AGENT_SDK_CLAUDE_CODE_PRESET_PREFIX

    # Non-interactive without a custom system prompt.
    if api_key_source == "non_interactive":
        return AGENT_SDK_PREFIX

    return DEFAULT_PREFIX


# ---------------------------------------------------------------------------
# Attribution header helper
# ---------------------------------------------------------------------------

def get_attribution_header(version: str, entrypoint: str = "cli") -> str:
    """Build the ``x-anthropic-billing-header`` value.

    Args:
        version: The ``claude-code`` package version string (e.g. ``"0.1.0"``).
        entrypoint: How the client was invoked.  Defaults to ``"cli"``;
            downstream callers may pass ``"api"`` or ``"sdk"``.

    Returns:
        A fully-formed header string, or ``""`` if the
        ``CLAUDE_CODE_ATTRIBUTION_HEADER`` environment variable is set to a
        falsy value (``"0"``, ``"false"``, ``""``, ``"no"``, ``"off"``).
    """
    _FALSY = {"0", "false", "no", "off", ""}
    raw = os.environ.get("CLAUDE_CODE_ATTRIBUTION_HEADER", "").strip().lower()
    if raw in _FALSY and "CLAUDE_CODE_ATTRIBUTION_HEADER" in os.environ:
        return ""

    ep = os.environ.get("CLAUDE_CODE_ENTRYPOINT", entrypoint)
    return (
        f"x-anthropic-billing-header: cc_version={version};"
        f" cc_entrypoint={ep};"
    )

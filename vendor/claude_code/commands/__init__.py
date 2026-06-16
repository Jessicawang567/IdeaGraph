"""
commands/__init__.py — slash command registry stub.

Port of src/commands.ts.

In headless Python mode, commands are either:
  - Class A: Prompt templates — passed as text to query()
  - Class B: API config setters — methods on ClaudeCodeClient

This module provides the Class A prompt templates.  Class B commands (e.g. changing
the model or permission mode) are handled directly on :class:`ClaudeCodeClient`.
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# Prompt templates for known slash commands
# ---------------------------------------------------------------------------

COMMAND_PROMPTS: dict[str, str] = {
    "commit": (
        "Please create a git commit with an appropriate commit message for the"
        " current staged changes."
    ),
    "review": (
        "Please review the current code changes and provide detailed feedback on"
        " quality, bugs, and improvements."
    ),
    "init": (
        "Please create a CLAUDE.md file for this project that documents the key"
        " information, conventions, and workflows."
    ),
    "security-review": (
        "Please perform a security review of the current code changes and identify"
        " any vulnerabilities."
    ),
}


def get_command_prompt(command: str, args: str = "") -> str | None:
    """Return the prompt template for a slash command, or None if not found.

    Args:
        command: The command name without the leading slash, e.g. ``"commit"``.
        args:    Any arguments following the command name (currently unused by
                 the built-in templates but available for future expansion).
    """
    return COMMAND_PROMPTS.get(command)


def is_known_command(command: str) -> bool:
    """Return True if this command is handled by the built-in registry."""
    return command in COMMAND_PROMPTS


__all__ = [
    "COMMAND_PROMPTS",
    "get_command_prompt",
    "is_known_command",
]

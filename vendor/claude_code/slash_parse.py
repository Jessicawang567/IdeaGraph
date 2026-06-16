"""
Port of src/utils/slashCommandParsing.ts — slash command parsing utilities.

Provides lightweight helpers for recognising and decomposing slash commands
(e.g. ``/commit``, ``/mcp:tool (MCP) arg1``) and extracting ``@file``
references from user input.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


# ---------------------------------------------------------------------------
# Parsed result types
# ---------------------------------------------------------------------------


@dataclass
class ParsedSlashCommand:
    """Decomposed slash command.

    Attributes:
        command: The command name, e.g. ``"commit"`` or ``"mcp:tool (MCP)"``.
        args:    Everything after the command name, stripped of leading
                 whitespace.
        raw:     The original, unmodified input string.
        is_mcp:  True when the command is an MCP command (second word is
                 ``"(MCP)"``).
    """

    command: str
    args: str
    raw: str
    is_mcp: bool = False


# ---------------------------------------------------------------------------
# Core parsing functions
# ---------------------------------------------------------------------------


def is_slash_command(input_text: str) -> bool:
    """Return True if *input_text* starts with ``/`` (after stripping leading
    whitespace).

    Mirrors the implicit check in parseSlashCommand() from the TS source.
    """
    return input_text.lstrip().startswith("/")


def parse_slash_command(input_text: str) -> ParsedSlashCommand | None:
    """Parse a slash command into its component parts.

    Returns a ParsedSlashCommand on success, or None if *input_text* is not
    a slash command.

    Mirrors parseSlashCommand() in src/utils/slashCommandParsing.ts:

    Examples::

        >>> parse_slash_command('/search foo bar')
        ParsedSlashCommand(command='search', args='foo bar', raw='/search foo bar', is_mcp=False)

        >>> parse_slash_command('/mcp:tool (MCP) arg1 arg2')
        ParsedSlashCommand(command='mcp:tool (MCP)', args='arg1 arg2', raw=..., is_mcp=True)
    """
    trimmed = input_text.strip()

    if not trimmed.startswith("/"):
        return None

    without_slash = trimmed[1:]
    words = without_slash.split(" ")

    if not words or not words[0]:
        return None

    command_name = words[0]
    is_mcp = False
    args_start = 1

    # MCP commands have "(MCP)" as the second word
    if len(words) > 1 and words[1] == "(MCP)":
        command_name = command_name + " (MCP)"
        is_mcp = True
        args_start = 2

    args = " ".join(words[args_start:])

    return ParsedSlashCommand(
        command=command_name,
        args=args,
        raw=input_text,
        is_mcp=is_mcp,
    )


# ---------------------------------------------------------------------------
# @file reference extraction
# ---------------------------------------------------------------------------

# Matches @path references:
#   @/absolute/path, @relative/path, @filename.ext
# Does NOT match bare @ without a following non-whitespace character.
_AT_FILE_PATTERN = re.compile(r"@([^\s@,;:\"'`\[\](){}]+)")


def extract_at_file_refs(input_text: str) -> tuple[str, list[str]]:
    """Extract ``@file`` references from *input_text*.

    Returns a 2-tuple of:
    - The input with all ``@path`` tokens removed and excess whitespace
      collapsed.
    - A list of the extracted path strings (without the leading ``@``).

    Examples::

        >>> extract_at_file_refs("read @src/foo.py and @README.md please")
        ('read  and  please', ['src/foo.py', 'README.md'])

        >>> extract_at_file_refs("no references here")
        ('no references here', [])
    """
    paths: list[str] = []

    def _replace(match: re.Match) -> str:
        paths.append(match.group(1))
        return ""

    cleaned = _AT_FILE_PATTERN.sub(_replace, input_text)
    return cleaned, paths

"""
claudemd.py — port of src/utils/claudemd.ts (simplified subset)

Discovers and reads CLAUDE.md instruction files for the current project.

Load order (lowest → highest priority, so highest priority is read last):

  1. ``~/.claude/CLAUDE.md``                  — user global instructions
  2. ``<ancestor>/CLAUDE.md``                  — project instructions, from
     ``<ancestor>/.claude/CLAUDE.md``            repo root down to cwd
  3. ``<cwd>/CLAUDE.md``                       — current-directory instructions
     ``<cwd>/.claude/CLAUDE.md``

When :func:`get_combined_claude_md` combines multiple files it inserts a
human-readable header before each file's content so the model knows which
instructions came from where.

Limits (per file):
- Skip files larger than 500 KB.
- Truncate content to 200 lines.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Sequence

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_CLAUDE_MD_FILENAME = "CLAUDE.md"
_MAX_FILE_BYTES = 500 * 1024  # 500 KB
_MAX_LINES = 200


# ---------------------------------------------------------------------------
# Path discovery
# ---------------------------------------------------------------------------


def get_claude_md_paths(cwd: str) -> list[Path]:
    """Return all candidate CLAUDE.md paths that would be searched, in load order.

    The list includes paths that may not exist on disk.  Use
    :func:`find_claude_md_files` to get only the paths that actually exist.

    Search strategy (mirrors the TypeScript memory-file ordering):

    1. ``~/.claude/CLAUDE.md`` (user global, lowest priority)
    2. For each ancestor directory from the filesystem root down to *cwd*:
       - ``<dir>/CLAUDE.md``
       - ``<dir>/.claude/CLAUDE.md``
    (Directories above the user home directory are excluded.)
    """
    home = Path.home()
    cwd_path = Path(cwd).resolve()

    candidates: list[Path] = []

    # 1. User global instructions
    candidates.append(home / ".claude" / _CLAUDE_MD_FILENAME)

    # 2. Walk from home (exclusive) down to cwd (inclusive).
    # Build the list of ancestors between home and cwd.
    try:
        # This raises ValueError if cwd is not inside home; handle gracefully.
        rel = cwd_path.relative_to(home)
        parts = rel.parts
        # Build hierarchy: home/part0, home/part0/part1, …, cwd
        dirs: list[Path] = []
        current = home
        for part in parts:
            current = current / part
            dirs.append(current)
    except ValueError:
        # cwd is outside the home directory; just use cwd itself.
        dirs = [cwd_path]

    for d in dirs:
        candidates.append(d / _CLAUDE_MD_FILENAME)
        candidates.append(d / ".claude" / _CLAUDE_MD_FILENAME)

    # Deduplicate while preserving order (e.g. home/.claude/CLAUDE.md may
    # appear twice if cwd == home).
    seen: set[Path] = set()
    unique: list[Path] = []
    for p in candidates:
        if p not in seen:
            seen.add(p)
            unique.append(p)

    return unique


def find_claude_md_files(cwd: str) -> list[Path]:
    """Return the subset of :func:`get_claude_md_paths` that exist on disk.

    Files larger than 500 KB are excluded (they would be skipped by
    :func:`read_claude_md` anyway).
    """
    result: list[Path] = []
    for path in get_claude_md_paths(cwd):
        if not path.is_file():
            continue
        try:
            if path.stat().st_size > _MAX_FILE_BYTES:
                continue
        except OSError:
            continue
        result.append(path)
    return result


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


def read_claude_md(path: Path) -> str:
    """Read *path* and return its content, subject to size/line limits.

    Returns an empty string if the file does not exist, is unreadable, or
    exceeds the 500 KB size limit.  Content is truncated to :data:`_MAX_LINES`
    lines if necessary.
    """
    try:
        if path.stat().st_size > _MAX_FILE_BYTES:
            return ""
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""

    lines = raw.splitlines(keepends=True)
    if len(lines) > _MAX_LINES:
        truncated = "".join(lines[:_MAX_LINES])
        truncated += (
            f"\n[... truncated: file exceeds {_MAX_LINES}-line display limit. "
            f"Run `/memory` to view the full file.]\n"
        )
        return truncated
    return raw


# ---------------------------------------------------------------------------
# Combined content
# ---------------------------------------------------------------------------


def get_combined_claude_md(cwd: str) -> str:
    """Read all relevant CLAUDE.md files and return their combined content.

    Files are concatenated in load order (lowest-priority first).  Each
    file is preceded by a header line so the model knows its provenance.
    Returns an empty string when no CLAUDE.md files are found.
    """
    files = find_claude_md_files(cwd)
    if not files:
        return ""

    parts: list[str] = []
    for path in files:
        content = read_claude_md(path)
        if not content.strip():
            continue
        header = f"# Contents of {path}\n\n"
        parts.append(header + content)

    return "\n\n".join(parts)


# ---------------------------------------------------------------------------
# Async wrappers (for use inside async query/context pipelines)
# ---------------------------------------------------------------------------


async def async_get_combined_claude_md(cwd: str) -> str:
    """Async wrapper around :func:`get_combined_claude_md`."""
    return await asyncio.to_thread(get_combined_claude_md, cwd)


async def async_find_claude_md_files(cwd: str) -> list[Path]:
    """Async wrapper around :func:`find_claude_md_files`."""
    return await asyncio.to_thread(find_claude_md_files, cwd)


__all__ = [
    "get_claude_md_paths",
    "find_claude_md_files",
    "read_claude_md",
    "get_combined_claude_md",
    "async_get_combined_claude_md",
    "async_find_claude_md_files",
]

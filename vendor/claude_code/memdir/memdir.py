"""
Port of src/memdir/memdir.ts — MEMORY.md handling.

Manages the persistent, file-based memory system stored under
~/.claude/projects/<canonical-slug>/memory/.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants (mirror of the TypeScript source)
# ---------------------------------------------------------------------------

ENTRYPOINT_NAME = "MEMORY.md"
MAX_ENTRYPOINT_LINES = 200
# ~125 chars/line at 200 lines. Catches long-line indexes that slip past the
# line cap (p100 observed: 197 KB under 200 lines in the TS source).
MAX_ENTRYPOINT_BYTES = 25_000

DIR_EXISTS_GUIDANCE = (
    "This directory already exists — write to it directly with the Write tool "
    "(do not run mkdir or check for its existence)."
)

# ---------------------------------------------------------------------------
# Dataclass for truncation metadata (mirrors EntrypointTruncation in TS)
# ---------------------------------------------------------------------------

from dataclasses import dataclass


@dataclass
class EntrypointTruncation:
    content: str
    line_count: int
    byte_count: int
    was_line_truncated: bool
    was_byte_truncated: bool


# ---------------------------------------------------------------------------
# Path helpers
# ---------------------------------------------------------------------------


def _canonical_slug(project_root: str) -> str:
    """Derive a stable directory name for a project root path.

    Uses the same approach as the TS source: a hex digest of the normalised
    absolute path so every project gets its own isolated memory bucket.
    """
    normalized = str(Path(project_root).resolve())
    return hashlib.sha256(normalized.encode()).hexdigest()[:16]


def get_memory_dir_path(project_root: str) -> Path:
    """Return path to memory directory: ~/.claude/projects/<canonical>/memory/

    Mirrors the TypeScript getAutoMemPath() / getMemoryDirPath() logic.
    """
    slug = _canonical_slug(project_root)
    return Path.home() / ".claude" / "projects" / slug / "memory"


def get_entrypoint_path(project_root: str) -> Path:
    """Return path to MEMORY.md for the project."""
    return get_memory_dir_path(project_root) / ENTRYPOINT_NAME


# ---------------------------------------------------------------------------
# Directory creation
# ---------------------------------------------------------------------------


async def ensure_memory_dir_exists(project_root: str) -> Path:
    """Create the memory directory if it does not exist yet.

    Idempotent — mirrors ensureMemoryDirExists() in the TS source.
    Returns the memory directory Path.
    """
    mem_dir = get_memory_dir_path(project_root)
    try:
        await asyncio.to_thread(mem_dir.mkdir, parents=True, exist_ok=True)
    except OSError as exc:
        # Log real permission errors but don't crash — prompt building
        # continues and the first Write call will surface the real error.
        logger.debug("ensure_memory_dir_exists failed for %s: %s", mem_dir, exc)
    return mem_dir


# ---------------------------------------------------------------------------
# Content truncation
# ---------------------------------------------------------------------------


def _format_file_size(byte_count: int) -> str:
    """Human-readable file size string (KB / MB), mirrors formatFileSize()."""
    if byte_count < 1024:
        return f"{byte_count} B"
    if byte_count < 1024 * 1024:
        return f"{byte_count / 1024:.1f} KB"
    return f"{byte_count / (1024 * 1024):.1f} MB"


def truncate_entrypoint_content(content: str) -> EntrypointTruncation:
    """Truncate MEMORY.md to the line AND byte caps.

    Line-truncates first (natural boundary), then byte-truncates at the last
    newline before the cap so we never cut mid-line.  A warning is appended
    that names which cap fired.

    Mirrors truncateEntrypointContent() in the TypeScript source.
    """
    trimmed = content.strip()
    content_lines = trimmed.split("\n")
    line_count = len(content_lines)
    byte_count = len(trimmed.encode("utf-8"))

    was_line_truncated = line_count > MAX_ENTRYPOINT_LINES
    was_byte_truncated = byte_count > MAX_ENTRYPOINT_BYTES

    if not was_line_truncated and not was_byte_truncated:
        return EntrypointTruncation(
            content=trimmed,
            line_count=line_count,
            byte_count=byte_count,
            was_line_truncated=False,
            was_byte_truncated=False,
        )

    truncated = (
        "\n".join(content_lines[:MAX_ENTRYPOINT_LINES])
        if was_line_truncated
        else trimmed
    )

    # Apply byte cap after line-truncation
    if len(truncated.encode("utf-8")) > MAX_ENTRYPOINT_BYTES:
        # Find last newline within the byte budget
        encoded = truncated.encode("utf-8")[:MAX_ENTRYPOINT_BYTES]
        # Decode safely, ignoring the last (possibly partial) character
        safe = encoded.decode("utf-8", errors="ignore")
        cut_at = safe.rfind("\n")
        truncated = safe[:cut_at] if cut_at > 0 else safe

    # Build reason phrase
    if was_byte_truncated and not was_line_truncated:
        reason = (
            f"{_format_file_size(byte_count)} "
            f"(limit: {_format_file_size(MAX_ENTRYPOINT_BYTES)}) "
            f"— index entries are too long"
        )
    elif was_line_truncated and not was_byte_truncated:
        reason = f"{line_count} lines (limit: {MAX_ENTRYPOINT_LINES})"
    else:
        reason = f"{line_count} lines and {_format_file_size(byte_count)}"

    warning = (
        f"\n\n> WARNING: {ENTRYPOINT_NAME} is {reason}. "
        f"Only part of it was loaded. Keep index entries to one line under "
        f"~200 chars; move detail into topic files."
    )

    return EntrypointTruncation(
        content=truncated + warning,
        line_count=line_count,
        byte_count=byte_count,
        was_line_truncated=was_line_truncated,
        was_byte_truncated=was_byte_truncated,
    )


# ---------------------------------------------------------------------------
# Prompt building
# ---------------------------------------------------------------------------


async def build_memory_prompt(project_root: str, cwd: str) -> str:
    """Build a formatted memory prompt including MEMORY.md content.

    Reads the MEMORY.md entrypoint (if present) and wraps it in the
    standard memory instructions.  Used by agent memory which has no
    getClaudeMds() equivalent.

    Mirrors buildMemoryPrompt() in the TypeScript source.
    """
    mem_dir = get_memory_dir_path(project_root)
    entrypoint_path = mem_dir / ENTRYPOINT_NAME
    display_name = "memory"

    entrypoint_content = ""
    try:
        entrypoint_content = await asyncio.to_thread(
            entrypoint_path.read_text, encoding="utf-8"
        )
    except OSError:
        pass  # No memory file yet — that is fine

    lines: list[str] = [
        f"# {display_name}",
        "",
        (
            f"You have a persistent, file-based memory system at `{mem_dir}`. "
            f"{DIR_EXISTS_GUIDANCE}"
        ),
        "",
        (
            "You should build up this memory system over time so that future "
            "conversations can have a complete picture of who the user is, how "
            "they'd like to collaborate with you, what behaviors to avoid or "
            "repeat, and the context behind the work the user gives you."
        ),
        "",
        "## How to save memories",
        "",
        (
            "Write each memory to its own file using this format: "
            "`memory_topic.md`. Keep entries concise and well-organised."
        ),
        "",
        (
            f"Add a pointer to that file in `{ENTRYPOINT_NAME}`. "
            f"`{ENTRYPOINT_NAME}` is an index — each entry should be one line, "
            f"under ~150 characters: `- [Title](file.md) — one-line hook`. "
            f"Lines after {MAX_ENTRYPOINT_LINES} will be truncated."
        ),
        "",
    ]

    if entrypoint_content.strip():
        t = truncate_entrypoint_content(entrypoint_content)
        lines += [f"## {ENTRYPOINT_NAME}", "", t.content]
    else:
        lines += [
            f"## {ENTRYPOINT_NAME}",
            "",
            (
                f"Your {ENTRYPOINT_NAME} is currently empty. "
                "When you save new memories, they will appear here."
            ),
        ]

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------


async def load_memory_prompt(cwd: str) -> str | None:
    """Load MEMORY.md for the project and return a formatted prompt.

    Returns None if no memory file exists and no memory directory has been
    initialised.

    Mirrors loadMemoryPrompt() in the TypeScript source (simplified — no
    feature-gate branching or analytics calls).
    """
    project_root = await _find_project_root(cwd)
    if project_root is None:
        project_root = cwd

    entrypoint_path = get_entrypoint_path(project_root)

    # Ensure the directory exists so the model can write without checking
    await ensure_memory_dir_exists(project_root)

    # Return None if no memory file exists yet (first run)
    exists = await asyncio.to_thread(entrypoint_path.exists)
    if not exists:
        return None

    return await build_memory_prompt(project_root, cwd)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


async def _find_project_root(cwd: str) -> str | None:
    """Walk upward from cwd to find the nearest .git directory.

    Returns the directory containing .git, or None if cwd is not inside a
    git repository.
    """
    current = Path(cwd).resolve()
    while True:
        if (current / ".git").exists():
            return str(current)
        parent = current.parent
        if parent == current:
            break
        current = parent
    return None

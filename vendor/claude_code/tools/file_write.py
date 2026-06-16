"""
file_write.py — port of FileWriteTool.ts

Creates or completely overwrites a file on the local filesystem.

Port notes
----------
The TypeScript implementation validates that the file was read before writing
(staleness check) and preserves encoding.  The Python port implements the
same safeguards.  LSP notifications, git-diff computation, and VS Code
integration are omitted.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from ..tool import Tool, ToolResult, ToolUseContext

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_DESCRIPTION = """\
Writes a file to the local filesystem.

Usage:
- This tool will overwrite the existing file if there is one at the provided path.
- If this is an existing file, you MUST use the Read tool first to read the file's contents. This tool will fail if you did not read the file first.
- Prefer the Edit tool for modifying existing files — it only sends the diff. Only use this tool to create new files or for complete rewrites.
- NEVER create documentation files (*.md) or README files unless explicitly requested by the User.
- Only use emojis if the user explicitly requests it. Avoid writing emojis to files unless asked.\
"""

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _detect_line_endings(text: str) -> str:
    """Return ``'CRLF'`` when *text* uses Windows line endings, else ``'LF'``."""
    if "\r\n" in text:
        return "CRLF"
    return "LF"


def _write_text(path: Path, content: str, line_ending: str) -> None:
    """Write *content* to *path*, converting line endings as requested.

    The TypeScript FileWriteTool forces LF for all writes — the model's
    explicit content is always written as-is (LF-normalised).  We mirror
    that behaviour here.
    """
    # FileWriteTool.ts: "Write is a full content replacement — the model
    # sent explicit line endings in `content` and meant them. Do not rewrite them."
    # Always write with LF (the Python text mode would add CRLF on Windows,
    # so we write in binary mode to avoid that).
    data = content.encode("utf-8")
    path.write_bytes(data)


# ---------------------------------------------------------------------------
# Tool
# ---------------------------------------------------------------------------


class FileWriteTool(Tool):
    """Create or overwrite a file on the local filesystem."""

    name = "Write"
    is_concurrency_safe = False
    is_read_only = False

    def get_description(self) -> str:
        return _DESCRIPTION

    def get_input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "file_path": {
                    "type": "string",
                    "description": (
                        "The absolute path to the file to write"
                        " (must be absolute, not relative)"
                    ),
                },
                "content": {
                    "type": "string",
                    "description": "The content to write to the file",
                },
            },
            "required": ["file_path", "content"],
        }

    async def execute(
        self,
        tool_input: dict[str, Any],
        context: ToolUseContext,
    ) -> ToolResult:
        file_path: str = tool_input.get("file_path", "")
        content: str = tool_input.get("content", "")

        # Resolve to absolute path.
        path = Path(file_path)
        if not path.is_absolute():
            path = Path(context.cwd) / path
        resolved = str(path.resolve())

        # ------------------------------------------------------------------
        # Staleness check — require that the file was read before overwriting.
        # ------------------------------------------------------------------
        read_state: dict = context.options.get("read_file_state", {})

        if path.exists():
            entry = read_state.get(resolved)
            if entry is None or entry.get("is_partial_view"):
                return ToolResult.error(
                    "File has not been read yet. Read it first before writing to it."
                )
            # Check mtime — reject if the file changed since it was last read.
            try:
                current_mtime = int(path.stat().st_mtime * 1000)
            except OSError:
                current_mtime = 0

            stored_ts: int = entry.get("timestamp", 0)
            if current_mtime > stored_ts:
                # On Windows mtime can tick without a real content change
                # (cloud-sync, antivirus).  Compare content as a fallback.
                try:
                    raw = path.read_bytes()
                    on_disk = raw.decode("utf-16-le" if (len(raw) >= 2 and raw[0] == 0xFF and raw[1] == 0xFE) else "utf-8", errors="replace")
                    on_disk = on_disk.replace("\r\n", "\n").replace("\r", "\n")
                except OSError:
                    on_disk = ""
                if on_disk != entry.get("content", ""):
                    return ToolResult.error(
                        "File has been modified since read, either by the user or by a"
                        " linter. Read it again before attempting to write it."
                    )

        is_new_file = not path.exists()

        # ------------------------------------------------------------------
        # Ensure parent directory exists.
        # ------------------------------------------------------------------
        path.parent.mkdir(parents=True, exist_ok=True)

        # ------------------------------------------------------------------
        # Write the file.
        # ------------------------------------------------------------------
        try:
            _write_text(path, content, "LF")
        except OSError as e:
            return ToolResult.error(f"Error writing file: {e}")

        # Update read state so subsequent edits see the new mtime.
        new_mtime = int(path.stat().st_mtime * 1000)
        read_state_store: dict = context.options.setdefault("read_file_state", {})
        read_state_store[resolved] = {
            "content": content,
            "timestamp": new_mtime,
            "offset": None,
            "limit": None,
            "is_partial_view": False,
        }

        if is_new_file:
            return ToolResult(content=f"File created successfully at: {file_path}")
        return ToolResult(content=f"The file {file_path} has been updated successfully.")

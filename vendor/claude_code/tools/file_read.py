"""
file_read.py — port of FileReadTool.ts

Reads files from the local filesystem.  Supports:
  - Text files   → line-numbered output (cat -n format)
  - Images       → base64-encoded content block (PNG/JPG/GIF/WebP)
  - Jupyter notebooks (.ipynb) → formatted cell contents

Port notes
----------
The TypeScript implementation has extensive telemetry, PDF support, image
compression, prompt-cache deduplication, and skill discovery that are not
ported here.  The functional core — reading files and returning them in the
format the model expects — is faithfully ported.
"""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from typing import Any

from ..tool import Tool, ToolResult, ToolUseContext

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

MAX_LINES_TO_READ = 2000

# Image extensions handled as base64-encoded content blocks.
_IMAGE_EXTENSIONS = frozenset({"png", "jpg", "jpeg", "gif", "webp"})

_MEDIA_TYPES: dict[str, str] = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "webp": "image/webp",
}

_DESCRIPTION = f"""Reads a file from the local filesystem. You can access any file directly by using this tool.
Assume this tool is able to read all files on the machine. If the User provides a path to a file assume that path is valid. It is okay to read a file that does not exist; an error will be returned.

Usage:
- The file_path parameter must be an absolute path, not a relative path
- By default, it reads up to {MAX_LINES_TO_READ} lines starting from the beginning of the file
- You can optionally specify a line offset and limit (especially handy for long files), but it's recommended to read the whole file by not providing these parameters
- Results are returned using cat -n format, with line numbers starting at 1
- This tool allows Claude Code to read images (eg PNG, JPG, etc). When reading an image file the contents are presented visually as Claude Code is a multimodal LLM.
- This tool can read Jupyter notebooks (.ipynb files) and returns all cells with their outputs, combining code, text, and visualizations.
- This tool can only read files, not directories. To read a directory, use an ls command via the Bash tool.
- You will regularly be asked to read screenshots. If the user provides a path to a screenshot, ALWAYS use this tool to view the file at the path. This tool will work with all temporary file paths.
- If you read a file that exists but has empty contents you will receive a system reminder warning in place of file contents."""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _add_line_numbers(content: str, start_line: int = 1) -> str:
    """Format *content* with cat -n style line numbers.

    Output format: ``{n:>6}\\t{line_content}`` mirroring POSIX ``cat -n``.

    >>> _add_line_numbers("hello\\nworld", start_line=1)
    '     1\\thello\\n     2\\tworld'
    """
    if not content:
        return content
    lines = content.split("\n")
    parts: list[str] = []
    for i, line in enumerate(lines, start=start_line):
        parts.append(f"{i:>6}\t{line}")
    return "\n".join(parts)


def _decode_file_bytes(raw: bytes) -> str:
    """Decode *raw* bytes to a unicode string.

    Detects UTF-16 LE BOM; falls back to UTF-8 with lossy replacement.
    Normalises all line endings to LF.
    """
    if len(raw) >= 2 and raw[0] == 0xFF and raw[1] == 0xFE:
        text = raw.decode("utf-16-le")
    else:
        text = raw.decode("utf-8", errors="replace")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _format_notebook(nb: dict) -> str:
    """Render a Jupyter notebook dict as a human-readable string."""
    parts: list[str] = []
    for i, cell in enumerate(nb.get("cells", []), start=1):
        cell_type = cell.get("cell_type", "unknown")
        source_parts = cell.get("source", [])
        source = "".join(source_parts) if isinstance(source_parts, list) else source_parts
        parts.append(f"Cell {i} [{cell_type}]:\n{source}")
        # Include text outputs for code cells.
        if cell_type == "code":
            for output in cell.get("outputs", []):
                out_type = output.get("output_type", "")
                if out_type in ("stream", "display_data", "execute_result"):
                    raw_text = output.get("text", [])
                    if isinstance(raw_text, list):
                        text_str = "".join(raw_text)
                    else:
                        text_str = str(raw_text)
                    if text_str.strip():
                        parts.append(f"Output:\n{text_str}")
    return "\n\n".join(parts)


# ---------------------------------------------------------------------------
# Tool
# ---------------------------------------------------------------------------


class FileReadTool(Tool):
    """Read a file from the local filesystem."""

    name = "Read"
    is_concurrency_safe = True
    is_read_only = True

    def get_description(self) -> str:
        return _DESCRIPTION

    def get_input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "file_path": {
                    "type": "string",
                    "description": "The absolute path to the file to read",
                },
                "offset": {
                    "type": "integer",
                    "description": (
                        "The line number to start reading from. Only provide if"
                        " the file is too large to read at once"
                    ),
                },
                "limit": {
                    "type": "integer",
                    "description": (
                        "The number of lines to read. Only provide if the file is"
                        " too large to read at once."
                    ),
                },
            },
            "required": ["file_path"],
        }

    async def execute(
        self,
        tool_input: dict[str, Any],
        context: ToolUseContext,
    ) -> ToolResult:
        file_path: str = tool_input.get("file_path", "")
        offset: int | None = tool_input.get("offset")
        limit: int | None = tool_input.get("limit")

        # Resolve to absolute path.
        path = Path(file_path)
        if not path.is_absolute():
            path = Path(context.cwd) / path
        resolved = str(path.resolve())

        if not path.exists():
            return ToolResult.error(
                f"File does not exist. Current working directory is {context.cwd}."
            )
        if path.is_dir():
            return ToolResult.error(
                f"'{file_path}' is a directory, not a file."
                " Use the Bash tool with 'ls' to list its contents."
            )

        ext = path.suffix.lower().lstrip(".")

        # ------------------------------------------------------------------
        # Image files → base64 content block
        # ------------------------------------------------------------------
        if ext in _IMAGE_EXTENSIONS:
            try:
                raw = path.read_bytes()
            except OSError as e:
                return ToolResult.error(f"Error reading image: {e}")
            if not raw:
                return ToolResult.error(f"Image file is empty: {file_path}")
            encoded = base64.standard_b64encode(raw).decode("ascii")
            media_type = _MEDIA_TYPES.get(ext, "image/png")
            return ToolResult(
                content=[
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": media_type,
                            "data": encoded,
                        },
                    }
                ]
            )

        # ------------------------------------------------------------------
        # Jupyter notebooks → formatted cell text
        # ------------------------------------------------------------------
        if ext == "ipynb":
            try:
                nb = json.loads(path.read_bytes().decode("utf-8", errors="replace"))
            except (json.JSONDecodeError, OSError) as e:
                return ToolResult.error(f"Error reading notebook: {e}")
            content = _format_notebook(nb)
            mtime_ms = int(path.stat().st_mtime * 1000)
            _update_read_state(context, resolved, content, mtime_ms, offset, limit)
            if not content.strip():
                return ToolResult(
                    content=(
                        "<system-reminder>Warning: the file exists but the"
                        " contents are empty.</system-reminder>"
                    )
                )
            return ToolResult(content=content)

        # ------------------------------------------------------------------
        # Text files → line-numbered output
        # ------------------------------------------------------------------
        try:
            raw_bytes = path.read_bytes()
        except OSError as e:
            return ToolResult.error(f"Error reading file: {e}")

        text = _decode_file_bytes(raw_bytes)
        all_lines = text.split("\n")
        total_lines = len(all_lines)

        # Convert 1-based offset to 0-based index.
        start_idx: int
        if offset is None or offset <= 1:
            start_idx = 0
            effective_offset = 1
        else:
            start_idx = offset - 1
            effective_offset = offset

        if start_idx >= total_lines and total_lines > 0:
            return ToolResult(
                content=(
                    f"<system-reminder>Warning: the file exists but is shorter"
                    f" than the provided offset ({offset})."
                    f" The file has {total_lines} lines.</system-reminder>"
                )
            )

        # Apply limit (default: MAX_LINES_TO_READ for unlimited reads).
        max_lines = limit if limit is not None else MAX_LINES_TO_READ
        end_idx = min(start_idx + max_lines, total_lines)
        selected_lines = all_lines[start_idx:end_idx]
        selected_content = "\n".join(selected_lines)

        # Record read state for staleness detection by Write/Edit tools.
        mtime_ms = int(path.stat().st_mtime * 1000)
        _update_read_state(context, resolved, selected_content, mtime_ms, offset, limit)

        if not selected_content and total_lines == 0:
            return ToolResult(
                content=(
                    "<system-reminder>Warning: the file exists but the"
                    " contents are empty.</system-reminder>"
                )
            )

        # Format with line numbers (cat -n style, 1-based).
        formatted = _add_line_numbers(selected_content, start_line=effective_offset)

        # Append a truncation warning if the file was cut short.
        suffix = ""
        if limit is None and total_lines > MAX_LINES_TO_READ and end_idx < total_lines:
            remaining = total_lines - end_idx
            suffix = (
                f"\n<system-reminder>Warning: file truncated at line {end_idx}"
                f" ({remaining} more lines). Use offset and limit to read"
                f" specific portions.</system-reminder>"
            )

        return ToolResult(content=formatted + suffix)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _update_read_state(
    context: ToolUseContext,
    abs_path: str,
    content: str,
    mtime_ms: int,
    offset: int | None,
    limit: int | None,
) -> None:
    """Store read metadata in ``context.options["read_file_state"]``."""
    state: dict = context.options.setdefault("read_file_state", {})
    is_partial = (limit is not None) or (offset is not None and offset > 1)
    state[abs_path] = {
        "content": content,
        "timestamp": mtime_ms,
        "offset": offset,
        "limit": limit,
        "is_partial_view": is_partial,
    }

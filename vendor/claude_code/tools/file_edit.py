"""
file_edit.py — port of FileEditTool.ts + utils.ts

Performs exact-string replacement in a file.  Core logic ported from the
TypeScript ``utils.ts`` (applyEditToFile, findActualString, normalizeQuotes,
preserveQuoteStyle).

Port notes
----------
- Quote normalisation (curly → straight) is faithfully ported.
- The staleness / pre-read check mirrors the TypeScript validate step.
- LSP notifications, git-diff telemetry, and VS Code integration are omitted.
- Line-ending preservation: the original file's endings (CRLF vs LF) are
  detected and restored after the edit.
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
Performs exact string replacements in files.

Usage:
- You must use your `Read` tool at least once in the conversation before editing. This tool will error if you attempt an edit without reading the file.
- When editing text from Read tool output, ensure you preserve the exact indentation (tabs/spaces) as it appears AFTER the line number prefix. The line number prefix format is: line number + tab. Everything after that is the actual file content to match. Never include any part of the line number prefix in the old_string or new_string.
- ALWAYS prefer editing existing files in the codebase. NEVER write new files unless explicitly required.
- Only use emojis if the user explicitly requests it. Avoid adding emojis to files unless asked.
- The edit will FAIL if `old_string` is not unique in the file. Either provide a larger string with more surrounding context to make it unique or use `replace_all` to change every instance of `old_string`.
- Use `replace_all` for replacing and renaming strings across the file. This parameter is useful if you want to rename a variable for instance.\
"""

# ---------------------------------------------------------------------------
# Quote normalisation (port of normalizeQuotes in utils.ts)
# ---------------------------------------------------------------------------

# Left/right single curly quotes
_LEFT_SINGLE_CURLY = "\u2018"
_RIGHT_SINGLE_CURLY = "\u2019"
# Left/right double curly quotes
_LEFT_DOUBLE_CURLY = "\u201c"
_RIGHT_DOUBLE_CURLY = "\u201d"


def normalize_quotes(s: str) -> str:
    """Replace curly quotes with their straight-quote equivalents.

    Mirrors ``normalizeQuotes()`` in FileEditTool/utils.ts.
    """
    return (
        s.replace(_LEFT_SINGLE_CURLY, "'")
        .replace(_RIGHT_SINGLE_CURLY, "'")
        .replace(_LEFT_DOUBLE_CURLY, '"')
        .replace(_RIGHT_DOUBLE_CURLY, '"')
    )


# ---------------------------------------------------------------------------
# findActualString (port of findActualString in utils.ts)
# ---------------------------------------------------------------------------


def find_actual_string(file_content: str, search_string: str) -> str | None:
    """Return the substring of *file_content* that matches *search_string*.

    Tries an exact match first.  If that fails, normalises curly quotes in
    both strings and tries again.  Returns ``None`` when no match is found.

    Mirrors ``findActualString()`` in FileEditTool/utils.ts.
    """
    # Exact match.
    if search_string in file_content:
        return search_string

    # Quote-normalised match.
    norm_search = normalize_quotes(search_string)
    norm_file = normalize_quotes(file_content)

    idx = norm_file.find(norm_search)
    if idx != -1:
        # Return the actual substring from the original file at that position.
        return file_content[idx : idx + len(search_string)]

    return None


# ---------------------------------------------------------------------------
# preserveQuoteStyle (port of preserveQuoteStyle in utils.ts)
# ---------------------------------------------------------------------------


def _is_opening_context(chars: list[str], index: int) -> bool:
    """Return True when the character at *index* is in an opening-quote context."""
    if index == 0:
        return True
    prev = chars[index - 1]
    return prev in (" ", "\t", "\n", "\r", "(", "[", "{", "\u2014", "\u2013")


def _apply_curly_double_quotes(s: str) -> str:
    chars = list(s)
    result: list[str] = []
    for i, ch in enumerate(chars):
        if ch == '"':
            result.append(
                _LEFT_DOUBLE_CURLY if _is_opening_context(chars, i) else _RIGHT_DOUBLE_CURLY
            )
        else:
            result.append(ch)
    return "".join(result)


def _apply_curly_single_quotes(s: str) -> str:
    import re
    chars = list(s)
    result: list[str] = []
    for i, ch in enumerate(chars):
        if ch == "'":
            prev = chars[i - 1] if i > 0 else None
            nxt = chars[i + 1] if i < len(chars) - 1 else None
            prev_is_letter = prev is not None and bool(re.match(r"\p{L}", prev, re.UNICODE) if False else prev.isalpha())
            next_is_letter = nxt is not None and bool(nxt.isalpha())
            if prev_is_letter and next_is_letter:
                # Apostrophe in contraction → right single curly
                result.append(_RIGHT_SINGLE_CURLY)
            else:
                result.append(
                    _LEFT_SINGLE_CURLY if _is_opening_context(chars, i) else _RIGHT_SINGLE_CURLY
                )
        else:
            result.append(ch)
    return "".join(result)


def preserve_quote_style(
    old_string: str,
    actual_old_string: str,
    new_string: str,
) -> str:
    """Convert straight quotes in *new_string* to curly quotes when the file uses them.

    Called when *old_string* matched via quote normalisation (curly quotes in
    the file, straight quotes from the model).  Mirrors ``preserveQuoteStyle()``
    in utils.ts.
    """
    if old_string == actual_old_string:
        # No normalisation happened — nothing to do.
        return new_string

    has_double = _LEFT_DOUBLE_CURLY in actual_old_string or _RIGHT_DOUBLE_CURLY in actual_old_string
    has_single = _LEFT_SINGLE_CURLY in actual_old_string or _RIGHT_SINGLE_CURLY in actual_old_string

    if not has_double and not has_single:
        return new_string

    result = new_string
    if has_double:
        result = _apply_curly_double_quotes(result)
    if has_single:
        result = _apply_curly_single_quotes(result)
    return result


# ---------------------------------------------------------------------------
# applyEditToFile (port of applyEditToFile in utils.ts)
# ---------------------------------------------------------------------------


def apply_edit_to_file(
    original_content: str,
    old_string: str,
    new_string: str,
    replace_all: bool = False,
) -> str:
    """Apply a single edit to *original_content* and return the result.

    Handles the trailing-newline stripping edge-case from the TypeScript:
    when *new_string* is empty and *old_string* does not end with ``\\n``
    but ``old_string + "\\n"`` is present in the content, the newline is
    also consumed (avoids leaving a blank line where the deleted text was).

    Mirrors ``applyEditToFile()`` in FileEditTool/utils.ts.
    """
    if new_string != "":
        if replace_all:
            return original_content.replace(old_string, new_string)
        return original_content.replace(old_string, new_string, 1)

    # new_string is empty (deletion).
    strip_trailing_newline = (
        not old_string.endswith("\n")
        and (old_string + "\n") in original_content
    )
    target = old_string + "\n" if strip_trailing_newline else old_string
    if replace_all:
        return original_content.replace(target, "")
    return original_content.replace(target, "", 1)


# ---------------------------------------------------------------------------
# Line-ending helpers
# ---------------------------------------------------------------------------


def _detect_line_endings(text: str) -> str:
    """Return ``'CRLF'`` when *text* uses Windows line endings, else ``'LF'``."""
    return "CRLF" if "\r\n" in text else "LF"


def _restore_line_endings(text: str, endings: str) -> str:
    """Convert LF-normalised *text* back to *endings* (``'CRLF'`` or ``'LF'``)."""
    if endings == "CRLF":
        return text.replace("\n", "\r\n")
    return text


# ---------------------------------------------------------------------------
# Tool
# ---------------------------------------------------------------------------


class FileEditTool(Tool):
    """Perform exact string replacement in a file."""

    name = "Edit"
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
                    "description": "The absolute path to the file to modify",
                },
                "old_string": {
                    "type": "string",
                    "description": "The text to replace",
                },
                "new_string": {
                    "type": "string",
                    "description": "The text to replace it with (must be different from old_string)",
                },
                "replace_all": {
                    "type": "boolean",
                    "default": False,
                    "description": "Replace all occurrences of old_string (default false)",
                },
            },
            "required": ["file_path", "old_string", "new_string"],
        }

    async def execute(
        self,
        tool_input: dict[str, Any],
        context: ToolUseContext,
    ) -> ToolResult:
        file_path: str = tool_input.get("file_path", "")
        old_string: str = tool_input.get("old_string", "")
        new_string: str = tool_input.get("new_string", "")
        replace_all: bool = bool(tool_input.get("replace_all", False))

        if old_string == new_string:
            return ToolResult.error(
                "No changes to make: old_string and new_string are exactly the same."
            )

        # Resolve to absolute path.
        path = Path(file_path)
        if not path.is_absolute():
            path = Path(context.cwd) / path
        resolved = str(path.resolve())

        # ------------------------------------------------------------------
        # Read the file (or handle new-file creation when old_string is "").
        # ------------------------------------------------------------------
        read_state: dict = context.options.get("read_file_state", {})

        if not path.exists():
            if old_string == "":
                # Creating a new file.
                path.parent.mkdir(parents=True, exist_ok=True)
                try:
                    path.write_bytes(new_string.encode("utf-8"))
                except OSError as e:
                    return ToolResult.error(f"Error creating file: {e}")
                mtime_ms = int(path.stat().st_mtime * 1000)
                rs: dict = context.options.setdefault("read_file_state", {})
                rs[resolved] = {
                    "content": new_string,
                    "timestamp": mtime_ms,
                    "offset": None,
                    "limit": None,
                    "is_partial_view": False,
                }
                return ToolResult(content=f"The file {file_path} has been updated successfully.")
            return ToolResult.error(
                f"File does not exist. Current working directory is {context.cwd}."
            )

        # Validate the file was read before editing.
        entry = read_state.get(resolved)
        if entry is None or entry.get("is_partial_view"):
            return ToolResult.error(
                "File has not been read yet. Read it first before writing to it."
            )

        # Read current bytes.
        try:
            raw = path.read_bytes()
        except OSError as e:
            return ToolResult.error(f"Error reading file: {e}")

        # Detect encoding and line endings.
        if len(raw) >= 2 and raw[0] == 0xFF and raw[1] == 0xFE:
            encoding = "utf-16-le"
        else:
            encoding = "utf-8"

        try:
            original_raw_text = raw.decode(encoding, errors="replace")
        except Exception:
            original_raw_text = raw.decode("utf-8", errors="replace")

        line_endings = _detect_line_endings(original_raw_text)
        # Work with LF-normalised content internally.
        original_content = original_raw_text.replace("\r\n", "\n").replace("\r", "\n")

        # Staleness check.
        try:
            current_mtime = int(path.stat().st_mtime * 1000)
        except OSError:
            current_mtime = 0
        stored_ts: int = entry.get("timestamp", 0)
        if current_mtime > stored_ts:
            # Fallback: compare content to avoid false-positives on Windows.
            if original_content != entry.get("content", ""):
                return ToolResult.error(
                    "File has been modified since read, either by the user or by a"
                    " linter. Read it again before attempting to write it."
                )

        # ------------------------------------------------------------------
        # Find the actual string (with possible quote normalisation).
        # ------------------------------------------------------------------
        actual_old_string = find_actual_string(original_content, old_string)
        if actual_old_string is None:
            return ToolResult.error(
                f"String to replace not found in file.\nString: {old_string}"
            )

        # Count occurrences.
        occurrences = original_content.count(actual_old_string)
        if occurrences > 1 and not replace_all:
            return ToolResult.error(
                f"Found {occurrences} matches of the string to replace, but"
                " replace_all is false. To replace all occurrences, set"
                " replace_all to true. To replace only one occurrence, please"
                " provide more context to uniquely identify the instance.\n"
                f"String: {old_string}"
            )

        # Preserve curly-quote style in new_string.
        actual_new_string = preserve_quote_style(old_string, actual_old_string, new_string)

        # ------------------------------------------------------------------
        # Apply the edit.
        # ------------------------------------------------------------------
        updated_content = apply_edit_to_file(
            original_content, actual_old_string, actual_new_string, replace_all
        )

        if updated_content == original_content:
            return ToolResult.error("String not found in file. Failed to apply edit.")

        # Restore original line endings.
        final_content = _restore_line_endings(updated_content, line_endings)

        # ------------------------------------------------------------------
        # Write back to disk.
        # ------------------------------------------------------------------
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(final_content.encode(encoding, errors="replace"))
        except OSError as e:
            return ToolResult.error(f"Error writing file: {e}")

        # Update read state.
        new_mtime = int(path.stat().st_mtime * 1000)
        rs2: dict = context.options.setdefault("read_file_state", {})
        rs2[resolved] = {
            "content": updated_content,  # Store LF-normalised form.
            "timestamp": new_mtime,
            "offset": None,
            "limit": None,
            "is_partial_view": False,
        }

        if replace_all:
            return ToolResult(
                content=(
                    f"The file {file_path} has been updated."
                    " All occurrences were successfully replaced."
                )
            )
        return ToolResult(content=f"The file {file_path} has been updated successfully.")

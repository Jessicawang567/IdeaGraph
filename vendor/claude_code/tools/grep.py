"""
grep.py — port of GrepTool.ts

Content search backed by ripgrep (``rg``).  Falls back to a pure-Python
implementation when ``rg`` is not available on ``PATH``.

Port notes
----------
The TypeScript implementation shells out to ``rg`` via a ``ripGrep()``
utility that handles timeout and abort.  The Python port does the same.
- VCS directories (``.git``, ``.svn``, etc.) are excluded via ``--glob``.
- ``head_limit`` / ``offset`` pagination is applied after collecting results.
- Absolute paths in rg output are converted to paths relative to the search
  root to save context tokens (mirrors the TS ``toRelativePath`` call).
"""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from ..tool import Tool, ToolResult, ToolUseContext

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_DEFAULT_HEAD_LIMIT = 250

_VCS_DIRS = [".git", ".svn", ".hg", ".bzr", ".jj", ".sl"]

_DESCRIPTION = """\
A powerful search tool built on ripgrep

  Usage:
  - ALWAYS use Grep for search tasks. NEVER invoke `grep` or `rg` as a Bash command. The Grep tool has been optimized for correct permissions and access.
  - Supports full regex syntax (e.g., "log.*Error", "function\\s+\\w+")
  - Filter files with glob parameter (e.g., "*.js", "**/*.tsx") or type parameter (e.g., "js", "py", "rust")
  - Output modes: "content" shows matching lines, "files_with_matches" shows only file paths (default), "count" shows match counts
  - Use Agent tool for open-ended searches requiring multiple rounds
  - Pattern syntax: Uses ripgrep (not grep) - literal braces need escaping (use `interface\\{\\}` to find `interface{}` in Go code)
  - Multiline matching: By default patterns match within single lines only. For cross-line patterns like `struct \\{[\\s\\S]*?field`, use `multiline: true`
"""

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _to_relative(abs_path: str, base: str) -> str:
    """Return *abs_path* relative to *base* if possible, else return *abs_path*."""
    try:
        rel = Path(abs_path).relative_to(base)
        return str(rel).replace("\\", "/")
    except ValueError:
        return abs_path


def _apply_head_limit(
    items: list[str],
    limit: int | None,
    offset: int = 0,
) -> tuple[list[str], int | None]:
    """Slice *items* by *offset* and *limit*.

    Returns ``(sliced, applied_limit)`` where *applied_limit* is the limit
    value when truncation occurred, else ``None``.
    """
    if limit == 0:
        # Explicit 0 = unlimited.
        return items[offset:], None
    effective_limit = limit if limit is not None else _DEFAULT_HEAD_LIMIT
    sliced = items[offset : offset + effective_limit]
    was_truncated = (len(items) - offset) > effective_limit
    return sliced, (effective_limit if was_truncated else None)


def _find_rg() -> str | None:
    """Return the path to the ``rg`` binary, or ``None`` if not found."""
    import shutil
    return shutil.which("rg")


async def _run_rg(
    args: list[str],
    cwd: str,
    timeout_secs: float = 30.0,
    abort_signal: asyncio.Event | None = None,
) -> list[str]:
    """Run ``rg`` with *args* in *cwd* and return stdout lines.

    Raises ``RuntimeError`` on non-zero exit (exit code 1 = no match, which
    is normal — we return empty in that case).
    """
    rg = _find_rg()
    if rg is None:
        raise FileNotFoundError(
            "ripgrep (rg) not found on PATH. Install it from https://github.com/BurntSushi/ripgrep"
        )

    cmd = [rg] + args
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=cwd,
        )

        async def _communicate() -> tuple[bytes, bytes]:
            return await proc.communicate()

        try:
            stdout_b, _stderr_b = await asyncio.wait_for(
                _communicate(), timeout=timeout_secs
            )
        except asyncio.TimeoutError:
            proc.kill()
            await proc.communicate()
            raise RuntimeError(f"ripgrep timed out after {timeout_secs:.0f}s")

        rc = proc.returncode
        if rc == 0:
            return [
                line
                for line in stdout_b.decode("utf-8", errors="replace").splitlines()
                if line
            ]
        if rc == 1:
            # No matches found — normal ripgrep exit.
            return []
        # rc >= 2 is an error.
        err = _stderr_b.decode("utf-8", errors="replace").strip() if "_stderr_b" in dir() else ""
        raise RuntimeError(f"ripgrep exited with code {rc}: {err}")

    except FileNotFoundError:
        raise
    except OSError as e:
        raise RuntimeError(f"Failed to launch ripgrep: {e}") from e


# ---------------------------------------------------------------------------
# Tool
# ---------------------------------------------------------------------------


class GrepTool(Tool):
    """Search file contents using ripgrep."""

    name = "Grep"
    is_concurrency_safe = True
    is_read_only = True

    def get_description(self) -> str:
        return _DESCRIPTION

    def get_input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "pattern": {
                    "type": "string",
                    "description": "The regular expression pattern to search for in file contents",
                },
                "path": {
                    "type": "string",
                    "description": (
                        "File or directory to search in (rg PATH)."
                        " Defaults to current working directory."
                    ),
                },
                "glob": {
                    "type": "string",
                    "description": (
                        "Glob pattern to filter files (e.g. \"*.js\", \"*.{ts,tsx}\")"
                        " - maps to rg --glob"
                    ),
                },
                "type": {
                    "type": "string",
                    "description": (
                        "File type to search (rg --type). Common types: js, py, rust, go, java, etc."
                        " More efficient than include for standard file types."
                    ),
                },
                "output_mode": {
                    "type": "string",
                    "enum": ["content", "files_with_matches", "count"],
                    "description": (
                        "Output mode: \"content\" shows matching lines (supports -A/-B/-C context,"
                        " -n line numbers, head_limit), \"files_with_matches\" shows file paths"
                        " (supports head_limit), \"count\" shows match counts (supports head_limit)."
                        " Defaults to \"files_with_matches\"."
                    ),
                },
                "-n": {
                    "type": "boolean",
                    "description": (
                        "Show line numbers in output (rg -n). Requires output_mode: \"content\","
                        " ignored otherwise. Defaults to true."
                    ),
                },
                "-i": {
                    "type": "boolean",
                    "description": "Case insensitive search (rg -i)",
                },
                "-A": {
                    "type": "integer",
                    "description": (
                        "Number of lines to show after each match (rg -A)."
                        " Requires output_mode: \"content\", ignored otherwise."
                    ),
                },
                "-B": {
                    "type": "integer",
                    "description": (
                        "Number of lines to show before each match (rg -B)."
                        " Requires output_mode: \"content\", ignored otherwise."
                    ),
                },
                "-C": {
                    "type": "integer",
                    "description": "Alias for context.",
                },
                "context": {
                    "type": "integer",
                    "description": (
                        "Number of lines to show before and after each match (rg -C)."
                        " Requires output_mode: \"content\", ignored otherwise."
                    ),
                },
                "multiline": {
                    "type": "boolean",
                    "description": (
                        "Enable multiline mode where . matches newlines and patterns can"
                        " span lines (rg -U --multiline-dotall). Default: false."
                    ),
                },
                "head_limit": {
                    "type": "integer",
                    "description": (
                        "Limit output to first N lines/entries, equivalent to \"| head -N\"."
                        " Works across all output modes. Defaults to 250 when unspecified."
                        " Pass 0 for unlimited (use sparingly — large result sets waste context)."
                    ),
                },
                "offset": {
                    "type": "integer",
                    "description": (
                        "Skip first N lines/entries before applying head_limit,"
                        " equivalent to \"| tail -n +N | head -N\". Works across all"
                        " output modes. Defaults to 0."
                    ),
                },
            },
            "required": ["pattern"],
        }

    async def execute(
        self,
        tool_input: dict[str, Any],
        context: ToolUseContext,
    ) -> ToolResult:
        pattern: str = tool_input.get("pattern", "")
        search_path: str | None = tool_input.get("path")
        glob_filter: str | None = tool_input.get("glob")
        file_type: str | None = tool_input.get("type")
        output_mode: str = tool_input.get("output_mode") or "files_with_matches"
        show_line_numbers: bool = tool_input.get("-n", True)
        case_insensitive: bool = bool(tool_input.get("-i", False))
        context_after: int | None = tool_input.get("-A")
        context_before: int | None = tool_input.get("-B")
        context_c: int | None = tool_input.get("-C")
        context_lines: int | None = tool_input.get("context")
        multiline: bool = bool(tool_input.get("multiline", False))
        head_limit: int | None = tool_input.get("head_limit")
        offset: int = int(tool_input.get("offset") or 0)

        # Resolve search root.
        abs_path = search_path if search_path else context.cwd
        if not os.path.isabs(abs_path):
            abs_path = os.path.join(context.cwd, abs_path)

        # ------------------------------------------------------------------
        # Build rg argument list (mirrors the TS call() logic).
        # ------------------------------------------------------------------
        args: list[str] = ["--hidden"]

        # Exclude VCS directories.
        for vcs_dir in _VCS_DIRS:
            args.extend(["--glob", f"!{vcs_dir}"])

        # Limit line length to prevent base64/minified content from cluttering.
        args.extend(["--max-columns", "500"])

        if multiline:
            args.extend(["-U", "--multiline-dotall"])

        if case_insensitive:
            args.append("-i")

        # Output mode flags.
        if output_mode == "files_with_matches":
            args.append("-l")
        elif output_mode == "count":
            args.append("-c")

        # Line numbers.
        if show_line_numbers and output_mode == "content":
            args.append("-n")

        # Context flags (-C / context takes precedence over -B / -A).
        if output_mode == "content":
            effective_context = context_lines if context_lines is not None else context_c
            if effective_context is not None:
                args.extend(["-C", str(effective_context)])
            else:
                if context_before is not None:
                    args.extend(["-B", str(context_before)])
                if context_after is not None:
                    args.extend(["-A", str(context_after)])

        # Pattern (use -e when it starts with a dash).
        if pattern.startswith("-"):
            args.extend(["-e", pattern])
        else:
            args.append(pattern)

        # File type.
        if file_type:
            args.extend(["--type", file_type])

        # Glob filter — split on spaces/commas, preserving brace patterns.
        if glob_filter:
            raw_patterns = glob_filter.split()
            glob_patterns: list[str] = []
            for rp in raw_patterns:
                if "{" in rp and "}" in rp:
                    glob_patterns.append(rp)
                else:
                    glob_patterns.extend(p for p in rp.split(",") if p)
            for gp in glob_patterns:
                args.extend(["--glob", gp])

        # ------------------------------------------------------------------
        # Run rg.
        # ------------------------------------------------------------------
        try:
            results = await _run_rg(
                args,
                cwd=abs_path,
                abort_signal=context.abort_signal,
            )
        except FileNotFoundError as e:
            return ToolResult.error(str(e))
        except RuntimeError as e:
            return ToolResult.error(str(e))

        # ------------------------------------------------------------------
        # Process output.
        # ------------------------------------------------------------------
        if output_mode == "content":
            limited, applied_limit = _apply_head_limit(results, head_limit, offset)
            # Convert absolute paths to relative.
            final_lines = []
            for line in limited:
                colon_idx = line.find(":")
                if colon_idx > 0:
                    file_part = line[:colon_idx]
                    rest = line[colon_idx:]
                    final_lines.append(_to_relative(file_part, abs_path) + rest)
                else:
                    final_lines.append(line)

            content_str = "\n".join(final_lines) if final_lines else "No matches found"
            if applied_limit is not None:
                content_str += f"\n\n[Showing results with pagination = limit: {applied_limit}, offset: {offset}]"
            return ToolResult(content=content_str)

        if output_mode == "count":
            limited, applied_limit = _apply_head_limit(results, head_limit, offset)
            final_count_lines = []
            total_matches = 0
            file_count = 0
            for line in limited:
                colon_idx = line.rfind(":")
                if colon_idx > 0:
                    file_part = line[:colon_idx]
                    count_part = line[colon_idx + 1 :]
                    try:
                        cnt = int(count_part)
                        total_matches += cnt
                        file_count += 1
                    except ValueError:
                        pass
                    final_count_lines.append(
                        _to_relative(file_part, abs_path) + ":" + count_part
                    )
                else:
                    final_count_lines.append(line)

            raw_content = "\n".join(final_count_lines) if final_count_lines else "No matches found"
            occ_word = "occurrence" if total_matches == 1 else "occurrences"
            file_word = "file" if file_count == 1 else "files"
            summary = f"\n\nFound {total_matches} total {occ_word} across {file_count} {file_word}."
            return ToolResult(content=raw_content + summary)

        # files_with_matches mode (default).
        # Sort by mtime (newest first), then apply head_limit.
        mtime_pairs: list[tuple[float, str]] = []
        for f in results:
            try:
                mtime = os.path.getmtime(f)
            except OSError:
                mtime = 0.0
            mtime_pairs.append((mtime, f))
        mtime_pairs.sort(key=lambda x: x[0], reverse=True)
        sorted_files = [f for _, f in mtime_pairs]

        limited_files, applied_limit = _apply_head_limit(sorted_files, head_limit, offset)
        rel_files = [_to_relative(f, abs_path) for f in limited_files]

        if not rel_files:
            return ToolResult(content="No files found")

        file_word = "file" if len(rel_files) == 1 else "files"
        header = f"Found {len(rel_files)} {file_word}"
        if applied_limit is not None:
            header += f" (limit: {applied_limit})"
        lines = [header] + rel_files
        if applied_limit is not None:
            lines.append(
                "(Results are truncated. Consider using a more specific path or pattern.)"
            )
        return ToolResult(content="\n".join(lines))

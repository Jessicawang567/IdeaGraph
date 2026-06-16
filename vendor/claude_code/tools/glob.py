"""
glob.py — port of GlobTool.ts

Fast file-pattern matching using Python's ``pathlib``.

Behaviour differences from the TypeScript original
---------------------------------------------------
- The TS implementation uses a custom ``glob()`` utility that integrates with
  the permission system.  The Python port uses ``pathlib.Path.rglob()`` /
  ``Path.glob()`` and filters directory exclusions manually.
- Results are returned as paths relative to the search root (matching the
  TS ``toRelativePath`` call), sorted by modification time (newest first).
- The default cap of 100 results is preserved.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

from ..tool import Tool, ToolResult, ToolUseContext

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_DEFAULT_LIMIT = 100

# Directories to skip unconditionally.
_SKIP_DIRS = frozenset(
    {
        ".git",
        ".svn",
        ".hg",
        ".bzr",
        "node_modules",
        "__pycache__",
        ".mypy_cache",
        ".pytest_cache",
        ".tox",
        ".venv",
        "venv",
        ".env",
        "dist",
        "build",
        ".next",
        ".nuxt",
        "coverage",
        ".DS_Store",
    }
)

_DESCRIPTION = """\
- Fast file pattern matching tool that works with any codebase size
- Supports glob patterns like "**/*.js" or "src/**/*.ts"
- Returns matching file paths sorted by modification time
- Use this tool when you need to find files by name patterns
- When you are doing an open ended search that may require multiple rounds of globbing and grepping, use the Agent tool instead\
"""

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _should_skip_dir(dir_path: Path) -> bool:
    """Return True when *dir_path* should be excluded from traversal."""
    return dir_path.name in _SKIP_DIRS


def _iter_glob_matches(
    base: Path,
    pattern: str,
    limit: int,
) -> tuple[list[Path], bool]:
    """Yield files matching *pattern* under *base*, up to *limit*.

    Returns ``(files, truncated)`` where *truncated* is True when the result
    set was capped at *limit*.
    """
    matches: list[tuple[float, Path]] = []
    truncated = False
    count = 0

    try:
        for p in base.rglob(pattern):
            # Skip if any ancestor directory is in the exclusion set.
            try:
                rel = p.relative_to(base)
            except ValueError:
                continue
            # Check every part of the relative path.
            if any(part in _SKIP_DIRS for part in rel.parts[:-1]):
                continue
            if not p.is_file():
                continue

            try:
                mtime = p.stat().st_mtime
            except OSError:
                mtime = 0.0

            matches.append((mtime, p))
            count += 1
            if count >= limit * 4:
                # Collect enough to sort well, then stop early.
                truncated = True
                break
    except (OSError, PermissionError):
        pass

    # Sort newest-first, then cap to limit.
    matches.sort(key=lambda x: x[0], reverse=True)
    final = [p for _, p in matches[:limit]]
    if len(matches) > limit:
        truncated = True
    return final, truncated


# ---------------------------------------------------------------------------
# Tool
# ---------------------------------------------------------------------------


class GlobTool(Tool):
    """Fast file pattern matching using glob syntax."""

    name = "Glob"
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
                    "description": "The glob pattern to match files against",
                },
                "path": {
                    "type": "string",
                    "description": (
                        "The directory to search in. If not specified, the current"
                        " working directory will be used. IMPORTANT: Omit this field"
                        " to use the default directory. DO NOT enter \"undefined\" or"
                        " \"null\" - simply omit it for the default behavior."
                        " Must be a valid directory path if provided."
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

        # Resolve search root.
        if search_path:
            base = Path(search_path)
            if not base.is_absolute():
                base = Path(context.cwd) / base
        else:
            base = Path(context.cwd)

        if not base.exists():
            return ToolResult.error(
                f"Directory does not exist: {search_path or context.cwd}"
            )
        if not base.is_dir():
            return ToolResult.error(
                f"Path is not a directory: {search_path}"
            )

        start = time.monotonic()
        limit = int(context.options.get("glob_limit", _DEFAULT_LIMIT))
        files, truncated = _iter_glob_matches(base, pattern, limit)
        duration_ms = int((time.monotonic() - start) * 1000)

        if not files:
            return ToolResult(content="No files found")

        # Return paths relative to the search base (mirrors TS toRelativePath).
        rel_paths: list[str] = []
        for f in files:
            try:
                rel = f.relative_to(base)
                rel_paths.append(str(rel).replace("\\", "/"))
            except ValueError:
                rel_paths.append(str(f))

        lines = list(rel_paths)
        if truncated:
            lines.append(
                "(Results are truncated. Consider using a more specific path or pattern.)"
            )

        return ToolResult(content="\n".join(lines))

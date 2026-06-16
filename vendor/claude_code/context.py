"""
context.py — port of src/context.ts

Provides git status and user/system context strings that are prepended to
each conversation as a session-scoped cache prefix.

All public functions are async.  Results are intentionally **not** cached at
module level (unlike the TypeScript ``memoize``); callers that want caching
should cache the result of :func:`fetch_system_prompt_parts` in
:mod:`claude_code.query_context`.
"""

from __future__ import annotations

import asyncio
import os
import sys
from datetime import date
from pathlib import Path
from typing import Any

from .claudemd import async_get_combined_claude_md

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_MAX_STATUS_CHARS = 2000
_GIT_LOG_LIMIT = 5


# ---------------------------------------------------------------------------
# Git helpers
# ---------------------------------------------------------------------------


async def _run_git(
    args: list[str],
    cwd: str,
    timeout: float = 10.0,
) -> tuple[str, int]:
    """Run a git sub-command and return ``(stdout, returncode)``.

    ``stderr`` is discarded.  Returns ``("", 1)`` on timeout or OS error.
    """
    git_exe = _git_executable()
    try:
        proc = await asyncio.create_subprocess_exec(
            git_exe,
            *args,
            cwd=cwd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            stdout_b, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.communicate()
            return "", 1
        return stdout_b.decode("utf-8", errors="replace").strip(), proc.returncode
    except (OSError, FileNotFoundError):
        return "", 1


def _git_executable() -> str:
    """Return the git binary name, respecting the ``GIT_EXECUTABLE`` env var."""
    return os.environ.get("GIT_EXECUTABLE", "git")


async def _is_git_repo(cwd: str) -> bool:
    """Return ``True`` when *cwd* is inside a git repository."""
    _, code = await _run_git(
        ["rev-parse", "--is-inside-work-tree"],
        cwd=cwd,
    )
    return code == 0


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


async def get_git_status(cwd: str) -> dict[str, Any] | None:
    """Return a structured git-status snapshot for *cwd*, or ``None``.

    Returns ``None`` when:
    - *cwd* is not inside a git repository, or
    - git is not installed, or
    - git commands fail.

    The returned dict has the following keys:

    - ``branch``: current branch name (str)
    - ``main_branch``: default/main branch name (str)
    - ``status``: short ``git status`` output (str, truncated to 2 000 chars)
    - ``recent_commits``: list of ``git log --oneline`` lines (list[str])
    - ``user_name``: ``git config user.name`` value, or ``None``
    """
    if not await _is_git_repo(cwd):
        return None

    # Run all git commands concurrently.
    branch_out, branch_status_out, main_out, log_out, user_out = await asyncio.gather(
        _run_git(["--no-optional-locks", "branch", "--show-current"], cwd=cwd),
        _run_git(["--no-optional-locks", "status", "--short"], cwd=cwd),
        _run_git(
            ["--no-optional-locks", "rev-parse", "--abbrev-ref", "origin/HEAD"],
            cwd=cwd,
        ),
        _run_git(
            ["--no-optional-locks", "log", "--oneline", f"-n{_GIT_LOG_LIMIT}"],
            cwd=cwd,
        ),
        _run_git(["config", "user.name"], cwd=cwd),
    )

    branch = branch_out[0] or "HEAD"

    # Derive the main branch name from "origin/HEAD" (e.g. "origin/main" → "main").
    raw_main = main_out[0]
    if raw_main.startswith("origin/"):
        main_branch = raw_main[len("origin/"):]
    elif raw_main:
        main_branch = raw_main
    else:
        main_branch = "main"

    raw_status = branch_status_out[0]
    if len(raw_status) > _MAX_STATUS_CHARS:
        raw_status = (
            raw_status[:_MAX_STATUS_CHARS]
            + "\n... (truncated — run `git status` in BashTool for full output)"
        )

    recent_commits = [line for line in log_out[0].splitlines() if line.strip()]

    user_name: str | None = user_out[0] or None

    return {
        "branch": branch,
        "main_branch": main_branch,
        "status": raw_status,
        "recent_commits": recent_commits,
        "user_name": user_name,
    }


async def get_system_context(cwd: str) -> str:
    """Return a formatted system-context string containing git information.

    This string is prepended to the API ``system`` prompt as the
    ``systemContext`` cache-key segment.  It is stable for the lifetime of
    a session (git status is snapshotted once at session start).

    Returns an empty string when *cwd* is not a git repo or git is unavailable.
    """
    git = await get_git_status(cwd)
    if not git:
        return ""

    lines: list[str] = [
        "This is the git status at the start of the conversation. "
        "Note that this status is a snapshot in time and will not update during "
        "the conversation.",
        f"Current branch: {git['branch']}",
        f"Main branch (you will usually use this for PRs): {git['main_branch']}",
    ]
    if git.get("user_name"):
        lines.append(f"Git user: {git['user_name']}")

    status_body = git["status"] or "(clean)"
    lines.append(f"Status:\n{status_body}")

    commits = git["recent_commits"]
    commit_body = "\n".join(commits) if commits else "(no commits)"
    lines.append(f"Recent commits:\n{commit_body}")

    return "\n\n".join(lines)


async def get_user_context(cwd: str) -> str:
    """Return the user-context string for the current working directory.

    Combines:
    - Content of all discovered CLAUDE.md files (from :mod:`.claudemd`).
    - Today's date.

    The result is prepended to the API ``system`` prompt as the
    ``userContext`` cache-key segment.
    """
    parts: list[str] = []

    claude_md = await async_get_combined_claude_md(cwd)
    if claude_md.strip():
        parts.append(claude_md)

    today = date.today().isoformat()
    parts.append(f"Today's date is {today}.")

    return "\n\n".join(parts)


__all__ = [
    "get_git_status",
    "get_system_context",
    "get_user_context",
]

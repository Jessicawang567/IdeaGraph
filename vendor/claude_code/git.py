"""
Port of src/utils/git/ — Git command execution utilities.

Provides thin asyncio wrappers around common git operations.  All
subprocess execution is non-blocking via asyncio.create_subprocess_exec.

Key design notes from the TypeScript source:
  - findGitRoot walks parent directories looking for .git (file or dir).
  - dirIsInGitRepo is the async equivalent, running `git rev-parse`.
  - Most callers simply need branch name, root, or short status.
"""

from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Low-level subprocess helper
# ---------------------------------------------------------------------------


class GitError(Exception):
    """Raised when a git command exits with a non-zero status."""

    def __init__(self, args: list[str], returncode: int, stderr: str) -> None:
        self.git_args = args
        self.returncode = returncode
        self.stderr = stderr
        super().__init__(
            f"git {' '.join(args)} exited with code {returncode}: {stderr.strip()}"
        )


async def run_git(
    args: list[str],
    cwd: str,
    timeout: float = 30.0,
) -> tuple[str, str]:
    """Run a git command in *cwd*.

    Returns ``(stdout, stderr)`` on success (exit code 0).
    Raises ``GitError`` on non-zero exit.
    Raises ``asyncio.TimeoutError`` if the command exceeds *timeout* seconds.
    """
    try:
        proc = await asyncio.create_subprocess_exec(
            "git",
            *args,
            cwd=cwd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout_b, stderr_b = await asyncio.wait_for(
                proc.communicate(), timeout=timeout
            )
        except asyncio.TimeoutError:
            proc.kill()
            await proc.communicate()  # drain pipes
            raise

        stdout = stdout_b.decode(errors="replace")
        stderr = stderr_b.decode(errors="replace")

        if proc.returncode != 0:
            raise GitError(args, proc.returncode, stderr)

        return stdout, stderr

    except FileNotFoundError as exc:
        raise GitError(args, -1, "git executable not found") from exc


# ---------------------------------------------------------------------------
# High-level helpers
# ---------------------------------------------------------------------------


async def is_git_repo(cwd: str) -> bool:
    """Return True if *cwd* is inside a git repository.

    Uses ``git rev-parse --git-dir`` which is the canonical check.
    """
    try:
        await run_git(["rev-parse", "--git-dir"], cwd=cwd, timeout=5.0)
        return True
    except (GitError, asyncio.TimeoutError):
        return False


async def get_git_root(cwd: str) -> str | None:
    """Return the absolute path of the git root directory, or None.

    Runs ``git rev-parse --show-toplevel`` inside *cwd*.
    """
    try:
        stdout, _ = await run_git(
            ["rev-parse", "--show-toplevel"], cwd=cwd, timeout=5.0
        )
        return stdout.strip() or None
    except (GitError, asyncio.TimeoutError):
        return None


async def get_current_branch(cwd: str) -> str | None:
    """Return the current branch name, or None if not in a git repo.

    Returns the symbolic name (e.g. ``"main"``) for a branch, or None for
    detached HEAD or when *cwd* is not a git repo.
    """
    try:
        stdout, _ = await run_git(
            ["rev-parse", "--abbrev-ref", "HEAD"], cwd=cwd, timeout=5.0
        )
        name = stdout.strip()
        # git prints "HEAD" when in detached HEAD state
        return name if name and name != "HEAD" else None
    except (GitError, asyncio.TimeoutError):
        return None


async def get_short_status(cwd: str) -> str:
    """Return the output of ``git status --short`` for *cwd*.

    Returns an empty string if *cwd* is not a git repo.
    """
    try:
        stdout, _ = await run_git(["status", "--short"], cwd=cwd, timeout=10.0)
        return stdout
    except (GitError, asyncio.TimeoutError):
        return ""


async def get_recent_commits(cwd: str, n: int = 10) -> list[str]:
    """Return the last *n* commit messages (subject lines) for *cwd*.

    Returns an empty list if *cwd* is not a git repo or the repo has no
    commits yet.
    """
    try:
        stdout, _ = await run_git(
            ["log", f"--max-count={n}", "--pretty=format:%s"],
            cwd=cwd,
            timeout=10.0,
        )
        lines = [line for line in stdout.splitlines() if line.strip()]
        return lines
    except (GitError, asyncio.TimeoutError):
        return []


# ---------------------------------------------------------------------------
# Synchronous filesystem walk (no subprocess) — mirrors findGitRoot() in TS
# ---------------------------------------------------------------------------


def find_git_root_sync(start: str) -> str | None:
    """Walk upward from *start* to find the nearest directory containing .git.

    Mirrors findGitRootImpl() in src/utils/git.ts.  Returns the absolute
    path of the git root, or None.

    This is a synchronous helper used for path resolution before an event
    loop is available.  Prefer get_git_root() in async contexts.
    """
    current = Path(start).resolve()
    while True:
        git_candidate = current / ".git"
        try:
            st = git_candidate.stat()
            # .git may be a directory (normal repo) or a file (worktree)
            if git_candidate.is_dir() or git_candidate.is_file():
                return str(current)
        except OSError:
            pass
        parent = current.parent
        if parent == current:
            break
        current = parent
    return None

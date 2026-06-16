"""
Filesystem helpers — port of src/utils/{worktree,cwd,lockfile,filePersistence}.

Provides:
  - atomic_write / atomic_json_write: write-then-rename for crash safety.
  - FilePersistence: a file-locked read/write wrapper.
  - detect_line_endings / preserve_line_endings: CRLF/LF normalisation.

The filelock package is used for advisory file locking.  Install it with:

    pip install filelock

If filelock is not available, FilePersistence falls back to a plain asyncio
lock, which is sufficient for single-process use but provides no cross-
process safety guarantees.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

try:
    from filelock import FileLock as _FileLock  # type: ignore[import-untyped]
    _HAS_FILELOCK = True
except ImportError:
    _HAS_FILELOCK = False
    logger.debug("filelock not installed — FilePersistence uses asyncio.Lock only")


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_LOCK_SUFFIX = ".lock"


# ---------------------------------------------------------------------------
# Line-ending helpers
# ---------------------------------------------------------------------------


def detect_line_endings(content: str) -> str:
    """Return ``"CRLF"`` or ``"LF"`` based on the predominant line ending in
    *content*.

    Prefers CRLF only when CRLF endings outnumber bare LF endings.
    """
    crlf_count = content.count("\r\n")
    lf_count = content.count("\n") - crlf_count
    return "CRLF" if crlf_count > lf_count else "LF"


def preserve_line_endings(original: str, modified: str) -> str:
    """Convert *modified* to use the same line endings as *original*.

    If *original* uses CRLF and *modified* uses LF (the common case after
    a text edit), replace bare ``\\n`` with ``\\r\\n`` in *modified*.
    No-op when both use the same ending style.
    """
    original_ending = detect_line_endings(original)
    modified_ending = detect_line_endings(modified)

    if original_ending == modified_ending:
        return modified

    if original_ending == "CRLF" and modified_ending == "LF":
        # Normalise first to avoid double-converting any pre-existing CRLFs
        normalised = modified.replace("\r\n", "\n")
        return normalised.replace("\n", "\r\n")

    if original_ending == "LF" and modified_ending == "CRLF":
        return modified.replace("\r\n", "\n")

    return modified  # should not be reached


# ---------------------------------------------------------------------------
# Lock path helper
# ---------------------------------------------------------------------------


def get_lock_path(path: Path) -> Path:
    """Return the advisory lock file path for *path*.

    Mirrors the convention used in the TypeScript lockfile utilities:
    ``<original-path>.lock``.
    """
    return path.with_suffix(path.suffix + _LOCK_SUFFIX)


# ---------------------------------------------------------------------------
# Atomic write helpers
# ---------------------------------------------------------------------------


async def atomic_write(
    path: Path,
    content: str | bytes,
    mode: str = "w",
) -> None:
    """Write *content* to *path* atomically using a temp-file + rename.

    Creates parent directories as needed.  On POSIX systems the rename is
    atomic; on Windows it is best-effort (os.replace raises if the target is
    open by another process, which is safer than a partial write).

    *mode* should be ``"w"`` for text or ``"wb"`` for binary.
    """
    path = Path(path)
    parent = path.parent

    def _write() -> None:
        parent.mkdir(parents=True, exist_ok=True)
        # Write to a sibling temp file so the rename stays on the same
        # filesystem (avoids cross-device rename errors on Linux).
        fd, tmp_path = tempfile.mkstemp(dir=parent, prefix=".tmp_")
        try:
            with os.fdopen(fd, mode) as fh:
                fh.write(content)
            os.replace(tmp_path, path)
        except Exception:
            # Best-effort cleanup of the temp file
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise

    await asyncio.to_thread(_write)


async def atomic_json_write(path: Path, data: Any) -> None:
    """Serialise *data* to JSON and write to *path* atomically.

    Uses atomic_write() under the hood.  Indented with 2 spaces for
    readability, consistent with the TypeScript JSON helpers.
    """
    serialised = json.dumps(data, indent=2, ensure_ascii=False)
    await atomic_write(path, serialised, mode="w")


# ---------------------------------------------------------------------------
# FilePersistence
# ---------------------------------------------------------------------------


class FilePersistence:
    """Manages atomic reads and writes for a single file with advisory locking.

    Port of the filePersistence utilities in the TypeScript source.

    When ``filelock`` is available, uses cross-process file locking via
    ``FileLock``.  Otherwise falls back to an ``asyncio.Lock`` that is only
    effective within a single process.

    Usage::

        store = FilePersistence(Path("~/.claude/my-data.json").expanduser())
        raw = await store.read()         # str | None
        await store.write('{"key": 1}')  # atomic
    """

    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._lock_path = get_lock_path(self._path)
        self._async_lock = asyncio.Lock()

    async def read(self) -> str | None:
        """Return the file contents as a string, or None if it does not exist."""

        def _read() -> str | None:
            try:
                return self._path.read_text(encoding="utf-8")
            except FileNotFoundError:
                return None

        return await asyncio.to_thread(_read)

    async def write(self, content: str) -> None:
        """Write *content* atomically, holding an advisory lock.

        Creates parent directories as needed.
        """
        async with self._async_lock:
            if _HAS_FILELOCK:
                await self._write_with_filelock(content)
            else:
                await atomic_write(self._path, content, mode="w")

    async def _write_with_filelock(self, content: str) -> None:
        """Write via filelock for cross-process safety."""
        lock_path = str(self._lock_path)

        def _do_write() -> None:
            with _FileLock(lock_path, timeout=10):
                # Ensure parent exists inside the lock to avoid TOCTOU
                self._path.parent.mkdir(parents=True, exist_ok=True)
                fd, tmp = tempfile.mkstemp(
                    dir=self._path.parent, prefix=".tmp_"
                )
                try:
                    with os.fdopen(fd, "w", encoding="utf-8") as fh:
                        fh.write(content)
                    os.replace(tmp, self._path)
                except Exception:
                    try:
                        os.unlink(tmp)
                    except OSError:
                        pass
                    raise

        await asyncio.to_thread(_do_write)

    @property
    def path(self) -> Path:
        """The managed file path."""
        return self._path

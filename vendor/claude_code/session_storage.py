"""
session_storage.py — port of src/utils/sessionStorage.ts

JSONL transcript persistence for claude_code sessions.

Each session is stored as a ``.jsonl`` file at:

    ~/.claude/projects/<canonical_project_path>/<session_id>.jsonl

where ``canonical_project_path`` is the project root path with every ``/``
(and ``\\`` on Windows) replaced by ``-`` and the leading ``-`` stripped.

Every line in the file is a JSON-serialised :class:`SessionStorageMessage`.
Writes are batched and flushed asynchronously; callers should await
:meth:`SessionStorage.flush` before process exit to ensure all messages land.
"""

from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Storage message model
# ---------------------------------------------------------------------------


class SessionStorageMessage(BaseModel):
    """One line in a ``.jsonl`` session transcript file."""

    uuid: str
    parent_uuid: str | None = None
    timestamp: datetime
    session_id: str
    # The actual anthropic-format message dict: {"role": ..., "content": ...}
    message: dict[str, Any]
    # Routing type: "user" | "assistant" | "system"
    type: str

    model_config = {"json_encoders": {datetime: lambda dt: dt.isoformat()}}


# ---------------------------------------------------------------------------
# Path helpers
# ---------------------------------------------------------------------------


def _get_claude_home() -> Path:
    """Return the root config directory (``~/.claude`` by default).

    The ``CLAUDE_CONFIG_DIR`` environment variable overrides the default,
    mirroring the TypeScript ``getClaudeConfigHomeDir()`` helper.
    """
    env_dir = os.environ.get("CLAUDE_CONFIG_DIR")
    if env_dir:
        return Path(env_dir)
    return Path.home() / ".claude"


def _canonical_project_path(project_root: str | Path) -> str:
    """Convert an absolute project-root path to a storage-safe directory name.

    Algorithm (mirrors the TypeScript ``sanitizePath`` logic):
    1. Resolve the path and normalise to forward slashes.
    2. Replace every ``/`` with ``-``.
    3. Strip any leading ``-`` characters.

    Examples::

        /home/alice/my-project  →  home-alice-my-project
        C:/Users/Bob/proj       →  C:-Users-Bob-proj
    """
    posix = Path(project_root).resolve().as_posix()
    canonical = posix.replace("/", "-")
    canonical = canonical.lstrip("-")
    return canonical


# ---------------------------------------------------------------------------
# SessionStorage class
# ---------------------------------------------------------------------------


class SessionStorage:
    """Async JSONL transcript store for a single session.

    Usage::

        store = SessionStorage("/path/to/project", "my-session-id")
        await store.append_message(msg)
        ...
        await store.flush()   # call before shutdown
    """

    # Number of pending messages that triggers an immediate flush instead of
    # waiting for the debounce timer.
    _FLUSH_BATCH_SIZE: int = 20
    # Debounce delay in seconds before a scheduled flush fires.
    _FLUSH_DELAY: float = 0.25

    def __init__(self, project_root: str, session_id: str) -> None:
        self._project_root = project_root
        self._session_id = session_id
        self._pending: list[SessionStorageMessage] = []
        self._lock: asyncio.Lock = asyncio.Lock()
        self._flush_task: asyncio.Task[None] | None = None

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    def get_session_path(self) -> Path:
        """Return the ``.jsonl`` file path for this session.

        The directory is ``~/.claude/projects/<canonical>/<session_id>.jsonl``.
        The directory is **not** created here; it is created lazily on first
        :meth:`flush`.
        """
        canonical = _canonical_project_path(self._project_root)
        return _get_claude_home() / "projects" / canonical / f"{self._session_id}.jsonl"

    async def append_message(self, msg: SessionStorageMessage) -> None:
        """Queue *msg* for persistence.

        Immediately flushes if the pending queue reaches :attr:`_FLUSH_BATCH_SIZE`;
        otherwise schedules a debounced flush via asyncio.
        """
        async with self._lock:
            self._pending.append(msg)
            should_flush_now = len(self._pending) >= self._FLUSH_BATCH_SIZE

        if should_flush_now:
            # Cancel any pending debounce and flush immediately.
            if self._flush_task and not self._flush_task.done():
                self._flush_task.cancel()
            await self.flush()
        elif self._flush_task is None or self._flush_task.done():
            # Schedule a debounced flush.
            self._flush_task = asyncio.create_task(self._debounced_flush())

    async def flush(self) -> None:
        """Write all queued messages to the ``.jsonl`` file.

        This is a no-op if there is nothing pending.  Safe to call from any
        coroutine; concurrent callers are serialised by ``_lock``.
        """
        async with self._lock:
            if not self._pending:
                return
            to_write = list(self._pending)
            self._pending.clear()

        path = self.get_session_path()
        await asyncio.to_thread(self._write_lines, path, to_write)

    async def load_session(self, session_id: str) -> list[SessionStorageMessage]:
        """Load all messages for *session_id* from disk.

        Returns an empty list if the file does not exist or cannot be read.
        Malformed JSONL lines are silently skipped.
        """
        canonical = _canonical_project_path(self._project_root)
        path = _get_claude_home() / "projects" / canonical / f"{session_id}.jsonl"

        if not path.exists():
            return []

        raw = await asyncio.to_thread(path.read_text, "utf-8")
        messages: list[SessionStorageMessage] = []
        for line in raw.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                data = json.loads(line)
                messages.append(SessionStorageMessage.model_validate(data))
            except Exception:
                # Skip corrupt or future-format lines.
                continue
        return messages

    async def list_sessions(self, project_root: str) -> list[dict[str, Any]]:
        """List all sessions stored for *project_root*.

        Returns a list of dicts with at least:
        - ``session_id``: str
        - ``path``: str (absolute path to the .jsonl file)
        - ``message_count``: int
        - ``last_updated``: str (ISO-8601 mtime of the file)

        Files that cannot be read are silently omitted.
        """
        canonical = _canonical_project_path(project_root)
        project_dir = _get_claude_home() / "projects" / canonical

        if not project_dir.is_dir():
            return []

        sessions: list[dict[str, Any]] = []
        try:
            entries = await asyncio.to_thread(list, project_dir.glob("*.jsonl"))
        except OSError:
            return []

        for entry in entries:
            try:
                stat = await asyncio.to_thread(entry.stat)
                line_count = await asyncio.to_thread(self._count_lines, entry)
                last_updated = datetime.fromtimestamp(
                    stat.st_mtime, tz=timezone.utc
                ).isoformat()
                sessions.append(
                    {
                        "session_id": entry.stem,
                        "path": str(entry),
                        "message_count": line_count,
                        "last_updated": last_updated,
                    }
                )
            except OSError:
                continue

        sessions.sort(key=lambda s: s["last_updated"], reverse=True)
        return sessions

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    async def _debounced_flush(self) -> None:
        """Wait for the debounce delay then flush."""
        await asyncio.sleep(self._FLUSH_DELAY)
        await self.flush()

    @staticmethod
    def _write_lines(path: Path, messages: list[SessionStorageMessage]) -> None:
        """Synchronous write helper (runs inside :func:`asyncio.to_thread`)."""
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            for msg in messages:
                fh.write(msg.model_dump_json() + "\n")

    @staticmethod
    def _count_lines(path: Path) -> int:
        """Count non-empty lines in *path* (used for message_count metadata)."""
        try:
            count = 0
            with path.open("r", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    if line.strip():
                        count += 1
            return count
        except OSError:
            return 0


__all__ = [
    "SessionStorageMessage",
    "SessionStorage",
]

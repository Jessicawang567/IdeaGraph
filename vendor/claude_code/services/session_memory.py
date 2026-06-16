"""
services/session_memory.py — Port of src/services/SessionMemory/sessionMemory.ts

Per-session memory file maintenance.  A forked subagent runs periodically in
the background to read the current session-memory file and update it with key
facts from the recent conversation.

The memory file lives at::

    ~/.claude/projects/<encoded_project>/<session_id>-session-memory.md

It is written in Markdown and persists across agent restarts so the model can
pick up context from previous sessions when ``~/.claude/memory/`` is injected
into the system prompt.

Update cadence
--------------
:func:`should_update_session_memory` returns ``True`` once every ``interval``
tool-use turns (default 5).  The caller is responsible for calling
:func:`update_session_memory` on that signal.

Background execution
--------------------
:func:`update_session_memory` is designed to be called with
``asyncio.ensure_future()`` so it does not block the main query loop.  Any
exceptions are caught and logged; a failed update is silently skipped.
"""

from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Path helpers
# ---------------------------------------------------------------------------

# Separator used when encoding the project root into a directory name.
# Mirrors the TypeScript implementation which replaces path separators with
# percent-encoded equivalents to produce a valid single-directory-component.
_PATH_SEP_REPLACEMENT: str = "%2F"


def _encode_project_path(project_root: str) -> str:
    """Encode a project root path into a single directory-component string.

    Replaces os.sep (and forward-slashes on all platforms) with
    ``%2F`` so the full path can be used as a directory name under
    ``~/.claude/projects/``.

    Examples
    --------
    ``/home/user/myproject``  → ``%2Fhome%2Fuser%2Fmyproject``
    ``C:\\Users\\me\\proj``   → ``C:%2FUsers%2Fme%2Fproj``
    """
    # Normalise to forward slashes first, then encode
    normalised = project_root.replace(os.sep, "/")
    return normalised.replace("/", _PATH_SEP_REPLACEMENT)


def get_session_memory_path(session_id: str, project_root: str) -> Path:
    """Return the filesystem path for this session's memory file.

    The path mirrors the TypeScript ``getSessionMemoryPath()`` in
    ``permissions/filesystem.ts``::

        ~/.claude/projects/<encoded_project_root>/<session_id>-session-memory.md

    Parameters
    ----------
    session_id:
        The session's unique identifier (UUID).
    project_root:
        Absolute path to the project root directory.

    Returns
    -------
    pathlib.Path
    """
    encoded = _encode_project_path(os.path.abspath(project_root))
    return (
        Path.home()
        / ".claude"
        / "projects"
        / encoded
        / f"{session_id}-session-memory.md"
    )


def should_update_session_memory(turn_count: int, interval: int = 5) -> bool:
    """Return ``True`` every *interval* turns (1-indexed).

    Mirrors the ``toolCallsBetweenUpdates`` cadence check in
    ``sessionMemoryUtils.ts``.

    Parameters
    ----------
    turn_count:
        The number of tool-use turns that have completed in this session.
        Should start at 1 on the first tool call.
    interval:
        How often to update (default: every 5 turns).

    Returns
    -------
    bool
        ``True`` when ``turn_count`` is a positive multiple of ``interval``.

    Examples
    --------
    >>> should_update_session_memory(5)
    True
    >>> should_update_session_memory(6)
    False
    >>> should_update_session_memory(10)
    True
    """
    if interval <= 0 or turn_count <= 0:
        return False
    return turn_count % interval == 0


# ---------------------------------------------------------------------------
# Memory update prompt
# ---------------------------------------------------------------------------

_UPDATE_PROMPT_TEMPLATE: str = """
You are maintaining a session memory file for an AI coding assistant.

Current memory file contents:
--- BEGIN MEMORY ---
{current_memory}
--- END MEMORY ---

Based on the conversation history provided, please update the session memory
file at: {memory_path}

The memory file should contain:
1. A brief summary of the current task or project
2. Key technical decisions that have been made
3. Important file paths, function names, or code patterns discovered
4. Any errors or problems encountered and their solutions
5. Current status and next steps

Guidelines:
- Keep the file concise (under 500 lines)
- Use Markdown formatting
- Update or replace outdated information rather than appending duplicates
- Focus on information that would help the agent continue this work in a
  future session

Use the Edit tool to update the memory file with the latest information.
""".strip()


def _build_memory_update_prompt(current_memory: str, memory_path: str) -> str:
    """Build the forked-agent prompt for a memory update."""
    memory_content = current_memory if current_memory.strip() else "(empty — create initial content)"
    return _UPDATE_PROMPT_TEMPLATE.format(
        current_memory=memory_content,
        memory_path=memory_path,
    )


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------


async def update_session_memory(
    session_id: str,
    project_root: str,
    messages: list[dict],
    model: str,
    abort_signal: asyncio.Event | None = None,
) -> None:
    """Update the per-session memory file in the background.

    Runs a forked subagent that reads the current memory file and rewrites it
    with key facts extracted from the recent conversation.  The forked agent
    is allowed to use the Edit tool only on the specific memory file path so
    that it cannot modify other files.

    The update is fire-and-forget: the caller should wrap this in
    ``asyncio.ensure_future()`` so it does not block the main query loop.
    Any exception is caught and logged silently.

    Parameters
    ----------
    session_id:
        Unique session identifier used to derive the memory file path.
    project_root:
        Absolute path to the project root (used for path encoding).
    messages:
        Current conversation history (in Anthropic API format).  Passed as
        the cache-warming prefix in ``CacheSafeParams``.
    model:
        Model identifier to use for the forked agent.
    abort_signal:
        ``asyncio.Event``; when set the update is skipped / aborted.
    """
    if abort_signal is not None and abort_signal.is_set():
        return

    memory_path = get_session_memory_path(session_id, project_root)

    try:
        # Ensure the parent directory exists with restricted permissions
        memory_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)

        # Read (or initialise) the current memory file
        current_memory: str = ""
        if memory_path.exists():
            try:
                current_memory = memory_path.read_text(encoding="utf-8")
            except OSError as exc:
                logger.warning("Could not read session memory file %s: %s", memory_path, exc)
        else:
            # Create an empty file so the Edit tool can write to it
            try:
                memory_path.touch(mode=0o600)
            except OSError as exc:
                logger.warning("Could not create session memory file %s: %s", memory_path, exc)
                return

    except OSError as exc:
        logger.warning("Could not set up session memory directory: %s", exc)
        return

    # Build the update prompt
    prompt = _build_memory_update_prompt(current_memory, str(memory_path))

    # Create minimal CacheSafeParams — the forked agent shares the parent's
    # message history as the cache prefix but uses an empty tools list since
    # we only give it the Edit tool below.
    from claude_code.forked_agent import CacheSafeParams, run_forked_agent

    # Build a minimal system prompt for the session memory agent
    system_prompt = (
        "You are a helpful assistant that maintains session memory files "
        "for an AI coding assistant.  When asked to update the session "
        "memory file, use the Edit tool to write concise, accurate notes."
    )

    cache_params = CacheSafeParams(
        messages=list(messages),
        system_prompt=system_prompt,
        model=model,
        tools=[],  # tools schemas supplied separately below
    )

    # Provide a restricted Edit-only tool that can only write the memory file
    edit_tool = _make_memory_edit_tool(str(memory_path))

    try:
        await run_forked_agent(
            prompt=prompt,
            cache_params=cache_params,
            tools=[edit_tool] if edit_tool is not None else None,
            max_tokens=4_000,
            abort_signal=abort_signal,
        )
        logger.debug("Session memory updated: %s", memory_path)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.warning("Session memory update failed: %s", exc)


# ---------------------------------------------------------------------------
# Restricted Edit tool for session memory
# ---------------------------------------------------------------------------


def _make_memory_edit_tool(memory_path: str):  # type: ignore[return]
    """Create a Tool instance restricted to editing the memory file only.

    Returns ``None`` when the FileEditTool is not available in the current
    environment (graceful degradation).
    """
    try:
        from claude_code.tool import Tool, ToolResult, ToolUseContext

        class _MemoryEditTool(Tool):
            """Write-only Edit tool scoped to the session memory file."""

            name: str = "Edit"

            def get_description(self) -> str:
                return (
                    "Edit the session memory file. "
                    "Only edits to the designated memory file are permitted."
                )

            def get_input_schema(self) -> dict:
                return {
                    "type": "object",
                    "properties": {
                        "file_path": {
                            "type": "string",
                            "description": "Path to the file to edit",
                        },
                        "old_string": {
                            "type": "string",
                            "description": "Exact string to replace",
                        },
                        "new_string": {
                            "type": "string",
                            "description": "Replacement string",
                        },
                    },
                    "required": ["file_path", "new_string"],
                }

            async def execute(
                self, tool_input: dict, context: ToolUseContext
            ) -> ToolResult:
                file_path: str = tool_input.get("file_path", "")
                if os.path.abspath(file_path) != os.path.abspath(memory_path):
                    return ToolResult.error(
                        f"Permission denied: this tool can only edit {memory_path}"
                    )

                new_string: str = tool_input.get("new_string", "")
                old_string: str | None = tool_input.get("old_string")

                try:
                    path = Path(file_path)
                    if old_string is not None:
                        current = path.read_text(encoding="utf-8")
                        if old_string not in current:
                            return ToolResult.error(
                                "old_string not found in the memory file."
                            )
                        path.write_text(
                            current.replace(old_string, new_string, 1),
                            encoding="utf-8",
                        )
                    else:
                        # Full overwrite when no old_string supplied
                        path.write_text(new_string, encoding="utf-8")
                    return ToolResult(content="Memory file updated successfully.")
                except OSError as exc:
                    return ToolResult.error(f"Failed to write memory file: {exc}")

        return _MemoryEditTool()

    except ImportError:
        return None

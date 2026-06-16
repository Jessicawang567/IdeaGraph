"""
ClaudeCodeClient — the public API entry point.
Port of src/QueryEngine.ts (QueryEngine class).

Usage::

    import asyncio
    from claude_code.client import ClaudeCodeClient
    from claude_code.types import ClientConfig, AssistantTextDelta, TurnComplete

    async def main():
        client = ClaudeCodeClient(ClientConfig(api_key="sk-ant-..."))
        async for event in client.query("Fix the bug in main.py"):
            if isinstance(event, AssistantTextDelta):
                print(event.content, end="", flush=True)
            elif isinstance(event, TurnComplete):
                break

    asyncio.run(main())
"""

from __future__ import annotations

import asyncio
import logging
import os
import uuid
from pathlib import Path
from typing import AsyncIterator, Callable, Any

from claude_code.types import (
    AssistantTextDelta,
    ClientConfig,
    PermissionMode,
    PermissionRule,
    SessionInfo,
    StreamEvent,
    TurnComplete,
)
from claude_code.query import query as run_query, QueryParams, MAX_TURNS
from claude_code.state import init_session_state, get_session_state
from claude_code.query_context import fetch_system_prompt_parts
from claude_code.context import get_system_context, get_user_context
from claude_code.memdir.memdir import load_memory_prompt
from claude_code.permissions.permissions import PermissionContext
from claude_code.permissions.denial_tracking import DenialTracker
from claude_code.permissions.mode import PermissionMode as PermMode
from claude_code.tools.registry import get_tools, assemble_tool_pool
from claude_code.session_storage import SessionStorage
from claude_code.cost_tracker import get_total_cost, get_model_usage
from claude_code.model.model import resolve_model, DEFAULT_MODEL
from claude_code.auth import get_api_key, get_api_key_source, get_auth_type
from claude_code.claudemd import get_combined_claude_md
from claude_code.messages.builders import user_message, text_block
from claude_code.messages.system_init import build_system_init_message
from claude_code.constants.system import DEFAULT_PREFIX, get_cli_sysprompt_prefix

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# ClaudeCodeClient
# ---------------------------------------------------------------------------


class ClaudeCodeClient:
    """Main entry point for the Claude Code Python API.

    The client maintains a persistent conversation history across multiple
    calls to :meth:`query`, enabling multi-turn sessions.  Call :meth:`clear`
    to start a fresh conversation.

    Parameters
    ----------
    config:
        Optional :class:`~claude_code.types.ClientConfig` with API key,
        model choice, permission settings, etc.  When ``None`` the client
        reads credentials from environment variables.

    Examples
    --------
    Simple single-turn usage::

        client = ClaudeCodeClient(ClientConfig(api_key="sk-ant-..."))
        async for event in client.query("What files are in this directory?"):
            if isinstance(event, AssistantTextDelta):
                print(event.content, end="", flush=True)
            elif isinstance(event, TurnComplete):
                break

    Multi-turn session::

        client = ClaudeCodeClient()
        async for event in client.query("Read main.py"):
            ...
        async for event in client.query("Now add a docstring to it"):
            ...
    """

    def __init__(self, config: ClientConfig | None = None) -> None:
        self.config: ClientConfig = config or ClientConfig()
        self._session_id: str = str(uuid.uuid4())
        self._messages: list[dict] = []
        self._session_storage: SessionStorage | None = None
        self._abort_event: asyncio.Event = asyncio.Event()
        # Tracks whether init_session_state() has been called in this context.
        self._state_initialized: bool = False

    # ------------------------------------------------------------------
    # Public query API
    # ------------------------------------------------------------------

    async def query(  # type: ignore[override]
        self,
        prompt: str,
        *,
        session_id: str | None = None,
        model: str | None = None,
        files: list[Path] | None = None,
        permission_mode: PermissionMode | None = None,
        system_prompt: str | None = None,
        max_turns: int | None = None,
    ) -> AsyncIterator[StreamEvent]:
        """Run one user turn, yielding :class:`~claude_code.types.StreamEvent` objects.

        Manages its own message history — call multiple times for a multi-turn
        session.  All assistant replies and tool results are accumulated in
        ``self._messages`` so each subsequent call continues from where the
        previous one left off.

        Parameters
        ----------
        prompt:
            The user's text message for this turn.
        session_id:
            Override the session identifier.  Only needed when resuming a
            specific previously stored session.
        model:
            Override the model for this turn.  Falls back to
            ``config.model`` then :data:`~claude_code.model.model.DEFAULT_MODEL`.
        files:
            Optional list of local file paths to attach as text content.
        permission_mode:
            Override the permission mode for this turn.  Falls back to
            ``config.permission_mode``.
        system_prompt:
            Override the system prompt for this turn.  Falls back to
            ``config.system_prompt``.  When ``None`` the default Claude Code
            system prompt is assembled automatically.
        max_turns:
            Maximum agentic turns before giving up.  Defaults to
            :data:`~claude_code.query.MAX_TURNS`.

        Yields
        ------
        StreamEvent
            A stream of typed events.  Key types:

            - :class:`~claude_code.types.AssistantTextDelta` — incremental text
            - :class:`~claude_code.types.AssistantThinkingDelta` — thinking text
            - :class:`~claude_code.types.ToolCallStarted` — tool execution began
            - :class:`~claude_code.types.ToolCallCompleted` — tool execution finished
            - :class:`~claude_code.types.CompactionStarted` / :class:`~claude_code.types.CompactionCompleted`
            - :class:`~claude_code.types.UsageUpdate` — token counts and cost
            - :class:`~claude_code.types.TurnComplete` — final event; the turn ended
            - :class:`~claude_code.types.StreamError` — an error occurred
        """
        # ------------------------------------------------------------------
        # 1. Session identity
        # ------------------------------------------------------------------
        if session_id:
            self._session_id = session_id

        # ------------------------------------------------------------------
        # 2. Working directory
        # ------------------------------------------------------------------
        if self.config.cwd:
            cwd = str(self.config.cwd.resolve())
        else:
            cwd = str(Path.cwd())

        # ------------------------------------------------------------------
        # 3. Model resolution
        # ------------------------------------------------------------------
        raw_model: str = model or self.config.model or DEFAULT_MODEL
        resolved_model: str = resolve_model(raw_model)

        # ------------------------------------------------------------------
        # 4. Session state (ContextVar for the current asyncio context)
        # ------------------------------------------------------------------
        if not self._state_initialized:
            init_session_state(
                session_id=self._session_id,
                cwd=cwd,
                model=resolved_model,
            )
            self._state_initialized = True
        else:
            # Session already initialised; update mutable fields only.
            try:
                state = get_session_state()
                state.cwd = cwd
                if resolved_model:
                    state.model = resolved_model
            except RuntimeError:
                # ContextVar not set in this context (e.g. a new asyncio task).
                init_session_state(
                    session_id=self._session_id,
                    cwd=cwd,
                    model=resolved_model,
                )

        # ------------------------------------------------------------------
        # 5. API key injection
        # ------------------------------------------------------------------
        api_key: str | None = self.config.api_key or get_api_key()
        if api_key:
            # Force-create a new singleton Anthropic client using the
            # resolved key so query_model() picks it up automatically.
            from claude_code.services.api.client import get_client  # noqa: PLC0415

            get_client(api_key=api_key, force_new=True)

        # ------------------------------------------------------------------
        # 6. System prompt assembly
        # ------------------------------------------------------------------
        effective_system_prompt: str | None = system_prompt or self.config.system_prompt

        # fetch_system_prompt_parts fetches CLAUDE.md + git context concurrently.
        prompt_parts = await fetch_system_prompt_parts(
            cwd=cwd,
            model=resolved_model,
            custom_system_prompt=effective_system_prompt,
        )

        # Determine the base prefix:
        # - When a custom system prompt was supplied, use it as the base.
        # - Otherwise insert the DEFAULT_PREFIX (Claude Code identity).
        api_key_source: str | None = get_api_key_source()
        if prompt_parts.default_system_prompt:
            base_prefix: str = prompt_parts.default_system_prompt
        else:
            base_prefix = get_cli_sysprompt_prefix(
                api_key_source=api_key_source,
                is_agent_sdk=False,
            )

        system_parts: list[str] = [base_prefix]

        if prompt_parts.user_context:
            system_parts.append(prompt_parts.user_context)

        # Memory prompt — loaded from ~/.claude/projects/<slug>/memory/MEMORY.md
        memory: str | None = await load_memory_prompt(cwd)
        if memory:
            system_parts.append(memory)

        # Git context is included when no custom system prompt overrides it.
        if prompt_parts.system_context:
            system_parts.append(prompt_parts.system_context)

        full_system_prompt: str = "\n\n".join(p for p in system_parts if p)

        # ------------------------------------------------------------------
        # 7. Tool selection
        # ------------------------------------------------------------------
        effective_perm_mode: PermissionMode = (
            permission_mode or self.config.permission_mode or PermissionMode.DEFAULT
        )
        tools = get_tools(permission_mode=effective_perm_mode.value)

        # ------------------------------------------------------------------
        # 8. Permission context
        # ------------------------------------------------------------------
        allowed_rules: list = [
            {"tool_name": r.tool_name, "pattern": r.pattern}
            for r in self.config.allowed_tools
        ]
        denied_rules: list = [
            {"tool_name": r.tool_name, "pattern": r.pattern}
            for r in self.config.denied_tools
        ]

        # Map types.PermissionMode → permissions.mode.PermissionMode.
        # Both are str-enums with identical values so the value-based
        # conversion is always safe.
        perm_mode_internal: PermMode = PermMode(effective_perm_mode.value)

        permission_context = PermissionContext(
            mode=perm_mode_internal,
            allowed_rules=allowed_rules,
            denied_rules=denied_rules,
            cwd=cwd,
        )

        # ------------------------------------------------------------------
        # 9. Reset abort event for this turn
        # ------------------------------------------------------------------
        if self._abort_event.is_set():
            self._abort_event = asyncio.Event()

        # ------------------------------------------------------------------
        # 10. Build and append the user message
        # ------------------------------------------------------------------
        if files:
            # Attach requested files as text content blocks.
            content_blocks: list[dict] = [text_block(prompt)]
            for f in files:
                try:
                    file_text = f.read_text(encoding="utf-8", errors="replace")
                    content_blocks.append(
                        text_block(f'<file path="{f}">\n{file_text}\n</file>')
                    )
                except OSError as exc:
                    logger.warning("Could not read attached file %s: %s", f, exc)
            self._messages.append(user_message(content_blocks))
        else:
            self._messages.append(user_message(prompt))

        # ------------------------------------------------------------------
        # 11. Run the agent loop
        #
        # We pass self._messages directly.  The run_query generator writes
        # new assistant turns and tool-result turns back into the same list,
        # so self._messages is automatically up-to-date when each turn ends.
        # ------------------------------------------------------------------
        params = QueryParams(
            messages=self._messages,
            system_prompt=full_system_prompt,
            tools=tools,
            permission_context=permission_context,
            cwd=cwd,
            session_id=self._session_id,
            model=resolved_model,
            abort_signal=self._abort_event,
            max_turns=max_turns if max_turns is not None else MAX_TURNS,
            max_tokens=self.config.max_tokens_per_turn or 16_000,
            ask_user_callback=None,
            on_progress=None,
        )

        async for event in run_query(params):
            yield event

    # ------------------------------------------------------------------
    # Control methods
    # ------------------------------------------------------------------

    async def cancel(self) -> None:
        """Cancel the currently running query.

        The abort event is set; the agent loop checks it between events and
        tool calls and yields a :class:`~claude_code.types.StreamError` before
        returning.
        """
        self._abort_event.set()

    def clear(self) -> None:
        """Clear all conversation history and start a fresh session.

        After calling ``clear()``, the next :meth:`query` call will begin a
        brand-new conversation with no memory of prior turns.
        """
        self._messages = []
        self._session_id = str(uuid.uuid4())
        self._abort_event = asyncio.Event()
        self._state_initialized = False
        self._session_storage = None

    # ------------------------------------------------------------------
    # Introspection
    # ------------------------------------------------------------------

    @property
    def session_id(self) -> str:
        """The current session identifier."""
        return self._session_id

    @property
    def messages(self) -> list[dict]:
        """Read-only view of the current conversation history.

        Returns the live list — do not mutate it directly.
        """
        return self._messages

    def get_total_cost(self) -> float:
        """Return the total accumulated cost in USD for the current process.

        Delegates to :func:`~claude_code.cost_tracker.get_total_cost`.
        """
        return get_total_cost()

    def get_model_usage(self) -> dict:
        """Return per-model token usage statistics.

        Delegates to :func:`~claude_code.cost_tracker.get_model_usage`.
        Returns a ``{model_name: ModelUsage}`` dict.
        """
        return get_model_usage()

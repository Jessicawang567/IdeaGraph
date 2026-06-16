"""
streaming_tool_executor.py — manages tool execution as tools stream in.

Port of src/services/tools/StreamingToolExecutor.ts.

The ``StreamingToolExecutor`` is used by the streaming query path where tool_use
blocks arrive incrementally from the LLM.  As soon as a tool_use block is
complete the executor can start running it without waiting for all tools in the
turn to be collected.

Concurrency rules (identical to TS original):
  - Concurrent-safe tools may run in parallel with other concurrent-safe tools.
  - A non-concurrent tool must run alone (exclusive access).
  - Tools always yield results in the order they were added.

Usage::

    executor = StreamingToolExecutor(tools, context)

    # Called as tool_use blocks finish streaming:
    await executor.add_tool({"id": "...", "name": "...", "input": {...}})

    # Poll for results while streaming:
    async for result in executor.get_completed_results():
        yield result  # ToolExecutionResult

    # After streaming ends, drain remaining:
    remaining = await executor.get_remaining_results()

    # Or simply await everything:
    all_results = await executor.wait_all()

Port notes
----------
The TS original is tightly coupled to React state setters
(setInProgressToolUseIDs, setHasInterruptibleToolInProgress) and produces
Message dicts.  The Python port:
  - Omits those UI-state hooks (not needed in the headless/library context).
  - Returns ToolExecutionResult objects instead of Message dicts.
  - Uses asyncio.Event to wake up get_remaining_results() when a new result
    is available (replaces the JS resolve() pattern in the TS original).
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import AsyncIterator

from ...tool import Tool, ToolUseContext, find_tool_by_name
from .tool_execution import ToolExecutionResult, execute_tool

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Status enum
# ---------------------------------------------------------------------------


class ToolStatus(str, Enum):
    """Lifecycle state of a tracked tool call."""

    QUEUED = "queued"
    EXECUTING = "executing"
    COMPLETED = "completed"
    YIELDED = "yielded"


# ---------------------------------------------------------------------------
# Internal tracked-tool record
# ---------------------------------------------------------------------------


@dataclass
class _TrackedTool:
    """Internal record for a tool call being managed by StreamingToolExecutor."""

    tool_use_id: str
    tool_name: str
    tool_input: dict
    is_concurrency_safe: bool
    status: ToolStatus = ToolStatus.QUEUED
    result: ToolExecutionResult | None = None
    task: asyncio.Task | None = None  # type: ignore[type-arg]


# ---------------------------------------------------------------------------
# StreamingToolExecutor
# ---------------------------------------------------------------------------


class StreamingToolExecutor:
    """Receives tool_use blocks as they stream in and starts execution immediately.

    Concurrent-safe tools are executed in parallel; non-concurrent tools block
    until all currently-executing tools finish, then run exclusively.

    Results are buffered internally and yielded in the order tools were added.

    Port of StreamingToolExecutor in StreamingToolExecutor.ts.
    """

    def __init__(
        self,
        tools: list[Tool],
        context: ToolUseContext,
    ) -> None:
        self._tools = tools
        self._context = context

        # Ordered list of tracked tools — maintains submission order for
        # result yielding.
        self._tracked: list[_TrackedTool] = []

        # Flag for discard() — abandoned streaming attempt.
        self._discarded = False

        # Event signalled whenever a tool transitions to COMPLETED.
        # Used by get_remaining_results() to avoid spinning.
        self._completion_event: asyncio.Event = asyncio.Event()

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    async def add_tool(self, tool_use_block: dict) -> None:
        """Register a tool_use block and start execution if concurrency allows.

        Parameters
        ----------
        tool_use_block:
            ``{"id": str, "name": str, "input": dict}`` — a complete tool_use
            block from the Anthropic streaming API.
        """
        if self._discarded:
            return

        tool_use_id: str = tool_use_block.get("id", "")
        tool_name: str = tool_use_block.get("name", "")
        tool_input: dict = tool_use_block.get("input", {})

        # Determine concurrency safety.
        tool_def = find_tool_by_name(self._tools, tool_name)
        if tool_def is None:
            is_safe = False
        else:
            try:
                is_safe = bool(tool_def.is_concurrency_safe)
            except Exception:  # noqa: BLE001
                is_safe = False

        tracked = _TrackedTool(
            tool_use_id=tool_use_id,
            tool_name=tool_name,
            tool_input=tool_input,
            is_concurrency_safe=is_safe,
        )
        self._tracked.append(tracked)

        await self._process_queue()

    def get_completed_results(self) -> AsyncIterator[ToolExecutionResult]:
        """Yield all completed results that have not yet been returned.

        This is a non-blocking synchronous iteration over the internal list.
        Results are yielded in submission order; iteration stops when an
        executing non-concurrent tool blocks the next in-order result.

        Port of getCompletedResults() in StreamingToolExecutor.ts.
        """
        return self._iter_completed()

    async def _iter_completed(self) -> AsyncIterator[ToolExecutionResult]:  # type: ignore[override]
        """Internal: yield completed-but-not-yet-yielded results in order."""
        if self._discarded:
            return

        for tracked in self._tracked:
            if tracked.status == ToolStatus.YIELDED:
                continue

            if tracked.status == ToolStatus.COMPLETED and tracked.result is not None:
                tracked.status = ToolStatus.YIELDED
                yield tracked.result

            elif tracked.status == ToolStatus.EXECUTING and not tracked.is_concurrency_safe:
                # A non-concurrent tool is still running — stop; results after
                # this point must wait to maintain submission order.
                break

    async def get_remaining_results(self) -> list[ToolExecutionResult]:
        """Wait for all pending tools and collect their results in order.

        Returns a list of results for tools that had not yet been yielded.
        Poll-friendly: uses asyncio.Event to sleep while tools are running.

        Port of getRemainingResults() in StreamingToolExecutor.ts.
        """
        results: list[ToolExecutionResult] = []
        if self._discarded:
            return results

        while self._has_unfinished():
            # Trigger any newly eligible tools.
            await self._process_queue()

            # Collect whatever is done now.
            async for r in self._iter_completed():
                results.append(r)

            if not self._has_executing():
                break

            # Wait for the next completion event.
            self._completion_event.clear()
            if self._has_executing():
                await self._completion_event.wait()

        # Final drain.
        async for r in self._iter_completed():
            results.append(r)

        return results

    async def wait_all(self) -> list[ToolExecutionResult]:
        """Wait for ALL tools (yielded or not) to complete and return everything.

        Includes results that were previously yielded by get_completed_results().
        """
        # Wait for all tasks to finish.
        tasks = [t.task for t in self._tracked if t.task is not None]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

        return [t.result for t in self._tracked if t.result is not None]

    def discard(self) -> None:
        """Abandon all pending and in-progress tools.

        Called when a streaming fallback occurs and the results from this
        attempt should be thrown away.  Running tasks are cancelled.
        """
        self._discarded = True
        for tracked in self._tracked:
            if tracked.task is not None and not tracked.task.done():
                tracked.task.cancel()

    # ------------------------------------------------------------------
    # Concurrency control
    # ------------------------------------------------------------------

    def _can_execute(self, is_safe: bool) -> bool:
        """Return True if a tool with *is_safe* flag can start now.

        Rules (mirror of canExecuteTool() in the TS original):
          - No tools executing → always OK.
          - Some tools executing but ALL are concurrent-safe AND the new tool
            is also concurrent-safe → OK.
          - Otherwise → wait.
        """
        executing = [t for t in self._tracked if t.status == ToolStatus.EXECUTING]
        if not executing:
            return True
        return is_safe and all(t.is_concurrency_safe for t in executing)

    async def _process_queue(self) -> None:
        """Start any queued tools whose concurrency conditions are now met.

        Port of processQueue() in StreamingToolExecutor.ts.
        """
        for tracked in self._tracked:
            if tracked.status != ToolStatus.QUEUED:
                continue
            if self._can_execute(tracked.is_concurrency_safe):
                await self._start_tool(tracked)
            else:
                # If this non-concurrent tool can't start yet, stop — later
                # tools must not leap-frog it (would violate ordering).
                if not tracked.is_concurrency_safe:
                    break

    # ------------------------------------------------------------------
    # Task management
    # ------------------------------------------------------------------

    async def _start_tool(self, tracked: _TrackedTool) -> None:
        """Start executing *tracked* as an asyncio Task."""
        tracked.status = ToolStatus.EXECUTING

        tool_def = find_tool_by_name(self._tools, tracked.tool_name)

        async def _run() -> None:
            try:
                if tool_def is None:
                    from ...tool import ToolResult
                    result = ToolExecutionResult(
                        tool_use_id=tracked.tool_use_id,
                        tool_name=tracked.tool_name,
                        result=ToolResult.error(
                            f"No such tool available: '{tracked.tool_name}'"
                        ),
                        duration_ms=0.0,
                    )
                else:
                    result = await execute_tool(
                        tool_def,
                        tracked.tool_use_id,
                        tracked.tool_input,
                        self._context,
                    )
                tracked.result = result
            except Exception as exc:  # noqa: BLE001
                logger.exception(
                    "Unexpected error running tool '%s'", tracked.tool_name
                )
                from ...tool import ToolResult
                tracked.result = ToolExecutionResult(
                    tool_use_id=tracked.tool_use_id,
                    tool_name=tracked.tool_name,
                    result=ToolResult.error(
                        f"Internal error running tool '{tracked.tool_name}': {exc}"
                    ),
                    duration_ms=0.0,
                    error=exc,
                )
            finally:
                tracked.status = ToolStatus.COMPLETED
                # Wake up any waiter in get_remaining_results().
                self._completion_event.set()
                # Process next batch when done.
                await self._process_queue()

        task: asyncio.Task = asyncio.create_task(_run())  # type: ignore[type-arg]
        tracked.task = task

    # ------------------------------------------------------------------
    # State helpers
    # ------------------------------------------------------------------

    def _has_unfinished(self) -> bool:
        """Return True if any tool has not yet reached YIELDED status."""
        return any(
            t.status not in (ToolStatus.YIELDED,)
            for t in self._tracked
        )

    def _has_executing(self) -> bool:
        """Return True if any tool is currently EXECUTING."""
        return any(t.status == ToolStatus.EXECUTING for t in self._tracked)

    def _has_completed_unyielded(self) -> bool:
        """Return True if any tool is COMPLETED but not yet YIELDED."""
        return any(t.status == ToolStatus.COMPLETED for t in self._tracked)

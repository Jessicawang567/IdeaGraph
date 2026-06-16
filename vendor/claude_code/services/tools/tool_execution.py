"""
tool_execution.py — per-call tool execution wrapper.

Port of src/services/tools/toolExecution.ts (core logic only — analytics,
OTel tracing, and MCP-specific plumbing are omitted).

This module provides a single public coroutine:

    await execute_tool(tool, tool_use_id, tool_input, context)
         -> ToolExecutionResult

It wraps a single tool call with:
  1. Abort-signal pre-check.
  2. JSON-Schema input validation (via tool.validate_input).
  3. Permission checking (via tool.check_permissions).
  4. Execution with optional timeout.
  5. Structured error handling — all exceptions are caught and converted into
     error ToolResults so the conversation can continue.

The result is a ToolExecutionResult dataclass that also carries timing
metadata used by the orchestration layer.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any, AsyncIterator

from ...tool import Tool, ToolResult, ToolUseContext
from ...tool import find_tool_by_name

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

#: Default per-tool timeout in seconds.  Matches the Bash tool default of 2 min.
DEFAULT_TOOL_TIMEOUT_SECS = 120.0

#: Maximum per-tool timeout (10 minutes, same as TS max).
MAX_TOOL_TIMEOUT_SECS = 600.0


# ---------------------------------------------------------------------------
# Result dataclass
# ---------------------------------------------------------------------------


@dataclass
class ToolExecutionResult:
    """Result of a single tool execution.

    Attributes
    ----------
    tool_use_id:
        The ``id`` from the Anthropic API ``tool_use`` block.
    tool_name:
        The tool's primary name.
    result:
        The ToolResult returned by (or synthesised for) the tool.
    duration_ms:
        Wall-clock execution time in milliseconds (permission check + call).
    error:
        The raw exception if the tool raised one, or None on success.
        The ``result`` field will always have ``is_error=True`` when this is set.
    """

    tool_use_id: str
    tool_name: str
    result: ToolResult
    duration_ms: float
    error: Exception | None = None

    def to_api_tool_result_block(self) -> dict[str, Any]:
        """Return an Anthropic API ``tool_result`` content block for this result.

        The block is suitable for inclusion in the ``content`` list of a
        ``user`` message sent back to the API after the model emits tool_use
        blocks.
        """
        content = self.result.content
        # If content is already a list of content blocks, embed it directly.
        # Otherwise wrap the string in a text block.
        if isinstance(content, list):
            content_value: Any = content
        else:
            content_value = str(content)

        return {
            "type": "tool_result",
            "tool_use_id": self.tool_use_id,
            "content": content_value,
            "is_error": self.result.is_error,
        }


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


async def _run_tool(
    tool: Tool,
    tool_input: dict,
    context: ToolUseContext,
) -> ToolResult:
    """Call tool.execute() and normalise the return value.

    Handles the dual API of execute():
      - Plain coroutine returning ToolResult
      - Async generator yielding progress then returning ToolResult
    """
    result = tool.execute(tool_input, context)

    # Detect async generators (tools that yield progress events).
    if hasattr(result, "__aiter__"):
        # It's an async generator.  Consume all items; the last non-None
        # value that is a ToolResult is the final result.
        final: ToolResult | None = None
        async for item in result:  # type: ignore[union-attr]
            if isinstance(item, ToolResult):
                final = item
            elif item is not None and context.on_progress is not None:
                context.on_progress(item)
        if final is None:
            return ToolResult.error(
                f"Tool '{tool.name}' returned an async generator that did not"
                " yield a final ToolResult."
            )
        return final

    # Plain coroutine.
    return await result  # type: ignore[return-value]


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


async def execute_tool(
    tool: Tool,
    tool_use_id: str,
    tool_input: dict,
    context: ToolUseContext,
    *,
    timeout_secs: float = DEFAULT_TOOL_TIMEOUT_SECS,
) -> ToolExecutionResult:
    """Execute a single tool call with permission checking and error handling.

    Parameters
    ----------
    tool:
        The Tool instance to call.
    tool_use_id:
        The ``id`` from the Anthropic API ``tool_use`` block; echoed back in
        the result.
    tool_input:
        The raw input dict from the API (may not have been validated yet).
    context:
        The current ToolUseContext.
    timeout_secs:
        Per-tool wall-clock timeout.  Defaults to DEFAULT_TOOL_TIMEOUT_SECS.
        Capped at MAX_TOOL_TIMEOUT_SECS.

    Returns
    -------
    ToolExecutionResult
        Always returns a result (never raises) — exceptions are captured
        and converted to error ToolResults.
    """
    timeout_secs = min(timeout_secs, MAX_TOOL_TIMEOUT_SECS)
    start_ms = time.monotonic() * 1000.0

    def _make_result(tr: ToolResult, exc: Exception | None = None) -> ToolExecutionResult:
        duration = time.monotonic() * 1000.0 - start_ms
        return ToolExecutionResult(
            tool_use_id=tool_use_id,
            tool_name=tool.name,
            result=tr,
            duration_ms=duration,
            error=exc,
        )

    # ------------------------------------------------------------------
    # 1. Abort-signal pre-check: if already aborted, return immediately.
    # ------------------------------------------------------------------
    if context.abort_signal is not None and context.abort_signal.is_set():
        tr = ToolResult(
            content="Tool execution cancelled: abort signal was set.",
            is_error=True,
            interrupted=True,
        )
        return _make_result(tr)

    # ------------------------------------------------------------------
    # 2. Input validation (JSON Schema).
    # ------------------------------------------------------------------
    valid, err_msg = tool.validate_input(tool_input)
    if not valid:
        tr = ToolResult.error(
            f"InputValidationError for tool '{tool.name}': {err_msg}"
        )
        return _make_result(tr)

    # ------------------------------------------------------------------
    # 3. Permission check.
    # ------------------------------------------------------------------
    try:
        allowed = await tool.check_permissions(tool_input, context.permission_context)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Permission check raised for tool %s", tool.name)
        tr = ToolResult.error(
            f"Permission check failed for tool '{tool.name}': {exc}"
        )
        return _make_result(tr, exc)

    if not allowed:
        tr = ToolResult.error(
            f"Permission denied: tool '{tool.name}' is not allowed in the"
            " current permission context."
        )
        return _make_result(tr)

    # ------------------------------------------------------------------
    # 4. Execute with timeout.
    # ------------------------------------------------------------------
    try:
        tool_result = await asyncio.wait_for(
            _run_tool(tool, tool_input, context),
            timeout=timeout_secs,
        )
        return _make_result(tool_result)

    except asyncio.TimeoutError as exc:
        logger.warning(
            "Tool '%s' timed out after %.1fs", tool.name, timeout_secs
        )
        tr = ToolResult.error(
            f"Tool '{tool.name}' timed out after {timeout_secs:.0f}s."
        )
        return _make_result(tr, exc)

    except asyncio.CancelledError as exc:
        tr = ToolResult(
            content=f"Tool '{tool.name}' was cancelled.",
            is_error=True,
            interrupted=True,
        )
        return _make_result(tr, exc)

    except Exception as exc:  # noqa: BLE001
        logger.exception("Tool '%s' raised an unexpected error", tool.name)
        tr = ToolResult.error(
            f"Error calling tool '{tool.name}': {exc}"
        )
        return _make_result(tr, exc)


def find_and_execute_tool(
    tool_name: str,
    tool_use_id: str,
    tool_input: dict,
    context: ToolUseContext,
    *,
    timeout_secs: float = DEFAULT_TOOL_TIMEOUT_SECS,
) -> "asyncio.coroutine[ToolExecutionResult]":  # type: ignore[type-arg]
    """Convenience wrapper: look up *tool_name* in context.options['tools']
    and then call execute_tool().

    Returns a coroutine (not a ToolExecutionResult directly) so it can be
    awaited or passed to asyncio.gather().

    If the tool is not found, an error ToolExecutionResult is returned
    immediately (but still as a coroutine for API consistency).
    """
    async def _impl() -> ToolExecutionResult:
        tools: list[Tool] = context.options.get("tools", [])
        tool = find_tool_by_name(tools, tool_name)
        if tool is None:
            tr = ToolResult.error(f"No such tool available: '{tool_name}'")
            return ToolExecutionResult(
                tool_use_id=tool_use_id,
                tool_name=tool_name,
                result=tr,
                duration_ms=0.0,
                error=None,
            )
        return await execute_tool(
            tool, tool_use_id, tool_input, context, timeout_secs=timeout_secs
        )

    return _impl()  # type: ignore[return-value]

"""
tool_orchestration.py — batch tool execution with concurrency control.

Port of src/services/tools/toolOrchestration.ts.

Provides:

    async def run_tools(
        tool_calls: list[dict],
        tools: list[Tool],
        context: ToolUseContext,
    ) -> AsyncIterator[dict]:

``run_tools`` is the main entry-point for the query loop.  It receives a
batch of tool_use blocks that the model emitted in a single turn and:

  1. Partitions them into batches where each batch is either:
       (a) a single non-concurrent-safe tool, or
       (b) a run of consecutive concurrent-safe tools.
  2. Runs concurrent-safe batches with asyncio.gather (up to
     MAX_TOOL_USE_CONCURRENCY tasks at once).
  3. Runs non-concurrent tools serially in the order they were received.
  4. Yields each completed ToolExecutionResult as an API-ready
     ``tool_result`` user message dict as soon as it is available.

Port notes
----------
The TS version builds Anthropic message dicts (createUserMessage) and
merges context modifiers.  The Python port yields plain dicts:

    {
        "role": "user",
        "content": [
            {
                "type": "tool_result",
                "tool_use_id": "...",
                "content": "...",
                "is_error": bool,
            }
        ]
    }

A caller that needs richer message metadata (e.g. for logging or context
updates) can consume the ToolExecutionResult objects directly from
``run_tools_raw()``.
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import AsyncIterator

from ...tool import Tool, ToolUseContext, find_tool_by_name
from .tool_execution import ToolExecutionResult, execute_tool

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------


def _get_max_concurrency() -> int:
    """Read CLAUDE_CODE_MAX_TOOL_USE_CONCURRENCY, default 10.

    Mirrors getMaxToolUseConcurrency() in toolOrchestration.ts.
    """
    raw = os.environ.get("CLAUDE_CODE_MAX_TOOL_USE_CONCURRENCY", "")
    try:
        return int(raw)
    except (ValueError, TypeError):
        return 10


# ---------------------------------------------------------------------------
# Partitioning
# ---------------------------------------------------------------------------


def _is_call_concurrency_safe(
    tool_call: dict,
    tools: list[Tool],
) -> bool:
    """Return True if *tool_call* maps to a concurrent-safe Tool."""
    tool = find_tool_by_name(tools, tool_call.get("name", ""))
    if tool is None:
        # Unknown tools are treated as non-concurrent (conservative).
        return False
    try:
        return bool(tool.is_concurrency_safe)
    except Exception:  # noqa: BLE001
        return False


def _partition_tool_calls(
    tool_calls: list[dict],
    tools: list[Tool],
) -> list[tuple[bool, list[dict]]]:
    """Split *tool_calls* into batches of (is_concurrent_safe, [calls]).

    Adjacent concurrent-safe calls are grouped together; non-concurrent calls
    form singleton batches.

    Port of partitionToolCalls() in toolOrchestration.ts.
    """
    batches: list[tuple[bool, list[dict]]] = []
    for call in tool_calls:
        safe = _is_call_concurrency_safe(call, tools)
        if safe and batches and batches[-1][0]:
            # Append to existing concurrent batch.
            batches[-1][1].append(call)
        else:
            batches.append((safe, [call]))
    return batches


# ---------------------------------------------------------------------------
# Execution helpers
# ---------------------------------------------------------------------------


async def _execute_one(
    call: dict,
    tools: list[Tool],
    context: ToolUseContext,
) -> ToolExecutionResult:
    """Find and execute a single tool_call dict."""
    tool_name: str = call.get("name", "")
    tool_use_id: str = call.get("id", "")
    tool_input: dict = call.get("input", {})

    tool = find_tool_by_name(tools, tool_name)

    if tool is None:
        from ...tool import ToolResult
        return ToolExecutionResult(
            tool_use_id=tool_use_id,
            tool_name=tool_name,
            result=ToolResult.error(f"No such tool available: '{tool_name}'"),
            duration_ms=0.0,
        )

    return await execute_tool(tool, tool_use_id, tool_input, context)


async def _run_concurrent_batch(
    calls: list[dict],
    tools: list[Tool],
    context: ToolUseContext,
) -> list[ToolExecutionResult]:
    """Run *calls* concurrently (up to _get_max_concurrency() at a time).

    Results are returned in the same order as *calls*.

    Port of runToolsConcurrently() from toolOrchestration.ts.
    """
    max_concurrent = _get_max_concurrency()
    semaphore = asyncio.Semaphore(max_concurrent)

    async def _guarded(call: dict) -> ToolExecutionResult:
        async with semaphore:
            return await _execute_one(call, tools, context)

    tasks = [asyncio.create_task(_guarded(c)) for c in calls]
    return list(await asyncio.gather(*tasks))


async def _run_serial_batch(
    calls: list[dict],
    tools: list[Tool],
    context: ToolUseContext,
) -> list[ToolExecutionResult]:
    """Run *calls* sequentially in order.

    Port of runToolsSerially() from toolOrchestration.ts.
    """
    results: list[ToolExecutionResult] = []
    for call in calls:
        result = await _execute_one(call, tools, context)
        results.append(result)
    return results


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


async def run_tools_raw(
    tool_calls: list[dict],
    tools: list[Tool],
    context: ToolUseContext,
) -> AsyncIterator[ToolExecutionResult]:
    """Run a batch of tool calls and yield ToolExecutionResult objects.

    Yields results as they complete; concurrent batches may complete in any
    order within the batch (all results are yielded before the next batch
    starts).

    Parameters
    ----------
    tool_calls:
        List of ``{"id": str, "name": str, "input": dict}`` dicts — the
        tool_use blocks from the API response.
    tools:
        The available Tool instances.
    context:
        Current ToolUseContext.

    Yields
    ------
    ToolExecutionResult
        One result per tool call, in the order tool calls were received.
    """
    batches = _partition_tool_calls(tool_calls, tools)

    for is_concurrent, batch in batches:
        if is_concurrent:
            results = await _run_concurrent_batch(batch, tools, context)
        else:
            results = await _run_serial_batch(batch, tools, context)

        for result in results:
            yield result


async def run_tools(
    tool_calls: list[dict],
    tools: list[Tool],
    context: ToolUseContext,
) -> AsyncIterator[dict]:
    """Run a batch of tool calls and yield API-ready user message dicts.

    Each yielded dict has shape::

        {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": "<id>",
                    "content": "<text or list>",
                    "is_error": <bool>,
                }
            ]
        }

    This is the primary interface used by the query loop.

    Port of runTools() from toolOrchestration.ts.
    """
    async for result in run_tools_raw(tool_calls, tools, context):
        block = result.to_api_tool_result_block()
        yield {
            "role": "user",
            "content": [block],
        }

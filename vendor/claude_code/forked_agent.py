"""
forked_agent.py — Port of src/utils/forkedAgent.ts

Background subagent primitive. A forked agent runs an LLM task in an
isolated context that shares the parent's prompt cache by sending an
identical cache-key prefix (system prompt + tools + message history).

The forked agent:
  1. Prepends the parent's full message history to warm the prompt cache.
  2. Runs a full query-response loop (with optional tool execution).
  3. Accumulates token usage back to the parent session.
  4. Returns only the new messages produced during the fork.

Used by: compact, session_memory.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from claude_code.tool import Tool

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data types
# ---------------------------------------------------------------------------


@dataclass
class CacheSafeParams:
    """Parameters that allow a forked agent to share the parent's prompt cache.

    Port of CacheSafeParams from forkedAgent.ts.

    The Anthropic API cache key is composed of: system prompt, tools, model,
    and the messages prefix.  Sending identical values for all four fields
    lets the fork read from the same cached prefix, reducing latency and cost.

    Attributes
    ----------
    messages:
        Parent's full message history in Anthropic API format
        (list of ``{"role": ..., "content": ...}`` dicts).
        Prepended to every fork request as the cache-warming prefix.
    system_prompt:
        Parent's system prompt.  Either a bare string or a list of text-block
        dicts.  Must be identical to the parent's API call to get a cache hit.
    model:
        Full model identifier (e.g. ``"claude-opus-4-7-20251101"``).
    tools:
        Tool schemas (dicts) in Anthropic tool-schema format.  Must match the
        parent's schemas for the cache key to align.
    """

    messages: list[dict]
    system_prompt: str | list[dict]
    model: str
    tools: list[dict] = field(default_factory=list)


@dataclass
class ForkedAgentResult:
    """Result from a forked agent query loop.

    Attributes
    ----------
    text:
        All assistant text content concatenated from the new messages.
    messages:
        New messages produced during the fork (excludes parent context prefix).
        Alternates between assistant turns and user tool-result turns.
    usage:
        Accumulated API usage across all turns as a plain dict with keys:
        ``input_tokens``, ``output_tokens``, ``cache_read_input_tokens``,
        ``cache_creation_input_tokens``.
    cost_usd:
        Estimated cost in USD.  Currently 0.0 (cost tracking is wired through
        the session state ``add_to_total_cost`` path instead).
    """

    text: str
    messages: list[dict]
    usage: dict
    cost_usd: float = 0.0


# ---------------------------------------------------------------------------
# Public helpers
# ---------------------------------------------------------------------------


def create_cache_safe_params(
    messages: list[dict],
    system_prompt: str | list[dict],
    model: str,
    tools: list[dict],
) -> CacheSafeParams:
    """Create a CacheSafeParams snapshot from current session parameters.

    This is a pure snapshot — it copies the references as-is.  Callers are
    responsible for not mutating the underlying lists after passing them here.

    Port of the ``cacheSafeParams`` object construction pattern in compact.ts
    and sessionMemory.ts.
    """
    return CacheSafeParams(
        messages=list(messages),
        system_prompt=system_prompt,
        model=model,
        tools=list(tools),
    )


def extract_text_from_messages(messages: list[dict]) -> str:
    """Extract and join all assistant text content from a message list.

    Walks every message with ``role == "assistant"`` and collects text blocks.
    Multiple assistant turns are joined with a single newline separator.

    Parameters
    ----------
    messages:
        List of API-format message dicts produced by a forked agent loop.

    Returns
    -------
    str
        All text content joined together, or an empty string when no text
        content is found.
    """
    parts: list[str] = []
    for msg in messages:
        if msg.get("role") != "assistant":
            continue
        content = msg.get("content", [])
        if isinstance(content, str):
            if content:
                parts.append(content)
        elif isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get("type") == "text":
                    text = block.get("text", "")
                    if text:
                        parts.append(text)
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Main query loop
# ---------------------------------------------------------------------------


async def run_forked_agent(
    prompt: str,
    cache_params: CacheSafeParams,
    tools: list["Tool"] | None = None,
    max_tokens: int = 8000,
    abort_signal: asyncio.Event | None = None,
    system_prompt_override: str | None = None,
) -> ForkedAgentResult:
    """Run a forked subagent query loop in an isolated context.

    Key behaviours (mirrors runForkedAgent in forkedAgent.ts):

    - Prepends ``cache_params.messages`` as the context prefix so the fork
      shares the parent's prompt cache (same system prompt, tools, model,
      and message prefix → cache hit on every fork).
    - Runs a full multi-turn loop: assistant response → tool execution →
      tool results → next assistant response, until ``stop_reason`` is
      ``"end_turn"`` or the tool list is exhausted.
    - Does NOT write to the parent's session transcript.
    - Accumulates token usage back to the parent session via
      ``state.add_tokens()``.
    - Returns only the *new* messages produced during the fork (the parent
      context prefix is excluded from the result).

    Parameters
    ----------
    prompt:
        The user-turn text that starts the forked conversation.
    cache_params:
        Cache-safe snapshot of the parent's parameters.  Must match the
        parent's API call exactly for the cache to be hit.
    tools:
        Optional list of :class:`~claude_code.tool.Tool` instances that the
        forked agent may call.  When ``None`` the agent can still *request*
        tool calls (using the schemas in ``cache_params.tools``) but they
        will be answered with an error tool_result, keeping the API happy.
    max_tokens:
        Maximum output tokens per turn.
    abort_signal:
        ``asyncio.Event``; when set the loop exits cleanly.
    system_prompt_override:
        When provided, replaces ``cache_params.system_prompt`` for this fork.
        NOTE: overriding the system prompt breaks cache sharing with the
        parent — only use when cache sharing is not required.

    Returns
    -------
    ForkedAgentResult
    """
    from claude_code.services.api.claude import query_model
    from claude_code.services.api.usage import Usage, accumulate_usage, usage_to_dict

    start_time = time.monotonic()

    system_prompt = system_prompt_override if system_prompt_override is not None else cache_params.system_prompt

    # Build a name-indexed map of executable tools for this fork
    tool_map: dict[str, "Tool"] = {}
    if tools:
        for t in tools:
            tool_map[t.name] = t

    # Full conversation for API calls: parent context prefix + new prompt
    # The parent prefix warms the server-side prompt cache.
    messages: list[dict] = list(cache_params.messages) + [
        {"role": "user", "content": prompt}
    ]

    # Only the *new* messages are collected for the result
    output_messages: list[dict] = []

    # Accumulated usage across all turns in this fork
    total_usage = Usage()

    # Hard limit on turns to prevent infinite loops
    max_turns = 20

    for _turn in range(max_turns):
        if abort_signal is not None and abort_signal.is_set():
            logger.debug("Forked agent aborted at turn %d", _turn)
            break

        # --- Stream one API turn ---
        stream: AsyncGenerator[dict, None] = query_model(
            messages=messages,
            system_prompt=system_prompt,
            tools=cache_params.tools,  # parent schemas for cache alignment
            model=cache_params.model,
            max_tokens=max_tokens,
            abort_signal=abort_signal,
        )

        content_blocks, stop_reason, turn_usage_dict = await _collect_response(
            stream, abort_signal=abort_signal
        )

        # Accumulate this turn into the fork total
        total_usage = accumulate_usage(total_usage, turn_usage_dict)

        # Record the assistant turn
        assistant_msg: dict = {"role": "assistant", "content": content_blocks}
        messages.append(assistant_msg)
        output_messages.append(assistant_msg)

        logger.debug(
            "Forked agent turn %d: stop_reason=%s, blocks=%d",
            _turn,
            stop_reason,
            len(content_blocks),
        )

        if stop_reason != "tool_use":
            # Natural end or max_tokens — we're done
            break

        # --- Execute requested tool calls ---
        tool_result_blocks: list[dict] = []

        for block in content_blocks:
            if block.get("type") != "tool_use":
                continue

            call_id: str = block.get("id", f"call_{uuid.uuid4().hex[:8]}")
            tool_name: str = block.get("name", "")
            tool_input: dict = block.get("input") or {}

            result_content, is_error = await _execute_tool(
                call_id, tool_name, tool_input, tool_map, abort_signal
            )
            tool_result_blocks.append(
                _tool_result_block(call_id, result_content, is_error)
            )

        if not tool_result_blocks:
            # stop_reason was tool_use but no tool_use blocks found — stop
            break

        # Build user turn with tool results
        user_tool_msg: dict = {"role": "user", "content": tool_result_blocks}
        messages.append(user_tool_msg)
        output_messages.append(user_tool_msg)

    # --- Propagate usage to the parent session ---
    _propagate_usage_to_session(total_usage)

    duration_ms = (time.monotonic() - start_time) * 1000
    logger.debug(
        "Forked agent finished: %d new messages, %.0fms, "
        "input=%d output=%d cache_read=%d cache_create=%d",
        len(output_messages),
        duration_ms,
        total_usage.input_tokens,
        total_usage.output_tokens,
        total_usage.cache_read_input_tokens,
        total_usage.cache_creation_input_tokens,
    )

    return ForkedAgentResult(
        text=extract_text_from_messages(output_messages),
        messages=output_messages,
        usage=usage_to_dict(total_usage),
    )


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


async def _collect_response(
    stream: AsyncGenerator[dict, None],
    abort_signal: asyncio.Event | None = None,
) -> tuple[list[dict], str | None, dict]:
    """Consume a ``query_model`` stream and return the assistant's full turn.

    Parameters
    ----------
    stream:
        Async generator from :func:`~claude_code.services.api.claude.query_model`.
    abort_signal:
        When set the collection is cancelled immediately.

    Returns
    -------
    (content_blocks, stop_reason, final_usage_dict)
        ``content_blocks`` — ordered list of content blocks (text / tool_use).
        ``stop_reason``    — ``"end_turn"`` | ``"tool_use"`` | ``None``.
        ``final_usage_dict`` — the ``_accumulated_usage`` from the last event.
    """
    blocks: dict[int, dict] = {}
    stop_reason: str | None = None
    final_usage: dict = {}

    async for event in stream:
        if abort_signal is not None and abort_signal.is_set():
            break

        # Every event from query_model carries the running usage total
        if "_accumulated_usage" in event:
            final_usage = event["_accumulated_usage"]

        event_type = event.get("type")

        if event_type == "content_block_start":
            idx: int = event.get("index", 0)
            block: dict = dict(event.get("content_block") or {})
            if block.get("type") == "text":
                block.setdefault("text", "")
            elif block.get("type") == "tool_use":
                # Accumulate JSON fragments here; parse at content_block_stop
                block.setdefault("input", {})
                block["_input_json"] = ""
            blocks[idx] = block

        elif event_type == "content_block_delta":
            idx = event.get("index", 0)
            delta: dict = event.get("delta") or {}
            delta_type: str = delta.get("type", "")

            if idx in blocks:
                if delta_type == "text_delta":
                    blocks[idx]["text"] = (
                        blocks[idx].get("text", "") + delta.get("text", "")
                    )
                elif delta_type == "input_json_delta":
                    blocks[idx]["_input_json"] = (
                        blocks[idx].get("_input_json", "")
                        + delta.get("partial_json", "")
                    )

        elif event_type == "content_block_stop":
            idx = event.get("index", 0)
            if idx in blocks:
                block = blocks[idx]
                # Finalize tool_use: parse the accumulated JSON string
                if block.get("type") == "tool_use":
                    raw_json: str = block.pop("_input_json", "")
                    try:
                        block["input"] = json.loads(raw_json) if raw_json else {}
                    except json.JSONDecodeError:
                        logger.warning(
                            "Failed to parse tool_use input JSON for block %d: %r",
                            idx,
                            raw_json[:200],
                        )
                        block["input"] = {}

        elif event_type == "message_delta":
            delta = event.get("delta") or {}
            sr = delta.get("stop_reason")
            if sr:
                stop_reason = sr

        elif event_type == "message_stop":
            break

    # Return sorted, clean content blocks
    content = [blocks[i] for i in sorted(blocks.keys())]
    return content, stop_reason, final_usage


async def _execute_tool(
    call_id: str,
    tool_name: str,
    tool_input: dict,
    tool_map: dict[str, "Tool"],
    abort_signal: asyncio.Event | None,
) -> tuple[str, bool]:
    """Execute a single tool call and return (result_content, is_error).

    When the tool is not present in ``tool_map``, returns an error string so
    the conversation can continue (the API requires a tool_result for every
    tool_use block).
    """
    tool_instance = tool_map.get(tool_name)
    if tool_instance is None:
        return f"Tool '{tool_name}' is not available in this forked agent.", True

    ctx = _make_forked_tool_context(abort_signal)

    try:
        result = await tool_instance.execute(tool_input, ctx)

        # Handle async generators (progress-emitting tools)
        if hasattr(result, "__aiter__"):
            final_result = None
            async for item in result:
                final_result = item
            result = final_result

        if result is None:
            return "Tool returned no result.", True

        content = result.content
        if isinstance(content, list):
            # Flatten list of content blocks to a string for simplicity
            parts = [
                b.get("text", "") if isinstance(b, dict) else str(b)
                for b in content
            ]
            content = "\n".join(parts)

        return str(content), result.is_error

    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.warning("Tool '%s' raised during forked agent: %s", tool_name, exc)
        return f"Tool error: {exc}", True


def _tool_result_block(call_id: str, content: str, is_error: bool = False) -> dict:
    """Build an Anthropic ``tool_result`` content block."""
    block: dict = {
        "type": "tool_result",
        "tool_use_id": call_id,
        "content": content,
    }
    if is_error:
        block["is_error"] = True
    return block


def _make_forked_tool_context(abort_signal: asyncio.Event | None) -> Any:
    """Create a minimal, isolated ToolUseContext for forked tool execution.

    Uses ``PermissionMode.BYPASS`` so background agents never prompt the user.
    The session_id is a new unique ID to isolate the fork from the parent.
    """
    from claude_code.tool import ToolUseContext
    from claude_code.permissions.permissions import PermissionContext
    from claude_code.permissions.mode import PermissionMode

    cwd: str = "."
    session_id: str = f"fork-{uuid.uuid4().hex[:12]}"

    try:
        from claude_code.state import get_session_state
        state = get_session_state()
        cwd = state.cwd or "."
        session_id = f"fork-{state.session_id[:8]}-{uuid.uuid4().hex[:4]}"
    except RuntimeError:
        pass  # Session state not initialised in tests

    permission_context = PermissionContext(
        mode=PermissionMode.BYPASS,
        cwd=cwd,
    )

    return ToolUseContext(
        session_id=session_id,
        cwd=cwd,
        abort_signal=abort_signal if abort_signal is not None else asyncio.Event(),
        permission_context=permission_context,
    )


def _propagate_usage_to_session(usage: Any) -> None:
    """Add forked agent's token counts to the parent session's running totals.

    Mirrors the usage-propagation pattern in runForkedAgent (TS).
    Silently no-ops when no session state exists (e.g. in tests).
    """
    try:
        from claude_code.state import add_tokens
        add_tokens(
            input=usage.input_tokens,
            output=usage.output_tokens,
            cache_read=usage.cache_read_input_tokens,
            cache_creation=usage.cache_creation_input_tokens,
        )
    except (RuntimeError, AttributeError):
        pass

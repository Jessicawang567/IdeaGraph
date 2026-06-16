"""
Core agent loop.  Port of src/query.ts.

This is an async generator that:
- Takes a message list, system prompt, tools, and a permission function
- Streams from the Anthropic API
- Executes tools concurrently or serially based on isConcurrencySafe
- Yields stream events (text, tool calls, compaction, usage, errors)
- Loops until stop_reason == 'end_turn' with no pending tool calls
- Handles auto-compaction when context is too long
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from typing import AsyncIterator, Callable, Any

from claude_code.types import (
    StreamEvent,
    AssistantTextDelta,
    AssistantThinkingDelta,
    ToolCallStarted,
    ToolCallCompleted,
    CompactionStarted,
    CompactionCompleted,
    UsageUpdate,
    TurnComplete,
    StreamError,
)
from claude_code.tool import Tool, ToolUseContext
from claude_code.permissions.permissions import PermissionContext
from claude_code.services.api.claude import query_model
from claude_code.services.api.with_retry import UserAbortError
from claude_code.services.tools.tool_orchestration import run_tools_raw
from claude_code.services.compact.auto_compact import should_auto_compact
from claude_code.tools.registry import tools_to_api_format
from claude_code.model_cost import calculate_cost_from_usage

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

MAX_TURNS: int = 100
MAX_OUTPUT_TOKENS_RECOVERY_LIMIT: int = 3

# Error substrings that indicate a non-retryable prompt-too-long error.
_PROMPT_TOO_LONG_MARKERS: tuple[str, ...] = (
    "prompt is too long",
    "prompt_too_long",
    "request too large",
    "context_length_exceeded",
    "input too long",
)


# ---------------------------------------------------------------------------
# QueryParams
# ---------------------------------------------------------------------------


@dataclass
class QueryParams:
    """Parameters for a single call to :func:`query`.

    Attributes
    ----------
    messages:
        Conversation history in Anthropic message-param format.
        The generator writes **directly** to this list so the caller's
        reference is updated as turns complete.
    system_prompt:
        Either a bare string or a pre-built list of Anthropic text-block
        dicts.  Pass ``None`` to omit the system parameter.
    tools:
        Tool instances available for this session.
    permission_context:
        Access-control context passed to every tool call.
    cwd:
        Working directory for the session.
    session_id:
        Unique identifier for the session.
    model:
        Full Anthropic model identifier (e.g. ``"claude-sonnet-4-6"``).
    abort_signal:
        ``asyncio.Event`` — when set the loop aborts at the next opportunity.
    max_turns:
        Hard limit on agentic turns.  Defaults to :data:`MAX_TURNS`.
    max_tokens:
        Maximum output tokens per API call.
    ask_user_callback:
        Optional callback invoked when a tool needs human approval.
    on_progress:
        Optional callback for tool progress events.
    """

    messages: list[dict]
    system_prompt: str | list[dict] | None
    tools: list[Tool]
    permission_context: PermissionContext
    cwd: str
    session_id: str
    model: str
    abort_signal: asyncio.Event
    max_turns: int = MAX_TURNS
    max_tokens: int = 16_000
    ask_user_callback: Callable[..., Any] | None = None
    on_progress: Callable[..., Any] | None = None


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _make_usage_update(usage_dict: dict, model: str) -> UsageUpdate:
    """Build a :class:`UsageUpdate` from a raw API usage dict.

    ``usage_dict`` may contain explicit ``None`` values for cache-related
    fields (some Anthropic-compatible proxies emit them that way), so we
    coerce ``None`` → ``0`` rather than passing it through to the typed
    :class:`UsageUpdate` event.
    """
    cost = calculate_cost_from_usage(model, usage_dict)
    return UsageUpdate(
        input_tokens=usage_dict.get("input_tokens") or 0,
        output_tokens=usage_dict.get("output_tokens") or 0,
        cache_read_tokens=usage_dict.get("cache_read_input_tokens") or 0,
        cache_creation_tokens=usage_dict.get("cache_creation_input_tokens") or 0,
        cost_usd=cost,
    )


def _is_prompt_too_long(error_text: str) -> bool:
    """Return True when *error_text* signals a non-retryable token-limit error."""
    lower = error_text.lower()
    return any(marker in lower for marker in _PROMPT_TOO_LONG_MARKERS)


# ---------------------------------------------------------------------------
# Main agent loop
# ---------------------------------------------------------------------------


async def query(params: QueryParams) -> AsyncIterator[StreamEvent]:
    """Main agent loop.  Async generator yielding :class:`~claude_code.types.StreamEvent` objects.

    The generator works **directly** on ``params.messages`` — it appends new
    assistant turns and tool-result turns to that list so the caller's
    reference is updated in real time.

    Loop structure
    --------------
    1. Check abort signal.
    2. Maybe auto-compact the conversation history.
    3. Stream one LLM turn via :func:`~claude_code.services.api.claude.query_model`.
    4. Parse streaming events into content blocks and yield delta events.
    5. Append the assistant message to history.
    6. If no tool calls → yield :class:`TurnComplete` and return.
    7. Execute tools, yield :class:`ToolCallStarted` and :class:`ToolCallCompleted`.
    8. Append tool results as a user message and repeat.
    """
    # Build the ToolUseContext once; it is reused across all turns.
    tool_context = ToolUseContext(
        session_id=params.session_id,
        cwd=params.cwd,
        abort_signal=params.abort_signal,
        permission_context=params.permission_context,
        ask_user_callback=params.ask_user_callback,
        on_progress=params.on_progress,
    )

    # Convert tool instances to Anthropic API dicts once.
    api_tools = tools_to_api_format(params.tools)

    # Work directly on params.messages — mutations are visible to the caller.
    messages = params.messages

    # Running usage from the last completed API call; used by auto-compact.
    last_usage: dict | None = None

    for turn in range(params.max_turns):

        # ------------------------------------------------------------------
        # 1. Abort check
        # ------------------------------------------------------------------
        if params.abort_signal.is_set():
            yield StreamError(error="Aborted by user.", is_retryable=False)
            return

        # ------------------------------------------------------------------
        # 2. Auto-compaction
        # ------------------------------------------------------------------
        if should_auto_compact(messages, last_usage):
            yield CompactionStarted()
            try:
                # Lazy import to avoid circular imports (compact imports state).
                from claude_code.services.compact.compact import compact_messages  # noqa: PLC0415

                compact_result = await compact_messages(
                    messages=messages,
                    system_prompt=params.system_prompt or "",
                    model=params.model,
                    tools=api_tools,
                    cwd=params.cwd,
                    abort_signal=params.abort_signal,
                )
                # Replace the list contents in-place so the caller's reference
                # (e.g. ClaudeCodeClient._messages) sees the compacted history.
                messages.clear()
                messages.extend(compact_result.compacted_messages)
                summary: str = (
                    getattr(compact_result, "summary", "")
                    or "Conversation compacted to reduce context size."
                )
                yield CompactionCompleted(summary=summary)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Auto-compaction failed; continuing with original messages")
                # Still yield CompactionCompleted so the caller's state machine
                # remains consistent.
                yield CompactionCompleted(summary="")

        # ------------------------------------------------------------------
        # 3. Per-turn streaming state
        # ------------------------------------------------------------------

        # current_blocks[index] holds the in-progress content block.
        # Each entry is a plain dict tagged by "type" plus type-specific state:
        #   text      → {"type": "text", "text": str}
        #   tool_use  → {"type": "tool_use", "id": str, "name": str, "_json_buf": str}
        #   thinking  → {"type": "thinking", "thinking": str}
        current_blocks: dict[int, dict] = {}

        # Completed tool_use blocks accumulated during this turn.
        tool_use_blocks: list[dict] = []

        # All completed content blocks (text + tool_use + thinking) for the
        # assistant message we'll append at the end of streaming.
        assistant_content: list[dict] = []

        stop_reason: str = "end_turn"

        # Raw usage counters accumulated during this turn.
        turn_usage: dict = {}

        # ------------------------------------------------------------------
        # 4. Stream from LLM
        # ------------------------------------------------------------------
        try:
            async for event in query_model(
                messages=messages,
                system_prompt=params.system_prompt,
                tools=api_tools,
                model=params.model,
                max_tokens=params.max_tokens,
                abort_signal=params.abort_signal,
            ):
                # Check abort between events.
                if params.abort_signal.is_set():
                    yield StreamError(error="Aborted.", is_retryable=False)
                    return

                event_type: str = event.get("type", "")

                # ---- message_start ----------------------------------------
                if event_type == "message_start":
                    msg_usage = (event.get("message") or {}).get("usage") or {}
                    turn_usage.update(msg_usage)

                # ---- content_block_start -------------------------------------
                elif event_type == "content_block_start":
                    idx: int = event.get("index", 0)
                    cb: dict = event.get("content_block") or {}
                    block_type: str = cb.get("type", "")

                    if block_type == "text":
                        current_blocks[idx] = {"type": "text", "text": ""}
                    elif block_type == "tool_use":
                        current_blocks[idx] = {
                            "type": "tool_use",
                            "id": cb.get("id", ""),
                            "name": cb.get("name", ""),
                            "_json_buf": "",
                        }
                    elif block_type == "thinking":
                        current_blocks[idx] = {"type": "thinking", "thinking": ""}

                # ---- content_block_delta -------------------------------------
                elif event_type == "content_block_delta":
                    idx = event.get("index", 0)
                    delta: dict = event.get("delta") or {}
                    delta_type: str = delta.get("type", "")
                    blk: dict | None = current_blocks.get(idx)

                    if delta_type == "text_delta":
                        text_chunk: str = delta.get("text", "")
                        if blk and blk.get("type") == "text":
                            blk["text"] += text_chunk
                        yield AssistantTextDelta(content=text_chunk)

                    elif delta_type == "input_json_delta":
                        partial_json: str = delta.get("partial_json", "")
                        if blk and blk.get("type") == "tool_use":
                            blk["_json_buf"] += partial_json

                    elif delta_type == "thinking_delta":
                        thinking_chunk: str = delta.get("thinking", "")
                        if blk and blk.get("type") == "thinking":
                            blk["thinking"] += thinking_chunk
                        yield AssistantThinkingDelta(content=thinking_chunk)

                # ---- content_block_stop --------------------------------------
                elif event_type == "content_block_stop":
                    idx = event.get("index", 0)
                    blk = current_blocks.pop(idx, None)
                    if blk is None:
                        continue

                    if blk["type"] == "text":
                        # Only append non-empty text blocks to avoid clutter.
                        if blk["text"]:
                            assistant_content.append(
                                {"type": "text", "text": blk["text"]}
                            )

                    elif blk["type"] == "tool_use":
                        raw_json: str = blk.get("_json_buf", "")
                        truncated = False
                        try:
                            parsed_input: dict = (
                                json.loads(raw_json) if raw_json.strip() else {}
                            )
                        except json.JSONDecodeError:
                            logger.warning(
                                "Failed to parse tool input JSON for tool '%s' "
                                "(likely max_tokens truncation mid-tool_use): %r",
                                blk.get("name"),
                                raw_json[:300],
                            )
                            parsed_input = {}
                            truncated = True

                        tool_block: dict = {
                            "type": "tool_use",
                            "id": blk["id"],
                            "name": blk["name"],
                            "input": parsed_input,
                        }
                        if truncated:
                            # Annotate so the tool-execution stage can short-
                            # circuit with a structured error instead of
                            # invoking the tool with empty/garbage input.
                            # Preserve the truncated buffer for diagnostics.
                            # NOTE: only append a sanitized copy (without
                            # underscore-prefixed internal fields) to
                            # assistant_content, since that goes back to the
                            # API which rejects unknown fields on tool_use.
                            tool_block["_truncated"] = True
                            tool_block["_truncated_buf"] = raw_json[:300]
                            api_block = {
                                "type": "tool_use",
                                "id": blk["id"],
                                "name": blk["name"],
                                "input": parsed_input,
                            }
                            assistant_content.append(api_block)
                        else:
                            assistant_content.append(tool_block)
                        tool_use_blocks.append(tool_block)

                    elif blk["type"] == "thinking":
                        # Thinking blocks appear in the assistant turn content.
                        assistant_content.append(
                            {
                                "type": "thinking",
                                "thinking": blk.get("thinking", ""),
                            }
                        )

                # ---- message_delta -------------------------------------------
                elif event_type == "message_delta":
                    delta = event.get("delta") or {}
                    stop_reason = delta.get("stop_reason") or "end_turn"
                    delta_usage: dict = event.get("usage") or {}
                    if delta_usage:
                        turn_usage.update(delta_usage)

                    # Emit a usage update using the accumulated totals that
                    # query_model attaches to every event.
                    acc: dict = event.get("_accumulated_usage") or {}
                    if acc:
                        yield _make_usage_update(acc, params.model)

                # ---- message_stop --------------------------------------------
                elif event_type == "message_stop":
                    pass  # Streaming complete; fall through to post-processing.

        except asyncio.CancelledError:
            raise
        except UserAbortError:
            # User-initiated cancellation — not an error.  Emit a quiet
            # StreamError so the UI/tester can render it, then return.
            yield StreamError(error="Aborted by user.", is_retryable=False)
            return
        except Exception as exc:
            error_str = str(exc)
            not_retryable = _is_prompt_too_long(error_str)
            logger.exception("Error in query_model on turn %d", turn)
            yield StreamError(error=error_str, is_retryable=not not_retryable)
            return

        # ------------------------------------------------------------------
        # 5. Update accumulated usage for the next turn's compaction check.
        # ------------------------------------------------------------------
        if turn_usage:
            last_usage = turn_usage

        # ------------------------------------------------------------------
        # 6. Append assistant message to history.
        # ------------------------------------------------------------------
        if assistant_content:
            messages.append({"role": "assistant", "content": assistant_content})

        # ------------------------------------------------------------------
        # 7. No tool calls → this turn is complete.
        # ------------------------------------------------------------------
        if not tool_use_blocks:
            final_usage: UsageUpdate | None = (
                _make_usage_update(turn_usage, params.model) if turn_usage else None
            )
            yield TurnComplete(stop_reason=stop_reason, usage=final_usage)
            return

        # ------------------------------------------------------------------
        # 8. Tool execution
        # ------------------------------------------------------------------

        # Partition out tool calls whose input JSON was truncated mid-stream
        # (typically because the assistant turn hit max_tokens before the
        # tool_use block finished). Calling the real tool with empty/garbage
        # input would silently corrupt files (e.g. Write({})) and waste a
        # round-trip. Instead we synthesize a structured is_error tool_result
        # so the model sees a clear, actionable failure and can retry that
        # single tool call alone on the next turn.
        truncated_blocks: list[dict] = [
            tub for tub in tool_use_blocks if tub.get("_truncated")
        ]
        executable_blocks: list[dict] = [
            tub for tub in tool_use_blocks if not tub.get("_truncated")
        ]

        # Yield ToolCallStarted for every pending tool call before execution
        # begins so the caller can show "running X..." UI immediately.
        for tub in tool_use_blocks:
            yield ToolCallStarted(
                tool_use_id=tub["id"],
                tool_name=tub["name"],
                tool_input=tub["input"],
            )

        # Execute tools respecting the concurrency-safe batching logic in
        # run_tools_raw (concurrent-safe tools run in parallel, others serial).
        tool_result_blocks: list[dict] = []
        extra_messages: list[dict] = []

        # Emit synthetic error results for truncated tool calls first.
        for tub in truncated_blocks:
            err_msg = (
                f"Tool call to '{tub['name']}' was truncated mid-stream "
                f"(stop_reason={stop_reason!r}, likely max_tokens hit before "
                f"this tool_use block finished). No tool was executed. "
                f"Truncated input prefix: {tub.get('_truncated_buf', '')!r}. "
                f"Retry this single tool call on its own in the next turn; "
                f"if its input is large (e.g. a big file write), do not batch "
                f"it with other tool calls."
            )
            yield ToolCallCompleted(
                tool_use_id=tub["id"],
                tool_name=tub["name"],
                result=err_msg,
                is_error=True,
            )
            tool_result_blocks.append({
                "type": "tool_result",
                "tool_use_id": tub["id"],
                "content": err_msg,
                "is_error": True,
            })

        if executable_blocks:
            async for exec_result in run_tools_raw(executable_blocks, params.tools, tool_context):
                yield ToolCallCompleted(
                    tool_use_id=exec_result.tool_use_id,
                    tool_name=exec_result.tool_name,
                    result=exec_result.result.content,
                    is_error=exec_result.result.is_error,
                )
                tool_result_blocks.append(exec_result.to_api_tool_result_block())

                # Some tools (e.g. subagent / forked-agent) inject additional
                # assistant+user message pairs via ToolResult.extra_messages.
                if exec_result.result.extra_messages:
                    extra_messages.extend(exec_result.result.extra_messages)

        # Append all tool results as a single user message.
        if tool_result_blocks:
            messages.append({"role": "user", "content": tool_result_blocks})

        # Inject any tool-produced extra messages (e.g. subagent transcripts).
        if extra_messages:
            messages.extend(extra_messages)

        # Loop back for the next turn.

    # ------------------------------------------------------------------
    # Max turns exhausted without reaching end_turn.
    # ------------------------------------------------------------------
    yield StreamError(
        error=(
            f"Maximum turns ({params.max_turns}) exceeded "
            "without completing the task."
        ),
        is_retryable=False,
    )

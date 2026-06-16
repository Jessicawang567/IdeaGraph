"""
services/compact/compact.py — Port of src/services/compact/compact.ts

Compacts a long conversation history into a summary using a forked subagent.
The summary replaces the old message history, freeing up the context window
so the agent can continue without hitting the model's token limit.

Core flow
---------
1. Strip images and large attachments from messages before sending to the
   summariser (they bloat the compaction request without helping the summary).
2. Run a forked subagent with the full history plus the summary prompt.
   The fork shares the parent's prompt cache, so compaction is cheap when
   the cache is warm.
3. Replace the full history with a single compact summary message, optionally
   preserving recent messages that the model still needs for continuity.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field

from claude_code.forked_agent import (
    CacheSafeParams,
    ForkedAgentResult,
    run_forked_agent,
)
from claude_code.tokens import token_count_with_estimation

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Compact summary prompt
# ---------------------------------------------------------------------------

COMPACT_SUMMARY_PROMPT: str = """
You are helping to compact a conversation history to fit within the context window.

Please provide a comprehensive summary of the conversation so far, focusing on:
1. The main task or goal being worked on
2. Key decisions and actions taken
3. Important findings, code changes, or results
4. Current state and what was being worked on when compaction was triggered

This summary will replace the conversation history. Be detailed enough that the
agent can continue effectively from where it left off. Do not include unnecessary
filler text — the summary must be dense and accurate.
""".strip()

# ---------------------------------------------------------------------------
# Result type
# ---------------------------------------------------------------------------


@dataclass
class CompactResult:
    """Result returned by :func:`compact_messages`.

    Attributes
    ----------
    summary:
        The generated plain-text summary of the conversation.
    compacted_messages:
        The new, shorter message list to replace the full history.
        Structure: ``[summary_user_message, ...recent_messages]`` where
        ``recent_messages`` is the tail of the original list preserved for
        continuity.
    tokens_saved:
        Approximate number of tokens freed by the compaction.
    """

    summary: str
    compacted_messages: list[dict]
    tokens_saved: int


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Number of recent messages to preserve after the summary (keeps the latest
# tool interactions visible to the model for continuity).
_RECENT_MESSAGES_TO_KEEP: int = 10

# Approximate character-per-token ratio for the rough savings estimate
_CHARS_PER_TOKEN: int = 4


# ---------------------------------------------------------------------------
# Main compaction function
# ---------------------------------------------------------------------------


async def compact_messages(
    messages: list[dict],
    system_prompt: str | list[dict],
    model: str,
    tools: list[dict],
    cwd: str,
    abort_signal: asyncio.Event | None = None,
) -> CompactResult:
    """Compact a long message history into a summary.

    Process (mirrors compactConversation in compact.ts):

    1. Estimate the current token count.
    2. Strip media blocks (images, documents) from messages before sending
       to the summariser — they inflate the request without improving the
       summary quality and can themselves trigger prompt-too-long errors.
    3. Run a forked subagent with the stripped history plus
       :data:`COMPACT_SUMMARY_PROMPT`.  The fork shares the parent's prompt
       cache prefix for efficiency.
    4. Build a compact replacement history:
       ``[summary_user_message, ...recent_original_messages]``
    5. Return a :class:`CompactResult` with the summary, the new history, and
       an estimate of how many tokens were freed.

    Parameters
    ----------
    messages:
        Full conversation history in Anthropic API format.
    system_prompt:
        Parent's system prompt (passed through to ``CacheSafeParams`` for
        cache sharing).
    model:
        Model identifier (used for API call and cache key).
    tools:
        Tool schemas passed to ``CacheSafeParams`` for cache key alignment.
    cwd:
        Current working directory (informational; not used directly here).
    abort_signal:
        ``asyncio.Event``; when set the compaction is cancelled.

    Returns
    -------
    CompactResult

    Raises
    ------
    ValueError
        When the conversation is too short to compact (fewer than 2 messages)
        or when the forked agent produces no summary text.
    """
    if len(messages) < 2:
        raise ValueError("Not enough messages to compact.")

    pre_compact_tokens: int = token_count_with_estimation(messages)

    # Strip media to keep the compaction request lean
    stripped_messages = _strip_media_from_messages(messages)

    # Cache-safe params: the fork uses the same system prompt, tools, and
    # model as the parent so the API's cache key lines up.
    cache_params = CacheSafeParams(
        messages=stripped_messages,
        system_prompt=system_prompt,
        model=model,
        tools=tools,
    )

    # Run the forked summariser — no tools needed, just text output
    logger.debug(
        "compact_messages: running forked summariser on %d messages (%d tokens)",
        len(messages),
        pre_compact_tokens,
    )

    result: ForkedAgentResult = await run_forked_agent(
        prompt=COMPACT_SUMMARY_PROMPT,
        cache_params=cache_params,
        tools=None,  # summariser produces only text
        max_tokens=8_000,
        abort_signal=abort_signal,
    )

    summary: str = result.text.strip()
    if not summary:
        raise ValueError(
            "Compaction failed: the forked agent produced no summary text."
        )

    logger.debug(
        "compact_messages: summary generated (%d chars)", len(summary)
    )

    # Build the replacement message list:
    #   [summary user message] + [last N original messages for continuity]
    summary_msg: dict = {
        "role": "user",
        "content": (
            "The following is a summary of the conversation so far:\n\n"
            + summary
        ),
    }

    recent_tail = _get_recent_messages(messages, _RECENT_MESSAGES_TO_KEEP)
    compacted_messages: list[dict] = [summary_msg] + recent_tail

    post_compact_tokens: int = token_count_with_estimation(compacted_messages)
    tokens_saved: int = max(0, pre_compact_tokens - post_compact_tokens)

    logger.debug(
        "compact_messages: %d → %d tokens (%d saved)",
        pre_compact_tokens,
        post_compact_tokens,
        tokens_saved,
    )

    return CompactResult(
        summary=summary,
        compacted_messages=compacted_messages,
        tokens_saved=tokens_saved,
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _strip_media_from_messages(messages: list[dict]) -> list[dict]:
    """Remove image and document blocks from user messages.

    Only user messages can contain image or document blocks (assistant messages
    contain text, tool_use, and thinking blocks).  Replaces each media block
    with a text placeholder ``[image]`` or ``[document]`` so the summariser
    still notes that media was shared.

    Mirrors ``stripImagesFromMessages`` in compact.ts.
    """
    result: list[dict] = []
    for message in messages:
        if message.get("role") != "user":
            result.append(message)
            continue

        content = message.get("content")
        if not isinstance(content, list):
            result.append(message)
            continue

        has_media = False
        new_content: list[dict] = []
        for block in content:
            if not isinstance(block, dict):
                new_content.append(block)
                continue

            btype = block.get("type")
            if btype == "image":
                has_media = True
                new_content.append({"type": "text", "text": "[image]"})
            elif btype == "document":
                has_media = True
                new_content.append({"type": "text", "text": "[document]"})
            elif btype == "tool_result" and isinstance(block.get("content"), list):
                # Strip media nested inside tool_result content arrays
                tool_content = block["content"]
                clean_tool_content: list[dict] = []
                tool_has_media = False
                for item in tool_content:
                    if isinstance(item, dict) and item.get("type") == "image":
                        tool_has_media = True
                        clean_tool_content.append({"type": "text", "text": "[image]"})
                    elif isinstance(item, dict) and item.get("type") == "document":
                        tool_has_media = True
                        clean_tool_content.append(
                            {"type": "text", "text": "[document]"}
                        )
                    else:
                        clean_tool_content.append(item)
                if tool_has_media:
                    has_media = True
                    new_content.append({**block, "content": clean_tool_content})
                else:
                    new_content.append(block)
            else:
                new_content.append(block)

        if has_media:
            result.append({**message, "content": new_content})
        else:
            result.append(message)

    return result


def _get_recent_messages(
    messages: list[dict], n: int
) -> list[dict]:
    """Return the last *n* messages, ensuring the slice starts with a user turn.

    Starting with an assistant message would produce an invalid API request
    (the first message must be role=user).  When the tail starts with an
    assistant message we look backwards for the nearest user boundary.
    """
    if n <= 0 or not messages:
        return []

    tail = messages[-n:]
    # Ensure the tail starts with a user-role message
    for i, msg in enumerate(tail):
        if msg.get("role") == "user":
            return tail[i:]
    # No user message found in tail — return empty to be safe
    return []

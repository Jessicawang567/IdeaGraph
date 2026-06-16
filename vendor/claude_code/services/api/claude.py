"""
services/api/claude.py — Port of src/services/api/claude.ts

Main LLM streaming query function.  Translates the caller's high-level
parameters into an Anthropic SDK ``messages.stream()`` call, injects prompt-
caching ``cache_control`` markers, applies per-model beta headers, and yields
raw streaming events as plain dicts.

Key public surface
------------------
query_model(...)       — async generator; yields one dict per SDK event
query_haiku(...)       — convenience wrapper for cheap single-turn queries
build_system_prompt_blocks(...)
add_cache_breakpoints(...)
get_cache_control(...)
"""

from __future__ import annotations

import asyncio
import copy
import logging
import os
from collections.abc import AsyncGenerator
from typing import Any

from claude_code.betas import get_model_betas
from claude_code.services.api.client import get_client
from claude_code.services.api.with_retry import with_retry, UserAbortError
from claude_code.services.api.usage import Usage, accumulate_usage, usage_to_dict

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_DEFAULT_MAX_TOKENS: int = 16_000
_DEFAULT_HAIKU_MAX_TOKENS: int = 1_000


# ---------------------------------------------------------------------------
# Cache-control helpers
# ---------------------------------------------------------------------------

def get_cache_control(ttl: str = "ephemeral") -> dict:
    """
    Return an Anthropic cache_control block.

    For the standard ephemeral tier (5-minute TTL):
        {"type": "ephemeral"}
    For the 1-hour tier (when ENABLE_PROMPT_CACHING_1H=1 and ttl="1h"):
        {"type": "ephemeral", "ttl": "1h"}

    Mirrors getCacheControl in claude.ts.
    """
    # Only add ttl field when explicitly requested AND env opt-in is set.
    if (
        ttl == "1h"
        and os.environ.get("ENABLE_PROMPT_CACHING_1H", "").strip().lower()
        in {"1", "true", "yes"}
    ):
        return {"type": "ephemeral", "ttl": "1h"}
    return {"type": "ephemeral"}


def _is_prompt_caching_enabled() -> bool:
    """Return True unless DISABLE_PROMPT_CACHING env var is set."""
    val = os.environ.get("DISABLE_PROMPT_CACHING", "")
    return val.strip().lower() not in {"1", "true", "yes"}


# ---------------------------------------------------------------------------
# System-prompt helpers
# ---------------------------------------------------------------------------

def build_system_prompt_blocks(
    system_prompt: str | list[dict],
    enable_cache: bool = True,
) -> list[dict]:
    """
    Wrap *system_prompt* in a list of Anthropic text blocks, adding
    ``cache_control`` to the last block so the system prompt is cached.

    Mirrors buildSystemPromptBlocks in claude.ts:
    - A bare string becomes a single ``{"type": "text", "text": ...}`` block.
    - A list of dicts is used as-is; ``cache_control`` is appended to the
      last element (shallow-copied so the original is not mutated).

    When *enable_cache* is False, no ``cache_control`` key is added.
    """
    if isinstance(system_prompt, str):
        block: dict = {"type": "text", "text": system_prompt}
        if enable_cache and _is_prompt_caching_enabled():
            block["cache_control"] = get_cache_control()
        return [block]

    if not system_prompt:
        return []

    blocks = [dict(b) for b in system_prompt]  # shallow copies
    if enable_cache and _is_prompt_caching_enabled() and blocks:
        last = dict(blocks[-1])
        last["cache_control"] = get_cache_control()
        blocks[-1] = last
    return blocks


# ---------------------------------------------------------------------------
# Cache-breakpoint injection
# ---------------------------------------------------------------------------

def add_cache_breakpoints(
    messages: list[dict],
    max_breakpoints: int = 3,
) -> list[dict]:
    """
    Inject ``cache_control`` markers at optimal positions in *messages* for
    prompt caching.

    Strategy (mirrors addCacheBreakpoints in claude.ts):
    - Walk the message list from the end.
    - For each *user* message encountered (up to *max_breakpoints*), add
      ``cache_control`` to the last content block of that message.
    - Stops once *max_breakpoints* markers have been placed.

    Returns a new list; *messages* is not mutated.
    """
    if not _is_prompt_caching_enabled():
        return messages

    result = list(messages)  # top-level copy
    placed = 0

    for i in range(len(result) - 1, -1, -1):
        if placed >= max_breakpoints:
            break
        msg = result[i]
        if msg.get("role") != "user":
            continue

        content = msg.get("content")
        if not content:
            continue

        if isinstance(content, str):
            # Convert bare string to block list so we can attach cache_control
            new_msg = dict(msg)
            new_msg["content"] = [
                {
                    "type": "text",
                    "text": content,
                    "cache_control": get_cache_control(),
                }
            ]
            result[i] = new_msg
            placed += 1
        elif isinstance(content, list) and content:
            # Deep-copy the last block and attach cache_control
            new_content = list(content)
            last_block = dict(new_content[-1])
            last_block["cache_control"] = get_cache_control()
            new_content[-1] = last_block
            new_msg = dict(msg)
            new_msg["content"] = new_content
            result[i] = new_msg
            placed += 1

    return result


# ---------------------------------------------------------------------------
# Event serialisation
# ---------------------------------------------------------------------------

def _event_to_dict(event: Any) -> dict:
    """
    Convert an Anthropic SDK streaming event object to a plain dict.

    The Python SDK returns typed Pydantic-like objects; we normalise them to
    plain dicts so callers do not need to import SDK types.
    """
    if hasattr(event, "model_dump"):
        return event.model_dump()
    if hasattr(event, "__dict__"):
        return {k: v for k, v in vars(event).items() if not k.startswith("_")}
    # Fallback: already a dict (e.g. in tests)
    if isinstance(event, dict):
        return event
    return {"type": str(type(event).__name__), "raw": repr(event)}


# ---------------------------------------------------------------------------
# Main streaming query
# ---------------------------------------------------------------------------

async def query_model(
    messages: list[dict],
    system_prompt: str | list[dict] | None,
    tools: list[dict],
    model: str,
    max_tokens: int = _DEFAULT_MAX_TOKENS,
    temperature: float | None = None,
    betas: list[str] | None = None,
    enable_cache: bool = True,
    metadata: dict | None = None,
    abort_signal: asyncio.Event | None = None,
) -> AsyncGenerator[dict, None]:
    """
    Stream a single model turn and yield each SDK event as a dict.

    Parameters
    ----------
    messages:
        Conversation history in Anthropic message-param format
        (list of ``{"role": ..., "content": ...}`` dicts).
    system_prompt:
        Either a bare string or a pre-built list of text-block dicts.
        Pass ``None`` to omit the system parameter entirely.
    tools:
        Tool definitions in Anthropic tool-schema format.
    model:
        Full model identifier (e.g. ``"claude-opus-4-6"``).
    max_tokens:
        Maximum number of output tokens.
    temperature:
        Sampling temperature.  Omitted from the request when ``None``.
    betas:
        Extra beta headers to merge with the auto-detected per-model list.
    enable_cache:
        When True (default), injects prompt-cache ``cache_control`` blocks
        into the system prompt and message list.
    metadata:
        Arbitrary metadata dict forwarded to the API as ``metadata``.
    abort_signal:
        ``asyncio.Event``; when set the stream is aborted at the next
        opportunity.

    Yields
    ------
    Plain dicts representing each ``BetaRawMessageStreamEvent``.
    Event shapes mirror the Anthropic SDK:
        - ``{"type": "message_start",  "message": {...}}``
        - ``{"type": "content_block_start", "index": N, "content_block": {...}}``
        - ``{"type": "content_block_delta", "index": N, "delta": {...}}``
        - ``{"type": "content_block_stop", "index": N}``
        - ``{"type": "message_delta", "delta": {...}, "usage": {...}}``
        - ``{"type": "message_stop"}``
    """
    # ------------------------------------------------------------------
    # 1. Resolve beta headers
    # ------------------------------------------------------------------
    model_betas: list[str] = get_model_betas(model)
    if betas:
        for b in betas:
            if b not in model_betas:
                model_betas.append(b)

    # ------------------------------------------------------------------
    # 2. Build system-prompt blocks (with cache_control)
    # ------------------------------------------------------------------
    system_blocks: list[dict] | None = None
    if system_prompt is not None:
        system_blocks = build_system_prompt_blocks(system_prompt, enable_cache=enable_cache)

    # ------------------------------------------------------------------
    # 3. Inject cache breakpoints into the message list
    # ------------------------------------------------------------------
    cached_messages = add_cache_breakpoints(messages) if enable_cache else messages

    # ------------------------------------------------------------------
    # 4. Build API call parameters
    # ------------------------------------------------------------------
    client = get_client()

    call_kwargs: dict[str, Any] = {
        "model": model,
        "max_tokens": max_tokens,
        "messages": cached_messages,
        "tools": tools or [],
    }
    if system_blocks is not None:
        call_kwargs["system"] = system_blocks
    if model_betas:
        call_kwargs["betas"] = model_betas
    if metadata is not None:
        call_kwargs["metadata"] = metadata
    if temperature is not None:
        call_kwargs["temperature"] = temperature

    # ------------------------------------------------------------------
    # 5. Choose the correct streaming entry-point
    # ------------------------------------------------------------------
    # The beta messages API is required when beta headers are present so
    # the server honours the extra capabilities.
    use_beta = bool(model_betas)

    usage: Usage = Usage()

    # ------------------------------------------------------------------
    # 6. Factory for with_retry — opens a fresh stream each attempt
    # ------------------------------------------------------------------
    def _make_stream() -> AsyncGenerator[Any, None]:
        if use_beta:
            return _beta_stream(client, call_kwargs)
        return _standard_stream(client, call_kwargs)

    # ------------------------------------------------------------------
    # 7. Stream, process, and yield events
    # ------------------------------------------------------------------
    async for raw_event in with_retry(
        _make_stream,
        abort_signal=abort_signal,
    ):
        if abort_signal is not None and abort_signal.is_set():
            raise UserAbortError()

        event_dict = _event_to_dict(raw_event)

        # Accumulate usage from message_start and message_delta
        event_type = event_dict.get("type")
        if event_type == "message_start":
            msg_usage = (event_dict.get("message") or {}).get("usage") or {}
            usage = accumulate_usage(usage, msg_usage)
        elif event_type == "message_delta":
            delta_usage = event_dict.get("usage") or {}
            usage = accumulate_usage(usage, delta_usage)

        # Attach running usage total to every event so callers can track cost
        event_dict["_accumulated_usage"] = usage_to_dict(usage)

        yield event_dict


# ---------------------------------------------------------------------------
# Internal streaming helpers
# ---------------------------------------------------------------------------

async def _beta_stream(client: Any, kwargs: dict) -> AsyncGenerator[Any, None]:
    """Open a beta messages stream and yield raw events."""
    async with client.beta.messages.stream(**kwargs) as stream:
        async for event in stream:
            yield event


async def _standard_stream(client: Any, kwargs: dict) -> AsyncGenerator[Any, None]:
    """Open a standard messages stream and yield raw events."""
    # Remove the betas key — not valid on the standard messages endpoint.
    kw = {k: v for k, v in kwargs.items() if k != "betas"}
    async with client.messages.stream(**kw) as stream:
        async for event in stream:
            yield event


# ---------------------------------------------------------------------------
# Convenience: single-turn Haiku query
# ---------------------------------------------------------------------------

async def query_haiku(
    prompt: str,
    system: str | None = None,
    max_tokens: int = _DEFAULT_HAIKU_MAX_TOKENS,
) -> str:
    """
    Fire a quick non-streaming single-turn query using the cheapest model.

    Returns the full text response as a string.

    Mirrors the pattern of the TypeScript ``queryHaiku`` helper — uses Haiku
    (or the model configured via ``ANTHROPIC_DEFAULT_HAIKU_MODEL``) to keep
    costs low for lightweight sub-tasks such as title generation or
    classification.
    """
    from claude_code.model.model import get_default_haiku_model

    model = get_default_haiku_model()
    client = get_client()

    # Build params
    params: dict[str, Any] = {
        "model": model,
        "max_tokens": max_tokens,
        "messages": [{"role": "user", "content": prompt}],
    }
    if system is not None:
        params["system"] = system

    betas = get_model_betas(model)
    if betas:
        params["betas"] = betas

    # Non-streaming create for simplicity (Haiku is fast)
    if betas:
        response = await client.beta.messages.create(**params)
    else:
        params_no_betas = {k: v for k, v in params.items() if k != "betas"}
        response = await client.messages.create(**params_no_betas)

    # Extract text content
    text_parts: list[str] = []
    for block in response.content:
        if hasattr(block, "text"):
            text_parts.append(block.text)
        elif isinstance(block, dict) and block.get("type") == "text":
            text_parts.append(block.get("text", ""))
    return "".join(text_parts)

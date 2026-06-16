"""
messages/builders.py — convenience constructors for anthropic SDK message dicts.

These helpers mirror the inline object literals scattered through the TypeScript
source.  All functions return plain Python dicts that can be passed directly to
``client.messages.create(messages=...)`` or wrapped in :class:`.Message`.
"""

from __future__ import annotations

from typing import Any


# ---------------------------------------------------------------------------
# Content-block factories
# ---------------------------------------------------------------------------


def text_block(text: str) -> dict[str, Any]:
    """Return a ``{"type": "text", "text": ...}`` content block."""
    return {"type": "text", "text": text}


def image_block(base64_data: str, media_type: str) -> dict[str, Any]:
    """Return a base64-encoded image content block.

    Args:
        base64_data: Raw base64-encoded image bytes (no ``data:`` prefix).
        media_type:  MIME type, e.g. ``"image/png"`` or ``"image/jpeg"``.
    """
    return {
        "type": "image",
        "source": {
            "type": "base64",
            "media_type": media_type,
            "data": base64_data,
        },
    }


def tool_use_block(id: str, name: str, input: dict[str, Any]) -> dict[str, Any]:
    """Return a ``tool_use`` content block as produced by the assistant."""
    return {
        "type": "tool_use",
        "id": id,
        "name": name,
        "input": input,
    }


def tool_result_block(
    tool_use_id: str,
    content: str | list[dict[str, Any]],
    is_error: bool = False,
) -> dict[str, Any]:
    """Return a ``tool_result`` content block for a user turn.

    Args:
        tool_use_id: The ``id`` of the matched :func:`tool_use_block`.
        content:     Either a plain string or a list of content blocks.
        is_error:    Set ``True`` when the tool raised an error.
    """
    block: dict[str, Any] = {
        "type": "tool_result",
        "tool_use_id": tool_use_id,
        "content": content,
    }
    if is_error:
        block["is_error"] = True
    return block


# ---------------------------------------------------------------------------
# Message-level factories
# ---------------------------------------------------------------------------


def user_message(
    content: str | list[dict[str, Any]],
) -> dict[str, Any]:
    """Build a ``{"role": "user", "content": ...}`` message dict.

    Args:
        content: Either a plain string or a list of content blocks
                 (text, image, tool_result, etc.).
    """
    return {"role": "user", "content": content}


def assistant_message(
    content: str | list[dict[str, Any]],
) -> dict[str, Any]:
    """Build a ``{"role": "assistant", "content": ...}`` message dict."""
    return {"role": "assistant", "content": content}


def tool_result_message(
    tool_use_id: str,
    content: str | list[dict[str, Any]],
    is_error: bool = False,
) -> dict[str, Any]:
    """Build a user-turn message whose sole content is a single tool result.

    This is the standard shape the Anthropic API expects after an assistant
    emits a ``tool_use`` block.
    """
    return user_message([tool_result_block(tool_use_id, content, is_error)])


__all__ = [
    # Content blocks
    "text_block",
    "image_block",
    "tool_use_block",
    "tool_result_block",
    # Messages
    "user_message",
    "assistant_message",
    "tool_result_message",
]

"""
messages/__init__.py — public surface of the claude_code.messages package.

Re-exports the most-used names so callers can write:

    from claude_code.messages import (
        Message,
        user_message, assistant_message, tool_result_message,
        text_block, image_block, tool_use_block, tool_result_block,
        to_sdk_messages, to_internal_messages,
        normalize_assistant_message_for_sdk,
        build_system_init_message,
    )
"""

from __future__ import annotations

from .builders import (
    assistant_message,
    image_block,
    text_block,
    tool_result_block,
    tool_result_message,
    tool_use_block,
    user_message,
)
from .mappers import (
    CompactMetadata,
    Message,
    from_sdk_compact_metadata,
    normalize_assistant_message_for_sdk,
    to_internal_messages,
    to_sdk_compact_metadata,
    to_sdk_messages,
)
from .system_init import build_system_init_message, sdk_compat_tool_name

__all__ = [
    # Core message type
    "Message",
    "CompactMetadata",
    # Mapper functions
    "to_sdk_messages",
    "to_internal_messages",
    "normalize_assistant_message_for_sdk",
    "from_sdk_compact_metadata",
    "to_sdk_compact_metadata",
    # Builder helpers — content blocks
    "text_block",
    "image_block",
    "tool_use_block",
    "tool_result_block",
    # Builder helpers — messages
    "user_message",
    "assistant_message",
    "tool_result_message",
    # System init
    "build_system_init_message",
    "sdk_compat_tool_name",
]

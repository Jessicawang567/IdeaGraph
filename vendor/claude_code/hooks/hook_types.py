"""
Port of src/utils/hooks/hookEvents.ts — hook event type definitions.

Defines the HookEvent enum used throughout the lifecycle system and the
HookHandler type alias.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Awaitable, Callable, Union


class HookEvent(str, Enum):
    """Lifecycle events that can be observed via the hook registry.

    The string values mirror the camelCase names used in the TypeScript
    source (PreToolUse → pre_tool_use) so they can be serialised to JSON
    consistently with the rest of the Python port.
    """

    PRE_TOOL_USE = "pre_tool_use"
    POST_TOOL_USE = "post_tool_use"
    PRE_SAMPLING = "pre_sampling"
    POST_SAMPLING = "post_sampling"
    PERMISSION_REQUEST = "permission_request"
    USER_PROMPT_SUBMIT = "user_prompt_submit"
    SESSION_START = "session_start"
    SESSION_END = "session_end"
    PRE_COMPACT = "pre_compact"
    POST_COMPACT = "post_compact"
    MEMORY_SAVED = "memory_saved"


# A hook handler may be a plain callable or an async callable.
HookHandler = Callable[..., Union[Awaitable[Any], Any]]

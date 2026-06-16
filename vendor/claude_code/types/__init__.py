"""
types/__init__.py — core type definitions for claude_code.

All public types used across the package are defined here so that other
modules have a single import target.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

# ---------------------------------------------------------------------------
# Message content types
# ---------------------------------------------------------------------------


class TextContent(BaseModel):
    type: Literal["text"]
    text: str


class ImageContent(BaseModel):
    type: Literal["image"]
    source: dict[str, Any]  # anthropic SDK format


class ToolUseContent(BaseModel):
    type: Literal["tool_use"]
    id: str
    name: str
    input: dict[str, Any]


class ToolResultContent(BaseModel):
    type: Literal["tool_result"]
    tool_use_id: str
    content: list[TextContent | ImageContent] | str
    is_error: bool = False


# ---------------------------------------------------------------------------
# Message types (mirrors Anthropic SDK roles)
# ---------------------------------------------------------------------------


class UserMessage(BaseModel):
    role: Literal["user"]
    content: list[TextContent | ImageContent | ToolResultContent | ToolUseContent] | str


class AssistantMessage(BaseModel):
    role: Literal["assistant"]
    content: list[TextContent | ToolUseContent] | str


Message = UserMessage | AssistantMessage


# ---------------------------------------------------------------------------
# Stream events yielded by query()
# ---------------------------------------------------------------------------


class AssistantTextDelta(BaseModel):
    type: Literal["assistant_text_delta"] = "assistant_text_delta"
    content: str


class AssistantThinkingDelta(BaseModel):
    type: Literal["assistant_thinking_delta"] = "assistant_thinking_delta"
    content: str


class ToolCallStarted(BaseModel):
    type: Literal["tool_call_started"] = "tool_call_started"
    tool_use_id: str
    tool_name: str
    tool_input: dict[str, Any]


class ToolCallProgress(BaseModel):
    type: Literal["tool_call_progress"] = "tool_call_progress"
    tool_use_id: str
    tool_name: str
    partial: Any


class ToolCallCompleted(BaseModel):
    type: Literal["tool_call_completed"] = "tool_call_completed"
    tool_use_id: str
    tool_name: str
    result: Any
    is_error: bool = False


class CompactionStarted(BaseModel):
    type: Literal["compaction_started"] = "compaction_started"


class CompactionCompleted(BaseModel):
    type: Literal["compaction_completed"] = "compaction_completed"
    summary: str


class UsageUpdate(BaseModel):
    type: Literal["usage_update"] = "usage_update"
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_creation_tokens: int
    cost_usd: float


class TurnComplete(BaseModel):
    type: Literal["turn_complete"] = "turn_complete"
    stop_reason: str
    usage: UsageUpdate | None = None


class StreamError(BaseModel):
    type: Literal["error"] = "error"
    error: str
    is_retryable: bool = False


StreamEvent = (
    AssistantTextDelta
    | AssistantThinkingDelta
    | ToolCallStarted
    | ToolCallProgress
    | ToolCallCompleted
    | CompactionStarted
    | CompactionCompleted
    | UsageUpdate
    | TurnComplete
    | StreamError
)


# ---------------------------------------------------------------------------
# Permission mode and rules
# ---------------------------------------------------------------------------


class PermissionMode(str, Enum):
    DEFAULT = "default"
    AUTO = "auto"
    PLAN = "plan"
    BYPASS = "bypass"


class PermissionRule(BaseModel):
    tool_name: str  # e.g. "Bash", "Read", "*"
    pattern: str | None = None  # e.g. "git *"; None means any invocation


# ---------------------------------------------------------------------------
# Client configuration
# ---------------------------------------------------------------------------


class ClientConfig(BaseModel):
    api_key: str | None = None
    model: str | None = None
    permission_mode: PermissionMode = PermissionMode.DEFAULT
    allowed_tools: list[PermissionRule] = []
    denied_tools: list[PermissionRule] = []
    max_tokens_per_turn: int | None = None
    max_cost_usd: float | None = None
    cwd: Path | None = None
    system_prompt: str | None = None


# ---------------------------------------------------------------------------
# Session info
# ---------------------------------------------------------------------------


class SessionInfo(BaseModel):
    session_id: str
    created_at: datetime
    updated_at: datetime
    message_count: int
    cost_usd: float
    title: str | None = None


# ---------------------------------------------------------------------------
# Public re-exports
# ---------------------------------------------------------------------------

__all__ = [
    # Content
    "TextContent",
    "ImageContent",
    "ToolUseContent",
    "ToolResultContent",
    # Messages
    "UserMessage",
    "AssistantMessage",
    "Message",
    # Stream events
    "AssistantTextDelta",
    "AssistantThinkingDelta",
    "ToolCallStarted",
    "ToolCallProgress",
    "ToolCallCompleted",
    "CompactionStarted",
    "CompactionCompleted",
    "UsageUpdate",
    "TurnComplete",
    "StreamError",
    "StreamEvent",
    # Config & permissions
    "PermissionMode",
    "PermissionRule",
    "ClientConfig",
    # Session
    "SessionInfo",
]

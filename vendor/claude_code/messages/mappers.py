"""
messages/mappers.py — port of src/utils/messages/mappers.ts

Converts between the internal transcript message format (Message dataclass,
carrying uuid/timestamp metadata alongside the anthropic-API dict) and the
plain-dict format expected by the Python ``anthropic`` SDK.

    Internal format  ←→  SDK format
    ─────────────────────────────────────────────────────────────────
    Message(type="user",      message={"role": "user",      "content": ...})
    Message(type="assistant", message={"role": "assistant", "content": ...})

Note: ``claude_code.types.UserMessage`` / ``AssistantMessage`` are
pydantic-validated versions of the API content.  This module's ``Message``
is the *transcript* layer that adds uuid, timestamp, and routing metadata
on top of the raw API dict.  The two types are intentionally separate.
"""

from __future__ import annotations

import json
import uuid as _uuid_mod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


# ---------------------------------------------------------------------------
# Internal transcript message
# ---------------------------------------------------------------------------


def _new_uuid() -> str:
    return str(_uuid_mod.uuid4())


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class CompactMetadata:
    """Metadata attached to a compact-boundary system message."""

    trigger: str
    pre_tokens: int
    preserved_segment: dict[str, str] | None = None


@dataclass
class Message:
    """Internal transcript message — wraps an anthropic-format dict with metadata.

    ``type`` routes the message:
    - ``"user"``      — user turn (or synthetic/meta injections)
    - ``"assistant"`` — assistant response
    - ``"system"``    — session-level housekeeping (compact boundaries, etc.)

    ``message`` is the raw anthropic API dict: ``{"role": ..., "content": ...}``.
    For ``"system"`` messages that have no API role, ``message`` may be an
    empty dict; the human-readable payload lives in ``content`` instead.
    """

    type: str
    message: dict[str, Any]
    uuid: str = field(default_factory=_new_uuid)
    timestamp: str = field(default_factory=_now_iso)
    is_meta: bool = False
    is_visible_in_transcript_only: bool = False
    error: dict[str, Any] | None = None
    # System-message sub-classification
    subtype: str | None = None
    # Human-readable payload for system messages (not sent to API)
    content: str | None = None
    compact_metadata: CompactMetadata | None = None
    # Structured tool-call result (not sent to model; for external SDK consumers)
    tool_use_result: Any = None
    request_id: str | None = None


# ---------------------------------------------------------------------------
# Internal → SDK conversion
# ---------------------------------------------------------------------------


def to_sdk_messages(messages: list[Message]) -> list[dict[str, Any]]:
    """Convert internal transcript messages to Anthropic Python SDK format.

    Filters out system messages (passed separately as ``system=`` to the API)
    and returns a list of ``{"role": ..., "content": ...}`` dicts suitable
    for ``client.messages.create(messages=...)``.

    Assistant messages have their tool-use inputs normalized via
    :func:`normalize_assistant_message_for_sdk`.
    """
    result: list[dict[str, Any]] = []
    for msg in messages:
        if msg.type == "user":
            result.append(msg.message)
        elif msg.type == "assistant":
            result.append(normalize_assistant_message_for_sdk(msg.message))
        # "system" messages are intentionally excluded — callers pass them
        # through the ``system=`` parameter of client.messages.create().
    return result


# ---------------------------------------------------------------------------
# SDK → Internal conversion
# ---------------------------------------------------------------------------


def to_internal_messages(sdk_messages: list[dict[str, Any]]) -> list[Message]:
    """Wrap plain anthropic SDK message dicts in internal :class:`Message` objects.

    Each dict must have a ``"role"`` key of ``"user"`` or ``"assistant"``.
    Any other role is silently ignored.  UUIDs and timestamps are freshly
    generated; callers should supply pre-existing values when resuming a
    saved session (see :mod:`claude_code.session_storage`).
    """
    result: list[Message] = []
    for sdk_msg in sdk_messages:
        role = sdk_msg.get("role", "")
        if role == "user":
            result.append(Message(type="user", message=sdk_msg))
        elif role == "assistant":
            result.append(Message(type="assistant", message=sdk_msg))
        # unknown roles are dropped
    return result


# ---------------------------------------------------------------------------
# Normalization helpers
# ---------------------------------------------------------------------------


def normalize_assistant_message_for_sdk(msg: dict[str, Any]) -> dict[str, Any]:
    """Normalize tool-use block inputs in an assistant message dict.

    The Anthropic API requires ``tool_use`` block inputs to be plain dicts.
    Some serialization paths (e.g. loading from JSONL) may leave the input
    as a JSON string.  This function detects that case and parses it back.

    Returns a new dict; ``msg`` is never mutated.
    """
    content = msg.get("content")
    if not isinstance(content, list):
        return msg

    normalized: list[Any] = []
    changed = False
    for block in content:
        if isinstance(block, dict) and block.get("type") == "tool_use":
            raw_input = block.get("input")
            if isinstance(raw_input, str):
                try:
                    parsed_input: Any = json.loads(raw_input)
                except (json.JSONDecodeError, TypeError):
                    parsed_input = {"raw": raw_input}
                block = {**block, "input": parsed_input}
                changed = True
        normalized.append(block)

    if not changed:
        return msg
    return {**msg, "content": normalized}


# ---------------------------------------------------------------------------
# Compact-metadata converters  (mirrors fromSDKCompactMetadata / toSDKCompactMetadata)
# ---------------------------------------------------------------------------


def from_sdk_compact_metadata(meta: dict[str, Any]) -> CompactMetadata:
    """Convert SDK-style compact metadata (snake_case keys) to internal form."""
    seg = meta.get("preserved_segment")
    return CompactMetadata(
        trigger=meta.get("trigger", ""),
        pre_tokens=int(meta.get("pre_tokens", 0)),
        preserved_segment=(
            {
                "head_uuid": seg["head_uuid"],
                "anchor_uuid": seg["anchor_uuid"],
                "tail_uuid": seg["tail_uuid"],
            }
            if seg
            else None
        ),
    )


def to_sdk_compact_metadata(meta: CompactMetadata) -> dict[str, Any]:
    """Convert internal :class:`CompactMetadata` to SDK wire format."""
    result: dict[str, Any] = {
        "trigger": meta.trigger,
        "pre_tokens": meta.pre_tokens,
    }
    if meta.preserved_segment:
        result["preserved_segment"] = {
            "head_uuid": meta.preserved_segment["head_uuid"],
            "anchor_uuid": meta.preserved_segment["anchor_uuid"],
            "tail_uuid": meta.preserved_segment["tail_uuid"],
        }
    return result


__all__ = [
    "Message",
    "CompactMetadata",
    "to_sdk_messages",
    "to_internal_messages",
    "normalize_assistant_message_for_sdk",
    "from_sdk_compact_metadata",
    "to_sdk_compact_metadata",
]

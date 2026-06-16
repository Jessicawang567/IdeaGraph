"""
errors.py — port of src/utils/errors.ts

All claude_code exceptions live here.
"""

from __future__ import annotations


class ClaudeCodeError(Exception):
    """Base exception for all claude_code errors."""


class AuthError(ClaudeCodeError):
    """Authentication failure (missing or invalid API key)."""


class RateLimitError(ClaudeCodeError):
    """HTTP 429 – rate limit exceeded."""


class OverloadError(ClaudeCodeError):
    """HTTP 529 – API temporarily overloaded."""


class ContextLimitError(ClaudeCodeError):
    """The conversation context is too long for the model."""


class ToolError(ClaudeCodeError):
    """A tool raised an error during execution."""

    def __init__(self, tool_name: str, message: str) -> None:
        super().__init__(message)
        self.tool_name: str = tool_name
        self.message: str = message

    def __repr__(self) -> str:
        return f"ToolError(tool_name={self.tool_name!r}, message={self.message!r})"


class PermissionDeniedError(ClaudeCodeError):
    """A tool invocation was blocked by a permission rule."""

    def __init__(self, tool_name: str, rule: str | None = None) -> None:
        msg = f"Permission denied for tool '{tool_name}'"
        if rule:
            msg += f" (matched rule: {rule!r})"
        super().__init__(msg)
        self.tool_name: str = tool_name
        self.rule: str | None = rule

    def __repr__(self) -> str:
        return f"PermissionDeniedError(tool_name={self.tool_name!r}, rule={self.rule!r})"


class ImageSizeError(ClaudeCodeError):
    """An image exceeds the maximum allowed size."""


class ImageResizeError(ClaudeCodeError):
    """An image could not be resized."""


class ConfigError(ClaudeCodeError):
    """Error reading or writing configuration."""


class SessionError(ClaudeCodeError):
    """Session-level error (e.g. session not found, corrupt state)."""


class MCPError(ClaudeCodeError):
    """An error originating from an MCP server."""

    def __init__(self, server_name: str, message: str) -> None:
        super().__init__(message)
        self.server_name: str = server_name

    def __repr__(self) -> str:
        return f"MCPError(server_name={self.server_name!r}, message={str(self)!r})"


def is_retryable(exc: Exception) -> bool:
    """Return True if *exc* is a transient error that warrants a retry."""
    return isinstance(exc, (RateLimitError, OverloadError))

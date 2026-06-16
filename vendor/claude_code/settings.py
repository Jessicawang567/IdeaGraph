"""Settings cascade management.

Port of src/utils/settings/settings.ts.

Settings are loaded from up to four sources and merged in priority order
(lowest → highest):

    managed settings   (admin / MDM-controlled, platform path)
    user settings      (~/.claude/settings.json)
    project settings   (<cwd>/.claude/settings.json)
    local settings     (<cwd>/.claude/settings.local.json)

Later sources override earlier ones for scalar fields.
Array fields (allowed_tools, denied_tools) are concatenated and
de-duplicated while preserving order (first occurrence wins).
Dict fields (env, mcp_servers, hooks) are deep-merged, with later
sources winning on conflicting leaf values.

A 30-second in-process TTL cache avoids redundant disk I/O.  Call
``invalidate_settings_cache()`` to force an immediate re-read (e.g. after
writing new settings).
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------


class Settings(BaseModel):
    """Raw settings loaded from a single source file."""

    # Environment variables injected into tool subprocesses
    env: dict[str, str] = Field(default_factory=dict)

    # Permission rules — each entry is a dict with at least a "tool" key and
    # optionally a "patterns" list.  Mirrors the TS SettingsJson shape.
    allowed_tools: list[dict[str, Any]] = Field(default_factory=list)
    denied_tools: list[dict[str, Any]] = Field(default_factory=list)

    # MCP server config — dict of server-name → McpServerConfig
    mcp_servers: dict[str, Any] = Field(default_factory=dict)

    # Whether all MCP servers discovered from .mcp.json are auto-enabled
    enable_all_project_mcp_servers: bool = False

    # Active model override (overrides the user's configured default)
    model: str | None = None

    # Permission / execution mode: "default" | "auto" | "plan" | "bypass"
    permission_mode: str | None = None

    # Hook definitions keyed by event name (e.g. "PreToolUse", "PostToolUse")
    hooks: dict[str, Any] = Field(default_factory=dict)

    # Maximum number of agentic turns before requiring user confirmation
    max_turns: int | None = None

    # API key helper command (deprecated in TS; kept for compatibility)
    api_key_helper: str | None = None

    model_config = {"extra": "allow"}


class MergedSettings(BaseModel):
    """The result of merging all settings sources."""

    env: dict[str, str] = Field(default_factory=dict)
    allowed_tools: list[dict[str, Any]] = Field(default_factory=list)
    denied_tools: list[dict[str, Any]] = Field(default_factory=list)
    mcp_servers: dict[str, Any] = Field(default_factory=dict)
    hooks: dict[str, Any] = Field(default_factory=dict)
    model: str | None = None
    permission_mode: str | None = None
    max_turns: int | None = None
    enable_all_project_mcp_servers: bool = False
    api_key_helper: str | None = None


# ---------------------------------------------------------------------------
# Path helpers
# ---------------------------------------------------------------------------


def _get_claude_dir() -> Path:
    """Local copy of config.get_claude_dir() to avoid a circular import."""
    import os

    env_dir = os.environ.get("CLAUDE_CONFIG_DIR")
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    return Path.home() / ".claude"


def get_user_settings_path() -> Path:
    """Return ``~/.claude/settings.json``."""
    return _get_claude_dir() / "settings.json"


def get_project_settings_path(cwd: str) -> Path:
    """Return ``<cwd>/.claude/settings.json``."""
    return Path(cwd) / ".claude" / "settings.json"


def get_local_settings_path(cwd: str) -> Path:
    """Return ``<cwd>/.claude/settings.local.json``."""
    return Path(cwd) / ".claude" / "settings.local.json"


def get_managed_settings_path() -> Path:
    """Return the platform-specific managed (admin/MDM) settings path.

    * macOS : ``/Library/Application Support/ClaudeCode/managed-settings.json``
    * Windows: ``%ProgramData%\\ClaudeCode\\managed-settings.json``
    * Linux  : ``/etc/claude-code/managed-settings.json``
    """
    import os

    if sys.platform == "darwin":
        return Path("/Library/Application Support/ClaudeCode/managed-settings.json")
    if sys.platform == "win32":
        prog_data = os.environ.get("ProgramData", "C:\\ProgramData")
        return Path(prog_data) / "ClaudeCode" / "managed-settings.json"
    return Path("/etc/claude-code/managed-settings.json")


# ---------------------------------------------------------------------------
# Single-source loader
# ---------------------------------------------------------------------------


def load_settings(source: Path) -> Settings:
    """Read *source* from disk and return a ``Settings`` object.

    Returns a default (empty) ``Settings`` if the file does not exist, is
    empty, or cannot be parsed.
    """
    try:
        text = source.read_text(encoding="utf-8").lstrip("\ufeff").strip()
        if not text:
            return Settings()
        raw = json.loads(text)
        if not isinstance(raw, dict):
            return Settings()
        return Settings.model_validate(raw)
    except FileNotFoundError:
        return Settings()
    except (json.JSONDecodeError, Exception):
        # Swallow parse errors gracefully — a bad settings file should not
        # prevent the agent from starting.
        return Settings()


# ---------------------------------------------------------------------------
# Merge helpers
# ---------------------------------------------------------------------------


def _deep_merge_dicts(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge *override* into *base*; override wins on conflicts."""
    result = dict(base)
    for key, val in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(val, dict):
            result[key] = _deep_merge_dicts(result[key], val)
        else:
            result[key] = val
    return result


def _dedup_tool_list(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Remove duplicate dicts from *items*, preserving first-occurrence order."""
    seen: set[str] = set()
    result: list[dict[str, Any]] = []
    for item in items:
        key = json.dumps(item, sort_keys=True)
        if key not in seen:
            seen.add(key)
            result.append(item)
    return result


def merge_settings(*sources: Settings) -> MergedSettings:
    """Merge *sources* in order; later sources win for scalar and dict fields.

    Array fields (``allowed_tools``, ``denied_tools``) are concatenated and
    de-duplicated.  Dict fields (``env``, ``mcp_servers``, ``hooks``) are
    deep-merged.  Scalar fields (``model``, ``permission_mode``, etc.) are
    overwritten by the last non-``None`` value.
    """
    merged = MergedSettings()

    for src in sources:
        # Scalar fields: last non-None value wins
        if src.model is not None:
            merged.model = src.model
        if src.permission_mode is not None:
            merged.permission_mode = src.permission_mode
        if src.max_turns is not None:
            merged.max_turns = src.max_turns
        if src.api_key_helper is not None:
            merged.api_key_helper = src.api_key_helper
        # enable_all_project_mcp_servers: any True in the chain wins
        if src.enable_all_project_mcp_servers:
            merged.enable_all_project_mcp_servers = True

        # Dict fields: deep-merge (later source wins on leaf conflicts)
        if src.env:
            merged.env = {**merged.env, **src.env}
        if src.mcp_servers:
            merged.mcp_servers = _deep_merge_dicts(merged.mcp_servers, src.mcp_servers)
        if src.hooks:
            merged.hooks = _deep_merge_dicts(merged.hooks, src.hooks)

        # Array fields: concat + dedup (first occurrence wins across chain)
        if src.allowed_tools:
            merged.allowed_tools = _dedup_tool_list(
                merged.allowed_tools + src.allowed_tools
            )
        if src.denied_tools:
            merged.denied_tools = _dedup_tool_list(
                merged.denied_tools + src.denied_tools
            )

    return merged


# ---------------------------------------------------------------------------
# 30-second TTL cache
# ---------------------------------------------------------------------------

# (merged_settings, cwd_at_cache_time, monotonic_timestamp)
_settings_cache: tuple[MergedSettings, str, float] | None = None
_SETTINGS_CACHE_TTL_SECS: float = 30.0


def invalidate_settings_cache() -> None:
    """Force ``get_merged_settings()`` to reload from disk on the next call."""
    global _settings_cache
    _settings_cache = None


def get_merged_settings(cwd: str) -> MergedSettings:
    """Load and merge all settings sources for *cwd*.

    Results are cached for ``_SETTINGS_CACHE_TTL_SECS`` seconds.  The cache
    is also keyed by *cwd* so switching directories produces a fresh merge.
    """
    global _settings_cache

    now = time.monotonic()

    if (
        _settings_cache is not None
        and _settings_cache[1] == cwd
        and now - _settings_cache[2] < _SETTINGS_CACHE_TTL_SECS
    ):
        return _settings_cache[0]

    sources = [
        load_settings(get_managed_settings_path()),
        load_settings(get_user_settings_path()),
        load_settings(get_project_settings_path(cwd)),
        load_settings(get_local_settings_path(cwd)),
    ]

    result = merge_settings(*sources)
    _settings_cache = (result, cwd, now)
    return result


def get_settings_for_source(
    source: str,
    cwd: str = ".",
) -> Settings:
    """Return the raw (un-merged) settings for a named source.

    *source* must be one of ``"managed"``, ``"user"``, ``"project"``,
    ``"local"``.  Useful for diagnostics and /status display.
    """
    dispatch: dict[str, Path] = {
        "managed": get_managed_settings_path(),
        "user": get_user_settings_path(),
        "project": get_project_settings_path(cwd),
        "local": get_local_settings_path(cwd),
    }
    path = dispatch.get(source)
    if path is None:
        raise ValueError(
            f"Unknown settings source {source!r}.  "
            "Expected one of: managed, user, project, local."
        )
    return load_settings(path)

"""Config file management for ``~/.claude/config.json``.

Port of src/utils/config.ts.

Design notes
------------
* The global config and all project configs live in a single JSON file
  at ``~/.claude/config.json`` (the TS original uses ``~/.claude.json``; we
  diverge here for a cleaner layout).
* Writes are protected by a ``filelock.FileLock`` to prevent concurrent
  processes from corrupting the file.
* An in-memory cache avoids redundant disk I/O; it is invalidated by
  comparing the file's mtime against the mtime recorded at last read.
  After a write-through we record ``time.time()`` as the cache mtime —
  which overshoots the file's real mtime — so the staleness check treats
  our own write as fresh and skips an immediate re-read.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from filelock import FileLock
from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------


class ProjectConfig(BaseModel):
    """Per-project configuration, stored under GlobalConfig.projects."""

    allowed_tools: list[str] = Field(default_factory=list)
    mcp_context_uris: list[str] = Field(default_factory=list)
    mcp_servers: dict[str, Any] = Field(default_factory=dict)
    denied_tools: list[str] = Field(default_factory=list)
    enable_all_project_mcp_servers: bool = False
    has_trust_dialog_accepted: bool = False
    has_completed_project_onboarding: bool = False
    project_onboarding_seen_count: int = 0
    has_claude_md_external_includes_approved: bool = False
    has_claude_md_external_includes_warning_shown: bool = False

    # Session metrics persisted for display on next startup
    last_session_id: str | None = None
    last_cost: float | None = None
    last_duration: float | None = None
    last_api_duration: float | None = None
    last_total_input_tokens: int | None = None
    last_total_output_tokens: int | None = None
    last_total_cache_creation_input_tokens: int | None = None
    last_total_cache_read_input_tokens: int | None = None
    last_model_usage: dict[str, Any] | None = None
    last_lines_added: int | None = None
    last_lines_removed: int | None = None

    # MCP server approval state
    enabled_mcp_servers: list[str] = Field(default_factory=list)
    disabled_mcp_servers: list[str] = Field(default_factory=list)

    model_config = {"extra": "allow"}


class GlobalConfig(BaseModel):
    """Global user configuration, persisted to ``~/.claude/config.json``.

    Fields not present in the file are populated from Pydantic defaults on
    read, so older config files without new keys work transparently.
    """

    # Auth
    model: str | None = None
    auth_type: str | None = None          # "apiKey" | "claude.ai" | "bedrock" | …
    api_key_source: str | None = None     # where the key came from
    primary_api_key: str | None = None    # stored key (prefer secure_storage for new keys)
    oauth_account: dict[str, Any] | None = None
    custom_api_key_responses: dict[str, list[str]] = Field(
        default_factory=lambda: {"approved": [], "rejected": []}
    )

    # Per-project config map; keys are normalised absolute paths
    projects: dict[str, ProjectConfig] = Field(default_factory=dict)

    # Usage counters
    num_startups: int = 0
    memory_usage_count: int = 0
    prompt_queue_use_count: int = 0

    # UI / UX preferences
    theme: str = "dark"
    verbose: bool = False
    auto_compact_enabled: bool = True
    show_turn_duration: bool = True
    editor_mode: str = "normal"
    diff_tool: str = "auto"
    preferred_notif_channel: str = "auto"
    copy_full_response: bool = False
    respect_gitignore: bool = True

    # Auto-update behaviour
    auto_updates: bool | None = None
    install_method: str | None = None   # "local" | "native" | "global" | "unknown"
    auto_updates_protected_for_native: bool | None = None

    # Onboarding / first-run state
    has_completed_onboarding: bool = False
    last_onboarding_version: str | None = None
    last_release_notes_seen: str | None = None
    first_start_time: str | None = None   # ISO-8601

    # User identity
    user_id: str | None = None

    # Feature toggles
    todo_feature_enabled: bool = True
    show_expanded_todos: bool = False
    file_checkpointing_enabled: bool = True
    terminal_progress_bar_enabled: bool = True
    auto_connect_ide: bool = False
    auto_install_ide_extension: bool = True

    # Notification thresholds
    message_idle_notif_threshold_ms: int = 60000

    # Env vars injected into tool environment
    env: dict[str, str] = Field(default_factory=dict)

    # Tip history — maps tipId → numStartups when last shown
    tips_history: dict[str, int] = Field(default_factory=dict)

    # MCP servers (user-global, merged with project-level)
    mcp_servers: dict[str, Any] = Field(default_factory=dict)

    # Cached experiment / flag values (avoids a network round-trip on startup)
    cached_statsig_gates: dict[str, bool] = Field(default_factory=dict)
    cached_dynamic_configs: dict[str, Any] = Field(default_factory=dict)
    cached_growthbook_features: dict[str, Any] = Field(default_factory=dict)

    # Bypass-permissions mode acceptance
    bypass_permissions_mode_accepted: bool | None = None

    # Migration tracking
    migration_version: int | None = None

    model_config = {"extra": "allow"}


# ---------------------------------------------------------------------------
# Directory / path helpers
# ---------------------------------------------------------------------------


def get_claude_dir() -> Path:
    """Return the Claude config home directory.

    Defaults to ``~/.claude``.  Override with the ``CLAUDE_CONFIG_DIR``
    environment variable (useful for testing or multi-user setups).
    """
    env_dir = os.environ.get("CLAUDE_CONFIG_DIR")
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    return Path.home() / ".claude"


def get_config_path() -> Path:
    """Return the path to the global config JSON file."""
    return get_claude_dir() / "config.json"


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _read_raw_json(path: Path) -> dict[str, Any]:
    """Read JSON from *path*; return ``{}`` on missing file or parse error."""
    try:
        text = path.read_text(encoding="utf-8")
        # Strip a BOM that PowerShell 5 / some editors may add
        text = text.lstrip("\ufeff")
        return json.loads(text)
    except FileNotFoundError:
        return {}
    except json.JSONDecodeError:
        return {}


# ---------------------------------------------------------------------------
# In-memory read cache
# ---------------------------------------------------------------------------

# (config, mtime_float, resolved_path)
_config_cache: tuple[GlobalConfig, float, Path] | None = None


def _invalidate_config_cache() -> None:
    global _config_cache
    _config_cache = None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def read_global_config() -> GlobalConfig:
    """Read and parse ``~/.claude/config.json``.

    The result is cached in memory.  The cache is considered fresh as long as
    the file's mtime has not changed since the last read (or write-through).
    """
    global _config_cache

    path = get_config_path()

    if _config_cache is not None:
        cached_cfg, cached_mtime, cached_path = _config_cache
        if cached_path == path:
            try:
                current_mtime = path.stat().st_mtime
                if current_mtime <= cached_mtime:
                    return cached_cfg
            except FileNotFoundError:
                # File was deleted; return the cached config so callers don't
                # lose state, but clear the mtime so the next write creates it.
                return cached_cfg

    raw = _read_raw_json(path)
    cfg = GlobalConfig.model_validate(raw)

    try:
        mtime = path.stat().st_mtime
    except FileNotFoundError:
        mtime = 0.0

    _config_cache = (cfg, mtime, path)
    return cfg


def write_global_config(config: GlobalConfig) -> None:
    """Atomically write *config* to disk under a file lock.

    Steps:
    1. Acquire an exclusive lock on ``<config_path>.lock``.
    2. Write to a ``.tmp`` sibling, then ``rename()`` over the real file
       (atomic on POSIX; best-effort on Windows).
    3. Set file permissions to 0o600 on POSIX.
    4. Update the in-memory cache (write-through).
    """
    global _config_cache

    path = get_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)

    lock_path = str(path) + ".lock"

    with FileLock(lock_path, timeout=15):
        # Serialise, omitting fields that equal their defaults to keep the
        # file lean (mirrors TS pickBy-defaults filtering).
        data = config.model_dump(
            mode="json",
            exclude_defaults=True,
            exclude_none=False,  # explicit None values are intentional
        )

        tmp_path = path.with_suffix(".json.tmp")
        tmp_path.write_text(
            json.dumps(data, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        tmp_path.replace(path)

        try:
            os.chmod(path, 0o600)
        except (NotImplementedError, AttributeError, OSError):
            pass  # Windows or restricted environment

    # Write-through: record a mtime that overshoots the file's real mtime
    # so the freshness check in read_global_config() skips an immediate re-read.
    _config_cache = (config, time.time(), path)


def get_project_config(project_root: str) -> ProjectConfig:
    """Return the ``ProjectConfig`` for *project_root*, or a fresh default."""
    cfg = read_global_config()
    return cfg.projects.get(project_root, ProjectConfig())


def write_project_config(project_root: str, config: ProjectConfig) -> None:
    """Persist *config* for *project_root* inside the global config.

    Performs a read-modify-write under the global file lock so concurrent
    updates to other project keys are not lost.
    """
    path = get_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = str(path) + ".lock"

    with FileLock(lock_path, timeout=15):
        # Re-read under the lock to pick up any concurrent changes
        current = GlobalConfig.model_validate(_read_raw_json(path))
        updated_projects = {**current.projects, project_root: config}
        updated = current.model_copy(update={"projects": updated_projects})

        data = updated.model_dump(mode="json", exclude_defaults=True)
        tmp_path = path.with_suffix(".json.tmp")
        tmp_path.write_text(
            json.dumps(data, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        tmp_path.replace(path)

        try:
            os.chmod(path, 0o600)
        except (NotImplementedError, AttributeError, OSError):
            pass

    global _config_cache
    _config_cache = (updated, time.time(), path)


def save_global_config(updater: Any) -> None:
    """Read-modify-write helper that applies *updater* under the file lock.

    ``updater`` receives the current ``GlobalConfig`` and must return the
    modified config (or the same object if nothing changed).

    Example::

        save_global_config(lambda cfg: cfg.model_copy(
            update={"num_startups": cfg.num_startups + 1}
        ))
    """
    path = get_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = str(path) + ".lock"

    with FileLock(lock_path, timeout=15):
        current = GlobalConfig.model_validate(_read_raw_json(path))
        updated = updater(current)

        # Skip the write if the caller returned the same object unchanged
        if updated is current:
            return

        data = updated.model_dump(mode="json", exclude_defaults=True)
        tmp_path = path.with_suffix(".json.tmp")
        tmp_path.write_text(
            json.dumps(data, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        tmp_path.replace(path)

        try:
            os.chmod(path, 0o600)
        except (NotImplementedError, AttributeError, OSError):
            pass

    global _config_cache
    _config_cache = (updated, time.time(), path)

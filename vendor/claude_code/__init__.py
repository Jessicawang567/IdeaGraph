"""
claude_code — Python port of Claude Code's agent core.

Usage:
    from claude_code import ClaudeCodeClient
    from claude_code.types import AssistantTextDelta, TurnComplete, ClientConfig

    client = ClaudeCodeClient(ClientConfig(api_key="sk-ant-..."))

    async for event in client.query("Fix the bug in main.py"):
        if isinstance(event, AssistantTextDelta):
            print(event.content, end="", flush=True)
        elif isinstance(event, TurnComplete):
            break

Submodules
----------
client          ClaudeCodeClient — the main entry point.
types           Public type definitions (events, config, permissions).
input.process   process_user_input() — pre-processes raw user text.
commands        Slash command prompt templates.
state           Global session state singleton (ContextVar-based).
config          Config file management (~/.claude/config.json).
settings        Settings cascade management (managed/user/project/local).
secure_storage  OS keychain / plaintext credential storage.
"""

from __future__ import annotations

import warnings as _warnings

# The ``anthropic`` SDK declares ``BetaMessage.content`` as a union that does
# not list every concrete block subclass it ships at runtime (notably the
# parameterised ``ParsedBetaTextBlock[TypeVar]`` for non-parametrised parsed
# blocks).  pydantic v2 then emits a ``PydanticSerializationUnexpectedValue``
# ``UserWarning`` from ``pydantic.main`` every time the SDK serialises one of
# those blocks (which happens internally on every stream turn).  The data is
# still correct — it's an SDK-side type-annotation mismatch.  Silence just
# that one warning so it doesn't drown out the tester output; unrelated
# pydantic warnings remain visible.
_warnings.filterwarnings(
    "ignore",
    message=r"Pydantic serializer warnings:",
    category=UserWarning,
    module=r"pydantic\.main",
)

__version__ = "0.1.0"

# Public agent API — client module is written separately.
try:
    from claude_code.client import ClaudeCodeClient
except ImportError:  # client not yet present in this environment
    ClaudeCodeClient = None  # type: ignore[assignment,misc]

from claude_code.types import (
    AssistantTextDelta,
    AssistantThinkingDelta,
    ClientConfig,
    CompactionCompleted,
    CompactionStarted,
    PermissionMode,
    PermissionRule,
    SessionInfo,
    StreamError,
    StreamEvent,
    ToolCallCompleted,
    ToolCallStarted,
    TurnComplete,
    UsageUpdate,
)

from .config import (
    GlobalConfig,
    ProjectConfig,
    get_claude_dir,
    get_config_path,
    get_project_config,
    read_global_config,
    save_global_config,
    write_global_config,
    write_project_config,
)
from .secure_storage import (
    delete_api_key,
    delete_oauth_token,
    delete_secret,
    get_storage_backend_name,
    retrieve_api_key,
    retrieve_oauth_token,
    retrieve_secret,
    store_api_key,
    store_oauth_token,
    store_secret,
)
from .settings import (
    MergedSettings,
    Settings,
    get_local_settings_path,
    get_managed_settings_path,
    get_merged_settings,
    get_project_settings_path,
    get_settings_for_source,
    get_user_settings_path,
    invalidate_settings_cache,
    load_settings,
    merge_settings,
)
from .state import (
    SessionState,
    add_to_total_cost,
    add_to_total_lines_changed,
    add_tokens,
    clear_beta_header_latches,
    get_abort_controller,
    get_beta_header_latch,
    get_cwd,
    get_feature_flags,
    get_has_unknown_model_cost,
    get_hooks,
    get_is_auto_mode,
    get_is_plan_mode,
    get_model,
    get_model_usage,
    get_oauth_token,
    get_original_cwd,
    get_project_root,
    get_session_id,
    get_session_start_time,
    get_session_state,
    get_total_cache_creation_tokens,
    get_total_cache_read_tokens,
    get_total_cost_usd,
    get_total_duration_ms,
    get_total_input_tokens,
    get_total_lines_added,
    get_total_lines_removed,
    get_total_output_tokens,
    get_turn_count,
    increment_turn_count,
    init_session_state,
    latch_beta_header,
    reset_cost_state,
    set_abort_controller,
    set_beta_header_latch,
    set_cwd,
    set_feature_flags,
    set_has_unknown_model_cost,
    set_hooks,
    set_is_auto_mode,
    set_is_plan_mode,
    set_model,
    set_oauth_token,
    set_original_cwd,
    set_project_root,
    set_session_id,
    set_session_state,
    set_turn_count,
    update_model_usage,
)

__all__ = [
    "__version__",
    # Public agent API
    "ClaudeCodeClient",
    "ClientConfig",
    "PermissionMode",
    "PermissionRule",
    "SessionInfo",
    "AssistantTextDelta",
    "AssistantThinkingDelta",
    "ToolCallStarted",
    "ToolCallCompleted",
    "CompactionStarted",
    "CompactionCompleted",
    "UsageUpdate",
    "TurnComplete",
    "StreamError",
    "StreamEvent",
    # state
    "SessionState",
    "init_session_state",
    "get_session_state",
    "set_session_state",
    "get_session_id",
    "set_session_id",
    "get_original_cwd",
    "set_original_cwd",
    "get_project_root",
    "set_project_root",
    "get_cwd",
    "set_cwd",
    "get_model",
    "set_model",
    "get_is_plan_mode",
    "set_is_plan_mode",
    "get_is_auto_mode",
    "set_is_auto_mode",
    "get_hooks",
    "set_hooks",
    "get_abort_controller",
    "set_abort_controller",
    "get_session_start_time",
    "get_total_duration_ms",
    "get_turn_count",
    "set_turn_count",
    "increment_turn_count",
    "get_oauth_token",
    "set_oauth_token",
    "get_feature_flags",
    "set_feature_flags",
    "get_beta_header_latch",
    "set_beta_header_latch",
    "latch_beta_header",
    "clear_beta_header_latches",
    "get_has_unknown_model_cost",
    "set_has_unknown_model_cost",
    "add_to_total_cost",
    "add_tokens",
    "add_to_total_lines_changed",
    "update_model_usage",
    "reset_cost_state",
    "get_total_cost_usd",
    "get_model_usage",
    "get_total_input_tokens",
    "get_total_output_tokens",
    "get_total_cache_read_tokens",
    "get_total_cache_creation_tokens",
    "get_total_lines_added",
    "get_total_lines_removed",
    # config
    "GlobalConfig",
    "ProjectConfig",
    "get_claude_dir",
    "get_config_path",
    "read_global_config",
    "write_global_config",
    "save_global_config",
    "get_project_config",
    "write_project_config",
    # settings
    "Settings",
    "MergedSettings",
    "get_user_settings_path",
    "get_project_settings_path",
    "get_local_settings_path",
    "get_managed_settings_path",
    "load_settings",
    "merge_settings",
    "get_merged_settings",
    "get_settings_for_source",
    "invalidate_settings_cache",
    # secure_storage
    "store_secret",
    "retrieve_secret",
    "delete_secret",
    "store_api_key",
    "retrieve_api_key",
    "delete_api_key",
    "store_oauth_token",
    "retrieve_oauth_token",
    "delete_oauth_token",
    "get_storage_backend_name",
]

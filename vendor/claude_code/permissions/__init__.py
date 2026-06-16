"""
claude_code.permissions
=======================

Permission-checking subsystem for the Claude Code agent.

This package is a Python port of the TypeScript permission pipeline in
``src/utils/permissions/`` of the Claude Code source tree.  It exposes the
minimal surface needed by the agent core:

Main API
--------
:func:`has_permission_to_use_tool`
    Async coroutine — the single entry-point for every tool-use permission
    check.  Returns a :class:`PermissionResult` whose ``granted`` attribute
    determines whether the tool call may proceed.

Key types
---------
:class:`PermissionContext`
    Bundles the active :class:`PermissionMode`, allow/deny rule lists, an
    optional human-approval callback, a :class:`DenialTracker`, and the
    current working directory.

:class:`PermissionResult`
    The outcome of a permission check: ``granted`` (bool) plus a
    machine-readable ``reason`` tag and the matching rule string (if any).

:class:`PermissionRule`
    A ``TypedDict`` with keys ``tool_name`` and optional ``pattern``.

:class:`PermissionMode`
    ``str`` enum — ``"default"``, ``"auto"``, ``"plan"``, ``"bypass"``.

:class:`DenialTracker`
    Per-call-pattern denial counter with escalation support.

Filesystem helpers
------------------
:func:`matches_path_pattern`
    Glob-pattern matching for file permission rules (``*``, ``**``).
:func:`normalize_path`
    Absolute-path normalisation.
:func:`is_path_within`
    Tests containment of a path within a root directory.

Auto-mode classifier stub
--------------------------
:func:`auto_classify_action`
    Lightweight heuristic classifier used in ``auto`` mode.  The full
    implementation calls a Claude model; this stub uses regex patterns for
    destructive shell commands.
"""

from .denial_tracking import (
    DenialEntry,
    DenialTracker,
    MAX_CONSECUTIVE_DENIALS,
    MAX_TOTAL_DENIALS,
    SessionDenialState,
    record_session_denial,
    record_session_success,
    should_fallback_to_prompting,
)
from .filesystem import (
    is_path_within,
    matches_path_pattern,
    normalize_path,
)
from .mode import PermissionMode
from .permissions import (
    FILE_TOOLS,
    PLAN_MODE_ALLOWED_TOOLS,
    READ_ONLY_TOOLS,
    PermissionContext,
    PermissionResult,
    PermissionRule,
    auto_classify_action,
    get_command_from_bash_input,
    get_path_from_file_tool_input,
    has_permission_to_use_tool,
    matches_permission_rule,
)

__all__ = [
    # Main pipeline
    "has_permission_to_use_tool",
    # Types
    "PermissionContext",
    "PermissionResult",
    "PermissionRule",
    "PermissionMode",
    # Denial tracking
    "DenialEntry",
    "DenialTracker",
    "SessionDenialState",
    "MAX_CONSECUTIVE_DENIALS",
    "MAX_TOTAL_DENIALS",
    "record_session_denial",
    "record_session_success",
    "should_fallback_to_prompting",
    # Classifier stub
    "auto_classify_action",
    # Rule matching helpers
    "matches_permission_rule",
    "get_command_from_bash_input",
    "get_path_from_file_tool_input",
    # Filesystem helpers
    "matches_path_pattern",
    "normalize_path",
    "is_path_within",
    # Tool sets
    "READ_ONLY_TOOLS",
    "PLAN_MODE_ALLOWED_TOOLS",
    "FILE_TOOLS",
]

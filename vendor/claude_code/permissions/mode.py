"""
Permission modes for the agent.

Port of:
  src/utils/permissions/PermissionMode.ts
  src/types/permissions.ts (PERMISSION_MODES / ExternalPermissionMode)
"""

from enum import Enum


class PermissionMode(str, Enum):
    """
    Controls how the agent asks for permission to use tools.

    DEFAULT   -- Ask for anything not covered by an explicit allow/deny rule.
                 This is the safe default for interactive sessions.
    AUTO      -- AI-based classifier (YOLO) decides automatically.
                 In the full implementation this calls Claude to evaluate each
                 action; the Python stub applies heuristics instead.
    PLAN      -- Only allow read-only / planning tools.  All write or shell
                 tools require an explicit allow rule or are denied.
    BYPASS    -- Allow everything unconditionally (dangerous; headless only).
    """

    DEFAULT = "default"
    AUTO = "auto"
    PLAN = "plan"
    BYPASS = "bypass"

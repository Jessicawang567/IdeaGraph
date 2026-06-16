"""Sandbox defaults for base_claude clients.

This module makes the agent **safe by default** for everyday coding-agent use:

  * **Permission mode** defaults to :data:`PermissionMode.AUTO` rather than
    :data:`PermissionMode.DEFAULT`.  AUTO auto-approves benign actions and
    blocks destructive shell patterns (``rm -rf``, ``curl|bash``, ``mkfs``,
    fork bombs, etc.) without prompting.
  * **Allow rules** are inserted so that any ``Write``/``Edit``/``MultiEdit``/
    ``NotebookEdit`` call whose ``file_path`` lies under the sandbox directory
    is **bypass-approved instantly**, skipping the AUTO classifier entirely.
  * **cwd** defaults to the sandbox directory so the model's "home" is
    inside the sandbox; relative paths resolve there automatically.

Net effect: inside the sandbox the model writes/edits with no friction;
outside, it goes through the AUTO classifier (currently approves writes,
blocks destructive shell — see
``claude_code/permissions/permissions.py::auto_classify_action``).

Sandbox layout
--------------
By default the sandbox is the directory ``<workspace_root>/playground/``,
where ``<workspace_root>`` is the parent of ``prototype-v2/`` (i.e. the
``testing/`` directory containing this repo).  Override per-call by passing
``sandbox_dir=Path(...)`` to a builder, or globally by setting the
``BASE_CLAUDE_SANDBOX_DIR`` env var.

Opting out
----------
Pass ``sandbox=False`` to a builder (or any call site that uses
:func:`apply_sandbox_defaults`) to skip all of the above and let the caller
fully control ``permission_mode`` / ``allowed_tools`` / ``cwd``.

Explicit kwargs always win
--------------------------
Whenever the caller passes one of the affected ``ClientConfig`` fields
(``permission_mode``, ``allowed_tools``, ``cwd``) explicitly, this module
respects that value and only fills in the *unset* fields.  Allow rules are
*added to* (not replaced by) any caller-supplied ``allowed_tools`` list.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional

from claude_code.types import PermissionMode, PermissionRule


# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------

# Workspace root: ``prototype-v2/ai_switch/sandbox.py`` -> ``prototype-v2`` ->
# the repo root (``testing/``).  Resolved once at import time.
WORKSPACE_ROOT: Path = Path(__file__).resolve().parent.parent.parent

#: Default sandbox directory: ``<workspace_root>/playground``.
DEFAULT_SANDBOX_DIR: Path = WORKSPACE_ROOT / "playground"

#: Environment variable that overrides :data:`DEFAULT_SANDBOX_DIR` globally.
ENV_SANDBOX_DIR: str = "BASE_CLAUDE_SANDBOX_DIR"

#: Tools whose ``file_path`` argument is permitted-by-rule when it lies
#: inside the sandbox.  Mirrors the FILE_TOOLS set in
#: :mod:`claude_code.permissions.permissions` but excludes read-only tools
#: (Read/Glob/Grep/LS — those don't need approval at all).
_SANDBOX_WRITE_TOOLS: tuple[str, ...] = (
    "Write",
    "Edit",
    "MultiEdit",
    "NotebookEdit",
)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def resolve_sandbox_dir(sandbox_dir: Optional[Path] = None) -> Path:
    """Return the absolute, resolved sandbox path.

    Resolution order:

    1. Explicit *sandbox_dir* argument, if provided.
    2. ``$BASE_CLAUDE_SANDBOX_DIR`` env var.
    3. :data:`DEFAULT_SANDBOX_DIR`.

    The directory is created if it does not already exist so first-time
    callers don't have to.
    """
    if sandbox_dir is None:
        env_value = os.environ.get(ENV_SANDBOX_DIR)
        sandbox_dir = Path(env_value) if env_value else DEFAULT_SANDBOX_DIR
    resolved = Path(sandbox_dir).expanduser().resolve()
    resolved.mkdir(parents=True, exist_ok=True)
    return resolved


def make_sandbox_allow_rules(sandbox_dir: Path) -> list[PermissionRule]:
    """Return permission-allow rules that bypass approval for writes under
    *sandbox_dir*.

    The rules use ``<sandbox>/**`` glob semantics (matches any path at any
    depth below the sandbox root, including its parent itself via the
    additional non-wildcard rule).  Paths are emitted as POSIX-style with
    forward slashes so the matcher works identically on Windows and POSIX
    (see :func:`claude_code.permissions.filesystem.matches_path_pattern`).
    """
    root = sandbox_dir.resolve().as_posix()
    return [
        # The sandbox directory itself (rare, but covers Write file_path =
        # exact sandbox path for index-style files).
        PermissionRule(tool_name=tool, pattern=root)
        for tool in _SANDBOX_WRITE_TOOLS
    ] + [
        # Anything under the sandbox at any depth.
        PermissionRule(tool_name=tool, pattern=f"{root}/**")
        for tool in _SANDBOX_WRITE_TOOLS
    ]


def apply_sandbox_defaults(
    cfg_kwargs: dict[str, Any],
    *,
    sandbox: bool = True,
    sandbox_dir: Optional[Path] = None,
) -> dict[str, Any]:
    """Mutate and return *cfg_kwargs* (a ``ClientConfig`` kwarg dict) so the
    resulting client uses sandbox-aware defaults.

    Behaviour
    ---------
    When ``sandbox`` is ``False`` the *cfg_kwargs* dict is returned
    unchanged.

    Otherwise:

    * ``permission_mode`` — set to :data:`PermissionMode.AUTO` only if the
      caller did NOT pass one.  An explicit
      ``permission_mode=PermissionMode.BYPASS`` (or any other value) wins.
    * ``allowed_tools`` — the sandbox allow rules are *prepended* to any
      caller-supplied list.  Allow-rule order doesn't matter (the pipeline
      tests all of them), but prepending keeps the sandbox rules at the
      top of the resolved rule list for debug clarity.
    * ``cwd`` — set to the resolved sandbox path only if the caller did
      NOT pass one.

    The function is idempotent and never raises (sandbox creation failures
    bubble up as ``OSError``).
    """
    if not sandbox:
        return cfg_kwargs

    sb = resolve_sandbox_dir(sandbox_dir)

    # --- permission_mode --------------------------------------------------
    if "permission_mode" not in cfg_kwargs or cfg_kwargs["permission_mode"] is None:
        cfg_kwargs["permission_mode"] = PermissionMode.AUTO

    # --- allowed_tools (additive) -----------------------------------------
    existing_rules = list(cfg_kwargs.get("allowed_tools") or [])
    cfg_kwargs["allowed_tools"] = make_sandbox_allow_rules(sb) + existing_rules

    # --- cwd --------------------------------------------------------------
    if "cwd" not in cfg_kwargs or cfg_kwargs["cwd"] is None:
        cfg_kwargs["cwd"] = sb

    return cfg_kwargs


__all__ = [
    "DEFAULT_SANDBOX_DIR",
    "ENV_SANDBOX_DIR",
    "WORKSPACE_ROOT",
    "apply_sandbox_defaults",
    "make_sandbox_allow_rules",
    "resolve_sandbox_dir",
]

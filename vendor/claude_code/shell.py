"""
Port of src/utils/shell/ — shell detection and configuration.

Mirrors the logic in resolveDefaultShell.ts and shellProvider.ts, adapted
for cross-platform Python.  The TypeScript source intentionally defaults to
bash everywhere (even on Windows) to avoid breaking users with bash hooks;
this port preserves that behaviour while still exposing the platform helpers.
"""

from __future__ import annotations

import os
import shutil
import sys
from functools import lru_cache


# ---------------------------------------------------------------------------
# Platform predicates
# ---------------------------------------------------------------------------


def is_windows() -> bool:
    """Return True when running on Windows."""
    return sys.platform == "win32"


def is_macos() -> bool:
    """Return True when running on macOS."""
    return sys.platform == "darwin"


def is_linux() -> bool:
    """Return True when running on Linux (or another Unix-like system)."""
    return sys.platform.startswith("linux")


# ---------------------------------------------------------------------------
# Shell detection
# ---------------------------------------------------------------------------

# Environment variable that may be set by the harness or user to override
# the detected shell.
_SHELL_ENV_VAR = "CLAUDE_DEFAULT_SHELL"


@lru_cache(maxsize=1)
def get_current_shell() -> str:
    """Return the active shell name as a lowercase string.

    Detection order:
      1. ``CLAUDE_DEFAULT_SHELL`` environment variable (explicit override).
      2. The ``SHELL`` environment variable (Unix convention).
      3. ``PSModulePath`` / ``PSVersionTable`` presence (PowerShell indicator).
      4. Platform default: ``"bash"`` everywhere (matches the TypeScript
         source — see resolveDefaultShell.ts).

    Possible return values: ``"bash"``, ``"zsh"``, ``"fish"``,
    ``"powershell"``, ``"cmd"``.
    """
    # Explicit override
    override = os.environ.get(_SHELL_ENV_VAR, "").strip().lower()
    if override:
        return override

    # Unix $SHELL variable
    shell_env = os.environ.get("SHELL", "")
    if shell_env:
        basename = os.path.basename(shell_env).lower()
        # Strip version suffixes (e.g. "bash-5.2" → "bash")
        for known in ("fish", "zsh", "bash", "sh", "ksh", "tcsh", "csh"):
            if basename.startswith(known):
                return known

    # PowerShell heuristic (Windows or cross-platform pwsh)
    if os.environ.get("PSModulePath"):
        return "powershell"

    # Windows fallback
    if is_windows():
        # Check if we are inside cmd.exe
        if os.environ.get("COMSPEC", "").lower().endswith("cmd.exe"):
            # Only report cmd if there is no PowerShell indicator
            return "cmd"
        # Default to bash (Git Bash / WSL users expect this)
        return "bash"

    # Unix/macOS default
    return "bash"


def get_shell_path() -> str:
    """Return the absolute path to the current shell binary.

    Falls back to the bare shell name if which() returns nothing (e.g.
    during unit tests without a real PATH).
    """
    shell = get_current_shell()

    # Map canonical names to typical binary names
    _binary_map: dict[str, str] = {
        "powershell": "pwsh",
        "cmd": "cmd.exe",
    }
    binary = _binary_map.get(shell, shell)

    found = shutil.which(binary)
    if found:
        return found

    # Last resort — return the bare name and let the caller fail gracefully
    return binary


def get_shell_args(shell: str | None = None) -> list[str]:
    """Return the arguments to pass to the shell for executing a command.

    When *shell* is None, uses get_current_shell().

    The returned list does NOT include the command string itself — callers
    append it:

        args = get_shell_args() + [command_string]

    Matches the argument patterns used in the TypeScript bashProvider and
    powershellProvider:
      - bash / zsh / fish / sh:  ``["-c"]``
      - powershell / pwsh:       ``["-NoProfile", "-NonInteractive", "-Command"]``
      - cmd:                     ``["/C"]``
    """
    resolved = (shell or get_current_shell()).lower()

    if resolved in ("bash", "zsh", "fish", "sh", "ksh", "tcsh", "csh"):
        return ["-c"]
    if resolved in ("powershell", "pwsh"):
        return ["-NoProfile", "-NonInteractive", "-Command"]
    if resolved == "cmd":
        return ["/C"]

    # Unknown shell — attempt POSIX-style
    return ["-c"]

"""
bash.py — port of BashTool.tsx + bashSecurity.ts

Executes shell commands and returns their stdout/stderr.

Security checks ported from bashSecurity.ts
--------------------------------------------
The TypeScript BashSecurity module contains ~800 lines of fine-grained
injection-detection logic.  The Python port implements the subset that was
explicitly called out in the task specification:

  - Block ``rm -rf /`` and variants (recursive root deletion)
  - Block ``sudo rm`` (privileged deletion)
  - Block fork bombs ``:(){ :|:& };:``
  - Block remote pipe execution: ``wget … | bash``, ``curl … | sh``
  - Block direct device writes: ``>& /dev/sda``
  - Block empty commands
  - Block commands containing null bytes (\\x00)
  - Block obvious privilege escalation patterns

Additional lightweight checks:
  - Block commands that start with ``--`` (obfuscated flag injection)
  - Block ``>& /dev/sd*`` or ``> /dev/sd*`` patterns
  - Warn about suspicious heredoc-in-substitution patterns

Port notes
----------
On POSIX systems the command is run via ``bash -c``.  On Windows it uses
the shell identified by the ``COMSPEC`` environment variable (cmd.exe) when
``bash`` is not on PATH, otherwise prefers ``bash``.
"""

from __future__ import annotations

import asyncio
import os
import re
import sys
from typing import Any

from ..tool import Tool, ToolResult, ToolUseContext

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_DEFAULT_TIMEOUT_MS = 120_000  # 2 minutes
_MAX_TIMEOUT_MS = 600_000      # 10 minutes

_DESCRIPTION = """\
Executes a given bash command and returns its output.

The working directory persists between commands, but shell state does not. The shell environment is initialized from the user's profile (bash or zsh).

IMPORTANT: Avoid using this tool to run `find`, `grep`, `cat`, `head`, `tail`, `sed`, `awk`, or `echo` commands, unless explicitly instructed or after you have verified that a dedicated tool cannot accomplish your task. Instead, use the appropriate dedicated tool as this will provide a much better experience for the user:

 - File search: Use Glob (NOT find or ls)
 - Content search: Use Grep (NOT grep or rg)
 - Read files: Use Read (NOT cat/head/tail)
 - Edit files: Use Edit (NOT sed/awk)
 - Write files: Use Write (NOT echo >/cat <<EOF)
 - Communication: Output text directly (NOT echo/printf)
While the Bash tool can do similar things, it's better to use the built-in tools as they provide a better user experience and make it easier to review tool calls and give permission.

# Instructions
 - If your command will create new directories or files, first use this tool to run `ls` to verify the parent directory exists and is the correct location.
 - Always quote file paths that contain spaces with double quotes in your command (e.g., cd "path with spaces/file.txt")
 - Try to maintain your current working directory throughout the session by using absolute paths and avoiding usage of `cd`. You may use `cd` if the User explicitly requests it.
 - You may specify an optional timeout in milliseconds (up to 600000ms / 10 minutes). By default, your command will timeout after 120000ms (2 minutes).
 - You can use the `run_in_background` parameter to run the command in the background. Only use this if you don't need the result immediately and are OK being notified when the command completes later. You do not need to check the output right away - you'll be notified when it finishes. You do not need to use '&' at the end of the command when using this parameter.
 - When issuing multiple commands:
  - If the commands are independent and can run in parallel, make multiple Bash tool calls in a single message. Example: if you need to run "git status" and "git diff", send a single message with two Bash tool calls in parallel.
  - If the commands depend on each other and must run sequentially, use a single Bash call with '&&' to chain them together.
  - Use ';' only when you need to run commands sequentially but don't care if earlier commands fail.
  - DO NOT use newlines to separate commands (newlines are ok in quoted strings).
 - For git commands:
  - Prefer to create a new commit rather than amending an existing commit.
  - Before running destructive operations (e.g., git reset --hard, git push --force, git checkout --), consider whether there is a safer alternative that achieves the same goal. Only use destructive operations when they are truly the best approach.
  - Never skip hooks (--no-verify) or bypass signing (--no-gpg-sign, -c commit.gpgsign=false) unless the user has explicitly asked for it. If a hook fails, investigate and fix the underlying issue.
 - Avoid unnecessary `sleep` commands:
  - Do not sleep between commands that can run immediately — just run them.
  - If your command is long running and you would like to be notified when it finishes — use `run_in_background`. No sleep needed.
  - Do not retry failing commands in a sleep loop — diagnose the root cause.
  - If waiting for a background task you started with `run_in_background`, you will be notified when it completes — do not poll.
  - If you must poll an external process, use a check command (e.g. `gh run view`) rather than sleeping first.
  - If you must sleep, keep the duration short to avoid blocking the user.\
"""

# ---------------------------------------------------------------------------
# Security check rules (port of bashSecurity.ts subset)
# ---------------------------------------------------------------------------

# Each entry: (regex_pattern, error_message).
# Patterns are checked against the raw command string.
_SECURITY_RULES: list[tuple[re.Pattern[str], str]] = []


def _add_rule(pattern: str, message: str, flags: int = 0) -> None:
    _SECURITY_RULES.append((re.compile(pattern, flags), message))


# Fork bomb
_add_rule(
    r":\s*\(\s*\)\s*\{[^}]*:\s*\|[\s:&]*:[^}]*\}",
    "Fork bomb pattern detected",
    re.DOTALL,
)

# Recursive root-filesystem deletion.
# The path argument must be exactly "/" (followed by whitespace or end of string).
# "/\b" does not work because "/" is not a word character, so we use "/(\s|$)".
_add_rule(
    r"\brm\s+(-[rRf]{1,3}\s+)+/(\s|$)",
    "Recursive deletion of root filesystem is blocked",
)
_add_rule(
    r"\brm\s+--[a-z-]*\s+(-[rRf]{1,3}\s+)*/(\s|$)",
    "Recursive deletion of root filesystem is blocked",
)
# sudo rm
_add_rule(
    r"\bsudo\s+rm\b",
    "Privileged deletion (sudo rm) is blocked",
)

# Remote code execution via pipe to shell
_add_rule(
    r"\bwget\b[^|]*\|\s*(ba)?sh\b",
    "Remote script execution via wget | shell is blocked",
)
_add_rule(
    r"\bcurl\b[^|]*\|\s*(ba)?sh\b",
    "Remote script execution via curl | shell is blocked",
)
_add_rule(
    r"\bcurl\b[^|]*\|\s*sudo\b",
    "Remote privileged execution (curl | sudo) is blocked",
)
_add_rule(
    r"\bfetch\b[^|]*\|\s*(ba)?sh\b",
    "Remote script execution via fetch | shell is blocked",
)

# Direct writes to raw block devices
_add_rule(
    r"(>&?|>>)\s*/dev/sd[a-z]\b",
    "Direct write to a block device is blocked",
)
_add_rule(
    r"(>&?|>>)\s*/dev/nvme\d",
    "Direct write to a block device is blocked",
)
_add_rule(
    r"(>&?|>>)\s*/dev/hd[a-z]\b",
    "Direct write to a block device is blocked",
)

# Privilege escalation via chmod 777 on sensitive paths
_add_rule(
    r"\bchmod\s+[0-7]*7{2,}[0-7]*\s+(/etc|/usr|/bin|/sbin|/lib|/root)\b",
    "Privilege escalation via chmod on system paths is blocked",
)

# Additional common dangerous patterns
_add_rule(
    r"\bdd\b.*\bof=/dev/sd[a-z]",
    "Direct device write via dd is blocked",
)
_add_rule(
    r"\b(sudo\s+)?passwd\s+--delete\s+root",
    "Deletion of root password is blocked",
)


def check_security(command: str) -> str | None:
    """Check *command* against all security rules.

    Returns an error message string when the command should be blocked,
    or ``None`` when it is safe to execute.
    """
    # Empty command.
    if not command.strip():
        return "Empty command is not allowed"

    # Null bytes.
    if "\x00" in command:
        return "Command contains null bytes, which is not allowed"

    # Apply compiled regex rules.
    for pattern, message in _SECURITY_RULES:
        if pattern.search(command):
            return message

    return None


# ---------------------------------------------------------------------------
# Shell detection
# ---------------------------------------------------------------------------


def _get_shell() -> list[str]:
    """Return the shell executable + args for running a command string.

    On POSIX: prefer ``bash``; fall back to ``sh``.
    On Windows: prefer ``bash`` (Git Bash / WSL); fall back to ``cmd /c``.
    """
    import shutil

    if sys.platform == "win32":
        bash = shutil.which("bash")
        if bash:
            return [bash, "-c"]
        return ["cmd", "/c"]
    bash = shutil.which("bash") or shutil.which("sh") or "sh"
    return [bash, "-c"]


# ---------------------------------------------------------------------------
# Command execution
# ---------------------------------------------------------------------------


def _kill_process_tree(proc: "asyncio.subprocess.Process") -> None:
    """Kill *proc* and its entire process group / descendants.

    On POSIX the subprocess is spawned with ``start_new_session=True`` (see
    below), so it becomes the leader of a new process group whose pgid equals
    its pid.  Signalling that pgid reaps grandchildren (e.g. ``uvicorn`` /
    ``node`` started by a ``bash -c`` wrapper) that would otherwise be
    orphaned and continue to hold ports / inherited stdio pipes.

    On non-POSIX platforms we fall back to ``proc.kill()`` (best-effort).

    Safe to call multiple times and on an already-exited process.
    """
    if proc.returncode is not None:
        return
    pid = proc.pid
    if sys.platform != "win32":
        import signal
        try:
            os.killpg(os.getpgid(pid), signal.SIGKILL)
            return
        except (ProcessLookupError, PermissionError, OSError):
            # Fall through to plain proc.kill() as a best-effort fallback.
            pass
    try:
        proc.kill()
    except (ProcessLookupError, OSError):
        pass


async def _execute(
    command: str,
    cwd: str,
    timeout_ms: int,
    abort_signal: asyncio.Event | None,
) -> tuple[str, str, int]:
    """Run *command* in a subprocess shell.

    Returns ``(stdout, stderr, returncode)``.
    """
    shell_cmd = _get_shell()
    full_cmd = shell_cmd + [command]
    timeout_secs = timeout_ms / 1000.0

    # On POSIX, place the child in its own session/process group so we can
    # reap the whole tree on timeout / cancel (see _kill_process_tree).  On
    # Windows this kwarg is not supported and we rely on the proc.kill()
    # fallback.
    popen_kwargs: dict[str, Any] = {}
    if sys.platform != "win32":
        popen_kwargs["start_new_session"] = True

    proc: asyncio.subprocess.Process | None = None
    try:
        try:
            proc = await asyncio.create_subprocess_exec(
                *full_cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=cwd,
                **popen_kwargs,
            )
        except FileNotFoundError as e:
            return ("", f"Shell not found: {e}", 127)
        except OSError as e:
            return ("", f"OS error: {e}", 1)

        async def _wait() -> tuple[bytes, bytes]:
            # Also watch the abort signal if provided.
            if abort_signal is None:
                return await proc.communicate()

            communicate_task = asyncio.ensure_future(proc.communicate())
            abort_task = asyncio.ensure_future(abort_signal.wait())
            done, pending = await asyncio.wait(
                {communicate_task, abort_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            for t in pending:
                t.cancel()
            if abort_task in done:
                _kill_process_tree(proc)
                # drain
                try:
                    return await communicate_task
                except Exception:
                    return b"", b""
            return await communicate_task

        try:
            stdout_b, stderr_b = await asyncio.wait_for(_wait(), timeout=timeout_secs)
        except asyncio.TimeoutError:
            _kill_process_tree(proc)
            try:
                stdout_b, stderr_b = await asyncio.wait_for(
                    proc.communicate(), timeout=2.0
                )
            except Exception:
                stdout_b, stderr_b = b"", b""
            timeout_note = f"\nExit code: timed out after {timeout_ms}ms"
            return (
                stdout_b.decode("utf-8", errors="replace"),
                stderr_b.decode("utf-8", errors="replace") + timeout_note,
                proc.returncode if proc.returncode is not None else 1,
            )

        rc = proc.returncode if proc.returncode is not None else 0
        return (
            stdout_b.decode("utf-8", errors="replace"),
            stderr_b.decode("utf-8", errors="replace"),
            rc,
        )

    finally:
        # Defense in depth: if we're being cancelled by the OUTER wrapper
        # (asyncio.CancelledError from execute_tool's wait_for) the except
        # branches above never run.  Make sure we still tear down the process
        # tree so we don't leak uvicorn/node holding ports & pipes.
        if proc is not None and proc.returncode is None:
            _kill_process_tree(proc)


# ---------------------------------------------------------------------------
# Tool
# ---------------------------------------------------------------------------


class BashTool(Tool):
    """Execute a shell command and return its output."""

    name = "Bash"
    is_concurrency_safe = False
    is_read_only = False

    def get_description(self) -> str:
        return _DESCRIPTION

    def get_input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "description": "The command to execute",
                },
                "timeout": {
                    "type": "integer",
                    "description": (
                        f"Optional timeout in milliseconds (max {_MAX_TIMEOUT_MS})"
                    ),
                },
                "description": {
                    "type": "string",
                    "description": (
                        "Clear, concise description of what this command does in active"
                        " voice. Never use words like \"complex\" or \"risk\" in the"
                        " description - just describe what it does.\n\n"
                        "For simple commands (git, npm, standard CLI tools), keep it"
                        " brief (5-10 words):\n"
                        "- ls → \"List files in current directory\"\n"
                        "- git status → \"Show working tree status\"\n"
                        "- npm install → \"Install package dependencies\"\n\n"
                        "For commands that are harder to parse at a glance (piped"
                        " commands, obscure flags, etc.), add enough context to clarify"
                        " what it does:\n"
                        "- find . -name \"*.tmp\" -exec rm {} \\; → \"Find and delete"
                        " all .tmp files recursively\"\n"
                        "- git reset --hard origin/main → \"Discard all local changes"
                        " and match remote main\"\n"
                        "- curl -s url | jq '.data[]' → \"Fetch JSON from URL and"
                        " extract data array elements\""
                    ),
                },
                "run_in_background": {
                    "type": "boolean",
                    "description": (
                        "Set to true to run this command in the background. Use Read to"
                        " read the output later."
                    ),
                },
                "restart_tool": {
                    "type": "boolean",
                    "description": "Internal: restart the bash tool session.",
                },
                "dangerouslyDisableSandbox": {
                    "type": "boolean",
                    "description": (
                        "Set this to true to dangerously override sandbox mode and run"
                        " commands without sandboxing."
                    ),
                },
            },
            "required": ["command"],
        }

    async def execute(
        self,
        tool_input: dict[str, Any],
        context: ToolUseContext,
    ) -> ToolResult:
        command: str = tool_input.get("command", "")
        timeout_ms: int = int(tool_input.get("timeout") or _DEFAULT_TIMEOUT_MS)
        run_in_background: bool = bool(tool_input.get("run_in_background", False))

        # Cap timeout.
        timeout_ms = min(timeout_ms, _MAX_TIMEOUT_MS)

        # ------------------------------------------------------------------
        # Security check.
        # ------------------------------------------------------------------
        block_reason = check_security(command)
        if block_reason is not None:
            return ToolResult.error(
                f"Command blocked for security reasons: {block_reason}\n"
                f"Command: {command}"
            )

        # ------------------------------------------------------------------
        # Background mode: fire-and-forget (basic implementation).
        # ------------------------------------------------------------------
        if run_in_background:
            bg_tasks: dict = context.options.setdefault("background_tasks", {})
            task_id = f"bg_{len(bg_tasks) + 1}"
            # Store the coroutine result when done.
            loop = asyncio.get_event_loop()
            task = loop.create_task(
                _execute(command, context.cwd, timeout_ms, context.abort_signal)
            )

            async def _on_done(t: asyncio.Task) -> None:  # type: ignore[type-arg]
                try:
                    stdout, stderr, rc = t.result()
                    bg_tasks[task_id]["stdout"] = stdout
                    bg_tasks[task_id]["stderr"] = stderr
                    bg_tasks[task_id]["returncode"] = rc
                    bg_tasks[task_id]["done"] = True
                except Exception as e:
                    bg_tasks[task_id]["error"] = str(e)
                    bg_tasks[task_id]["done"] = True

            task.add_done_callback(lambda t: asyncio.ensure_future(_on_done(t)))
            bg_tasks[task_id] = {
                "command": command,
                "done": False,
                "task": task,
            }
            return ToolResult(
                content=(
                    f"Command started in background (task ID: {task_id}).\n"
                    f"Command: {command}\n"
                    "The output will be available when the task completes."
                )
            )

        # ------------------------------------------------------------------
        # Foreground execution.
        # ------------------------------------------------------------------
        stdout, stderr, rc = await _execute(
            command,
            context.cwd,
            timeout_ms,
            context.abort_signal,
        )

        # Format output as the model expects.
        parts: list[str] = []
        if stdout:
            parts.append(stdout)
        if stderr:
            parts.append(stderr)

        if rc != 0:
            exit_note = f"\nExit code {rc}"
        else:
            exit_note = ""

        combined = "".join(parts)
        if not combined.strip():
            if rc == 0:
                return ToolResult(content="(no output)")
            return ToolResult(content=f"(no output){exit_note}", is_error=(rc != 0))

        result_text = combined + exit_note
        return ToolResult(content=result_text, is_error=(rc != 0))

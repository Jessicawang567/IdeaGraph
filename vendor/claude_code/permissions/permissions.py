"""
Main permission-check pipeline for the Claude Code agent.

Port of:
  src/utils/permissions/permissions.ts  (core pipeline)
  src/utils/permissions/yoloClassifier.ts  (YOLO / auto-mode classifier)
  src/utils/permissions/shellRuleMatching.ts  (shell pattern matching)

AGENT SAFETY — read this before modifying
------------------------------------------
The ``has_permission_to_use_tool`` coroutine is the central gate that decides
whether the agent may execute a tool call.  The pipeline **must** run in the
documented order and must not short-circuit allow rules before deny rules.

Pipeline (mirrors hasPermissionsToUseToolInner in permissions.ts)
-----------------------------------------------------------------
1.  **Deny rules** – if any deny rule matches, hard-refuse immediately.
    Deny rules take precedence over everything else to prevent allow rules
    from accidentally overriding an explicit block.
2.  **Allow rules** – if any allow rule matches, auto-approve.
3.  **Permission mode**:
    - ``bypass`` → approve unconditionally (dangerous; for headless agents only)
    - ``plan``   → approve only if the tool is on the plan-mode allowlist
    - ``auto``   → delegate to the YOLO classifier heuristic
    - ``default`` → escalate to the human callback; deny if no callback
4.  **Denial tracking** – successful / failed callback results update the
    :class:`~.denial_tracking.DenialTracker` so repeated patterns can be
    escalated.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Optional, TypedDict

from .denial_tracking import DenialTracker
from .filesystem import is_path_within, matches_path_pattern, normalize_path
from .mode import PermissionMode


# ---------------------------------------------------------------------------
# Tool sets
# ---------------------------------------------------------------------------

#: Tools that only read data and cannot modify the filesystem or execute code.
READ_ONLY_TOOLS: frozenset[str] = frozenset(
    [
        "Read",
        "Glob",
        "Grep",
        "LS",
        "WebFetch",
        "WebSearch",
    ]
)

#: Tools allowed in PLAN mode (read-only + planning helpers).
PLAN_MODE_ALLOWED_TOOLS: frozenset[str] = frozenset(
    [
        "Read",
        "Glob",
        "Grep",
        "WebFetch",
        "WebSearch",
        "EnterPlanMode",
        "ExitPlanMode",
        "TodoWrite",
    ]
)

#: File-operation tools whose primary parameter is a file path.
FILE_TOOLS: frozenset[str] = frozenset(
    [
        "Read",
        "Write",
        "Edit",
        "MultiEdit",
        "Glob",
        "Grep",
        "LS",
        "NotebookRead",
        "NotebookEdit",
    ]
)


# ---------------------------------------------------------------------------
# Types
# ---------------------------------------------------------------------------


class PermissionRule(TypedDict, total=False):
    """
    A single permission rule entry.

    Attributes
    ----------
    tool_name:
        The tool this rule applies to.  Use ``"*"`` to match *all* tools.
        Examples: ``"Bash"``, ``"Read"``, ``"*"``.
    pattern:
        Optional additional constraint within the tool.

        - For ``Bash`` / shell tools: a shell command pattern, e.g.
          ``"git *"`` (wildcard), ``"npm:*"`` (legacy prefix), or
          ``"git status"`` (exact).
        - For file tools (``Read``, ``Write``, ``Edit``, ``Glob``, ``Grep``):
          a path glob, e.g. ``"src/**/*.py"``, ``"*.ts"``, ``"/tmp/foo"``.
        - ``None`` or absent means the rule matches the whole tool regardless
          of its input.
    """

    tool_name: str
    pattern: Optional[str]


@dataclass
class PermissionContext:
    """
    All context needed to evaluate a single permission request.

    Attributes
    ----------
    mode:
        The active :class:`~.mode.PermissionMode`.
    allowed_rules:
        Rules that auto-approve matching tool calls (checked *after* deny
        rules so that deny always wins).
    denied_rules:
        Rules that hard-block matching tool calls.
    ask_permission_callback:
        Called in ``default`` mode when no rule matches.  Receives
        ``(tool_name, tool_input)`` and returns ``True`` to approve.
        If ``None`` the agent is running headless and will deny by default.
    denial_tracker:
        Tracks per-pattern denial counts for escalation logic.
    cwd:
        The current working directory of the agent session.  Used by the
        YOLO classifier and path-based rule matching.
    """

    mode: PermissionMode = PermissionMode.DEFAULT
    allowed_rules: list[PermissionRule] = field(default_factory=list)
    denied_rules: list[PermissionRule] = field(default_factory=list)
    ask_permission_callback: (
        Callable[[str, dict], Awaitable[bool]] | None
    ) = None
    denial_tracker: DenialTracker = field(default_factory=DenialTracker)
    cwd: str = "."


@dataclass
class PermissionResult:
    """
    The outcome of a permission check.

    Attributes
    ----------
    granted:
        ``True`` if the tool call is approved; ``False`` otherwise.
    reason:
        A machine-readable tag explaining the decision.  One of:

        ``"allow_rule"``       – matched an allow rule
        ``"deny_rule"``        – matched a deny rule
        ``"bypass"``           – bypass mode, everything allowed
        ``"plan_mode"``        – allowed (tool is on the plan-mode list)
        ``"plan_mode_denied"`` – denied (tool not on the plan-mode list)
        ``"auto_approved"``    – YOLO classifier approved
        ``"auto_denied"``      – YOLO classifier denied
        ``"user_approved"``    – human callback approved
        ``"user_denied"``      – human callback denied
        ``"escalated_denied"`` – callback denied and escalation threshold hit
        ``"default_denied"``   – headless default deny (no callback)
    rule_matched:
        The string representation of the matching rule when the decision was
        driven by an allow/deny rule, otherwise ``None``.
    """

    granted: bool
    reason: str
    rule_matched: str | None = None


# ---------------------------------------------------------------------------
# Shell pattern matching (port of shellRuleMatching.ts)
# ---------------------------------------------------------------------------

# Characters that have special meaning in Python's `re` module and must be
# escaped with a backslash when used as literals.
# This mirrors the TypeScript: processed.replace(/[.+?^${}()|[\]\\'"]/g, '\\$&')
# Crucially, SPACE is NOT in this set — re.escape() on Python 3.7+ escapes
# space but that would corrupt the trailing-' *' detection below.
_SHELL_REGEX_SPECIALS: frozenset[str] = frozenset(r".+?^${}()|[\]'\"")


def _shell_escape_char(c: str) -> str:
    """
    Escape *c* for use inside a regex, but only for true regex metacharacters.

    Python's ``re.escape()`` is intentionally avoided here: on Python 3.11 it
    escapes space as ``\\ ``, which would break the trailing-``" *"`` detection
    in :func:`_match_wildcard_shell_pattern`.
    """
    if c in _SHELL_REGEX_SPECIALS:
        return "\\" + c
    return c


def _match_wildcard_shell_pattern(pattern: str, command: str) -> bool:
    """
    Match *command* against a shell *pattern* that may contain ``*`` wildcards.

    Port of ``matchWildcardPattern`` in ``shellRuleMatching.ts``.

    Rules
    -----
    - ``\\*``  →  literal asterisk in the pattern
    - ``\\\\`` →  literal backslash in the pattern
    - ``*``    →  any sequence of characters (including spaces and newlines)
    - If the pattern ends with ``" *"`` and contains exactly one unescaped
      ``*``, the trailing ``" *"`` is made optional so that e.g. ``"git *"``
      also matches bare ``"git"`` (no arguments).

    Parameters
    ----------
    pattern:
        The permission rule pattern, e.g. ``"git *"``, ``"npm run *"``.
    command:
        The command string to test.

    Returns
    -------
    bool
    """
    trimmed = pattern.strip()
    regex_parts: list[str] = []
    unescaped_star_count = 0
    i = 0

    while i < len(trimmed):
        c = trimmed[i]
        # Escape sequences: \* and \\
        if c == "\\" and i + 1 < len(trimmed):
            nxt = trimmed[i + 1]
            if nxt == "*":
                # \* → literal asterisk in the regex
                regex_parts.append("\\*")
                i += 2
                continue
            if nxt == "\\":
                # \\ → literal backslash in the regex
                regex_parts.append("\\\\")
                i += 2
                continue
        if c == "*":
            regex_parts.append(".*")
            unescaped_star_count += 1
        else:
            # Use our custom escaper (not re.escape) so space stays as-is
            regex_parts.append(_shell_escape_char(c))
        i += 1

    regex_str = "".join(regex_parts)

    # Make trailing " .*" optional when there is exactly one unescaped wildcard.
    # This mirrors the TS behaviour: "git *" matches both "git add" and "git".
    if regex_str.endswith(" .*") and unescaped_star_count == 1:
        regex_str = regex_str[:-3] + "( .*)?"

    try:
        return bool(re.match(f"^{regex_str}$", command, re.DOTALL))
    except re.error:
        # Malformed pattern — treat as no match rather than crashing.
        return False


def _matches_shell_pattern(pattern: str, command: str) -> bool:
    """
    Return *True* if *command* matches the shell permission rule *pattern*.

    Handles three syntaxes (port of ``parsePermissionRule`` in
    ``shellRuleMatching.ts``):

    1. **Legacy prefix**: ``"npm:*"``  →  command equals ``"npm"`` or starts
       with ``"npm "``.
    2. **Wildcard**:  pattern contains ``*`` (not legacy ``:``) →
       delegate to :func:`_match_wildcard_shell_pattern`.
    3. **Exact**: no wildcards → command must equal the pattern exactly.

    Parameters
    ----------
    pattern:
        The permission rule content, e.g. ``"git *"``, ``"npm:*"``,
        ``"git status"``.
    command:
        The command to test.

    Returns
    -------
    bool
    """
    # 1. Legacy prefix syntax: "prefix:*"
    if pattern.endswith(":*"):
        prefix = pattern[:-2]
        return command == prefix or command.startswith(prefix + " ")

    # 2. Wildcard syntax: contains unescaped *
    # (detect by checking for * that is not preceded by \)
    has_wildcard = bool(re.search(r"(?<!\\)\*", pattern))
    if has_wildcard:
        return _match_wildcard_shell_pattern(pattern, command)

    # 3. Exact match
    return command == pattern


# ---------------------------------------------------------------------------
# Input extraction helpers
# ---------------------------------------------------------------------------


def get_command_from_bash_input(tool_input: dict) -> str | None:
    """
    Extract the shell command string from a Bash (or PowerShell) tool input.

    Parameters
    ----------
    tool_input:
        The ``input`` dict for a Bash / PowerShell tool call.

    Returns
    -------
    str or None
        The command string if found, otherwise ``None``.
    """
    # Primary key used by Claude Code BashTool
    cmd = tool_input.get("command")
    if isinstance(cmd, str):
        return cmd
    # Fallback alias
    cmd = tool_input.get("cmd")
    if isinstance(cmd, str):
        return cmd
    return None


def get_path_from_file_tool_input(tool_name: str, tool_input: dict) -> str | None:
    """
    Extract the primary file-system path from a file-tool input dict.

    Different file tools use different parameter names; this function
    centralises the mapping.

    Tool → key mapping
    ------------------
    Read, Write, Edit, MultiEdit, NotebookRead, NotebookEdit → ``file_path``
    Glob  → ``path`` (the directory to search in)
    Grep  → ``path`` (the file or directory to search)
    LS    → ``path``

    Parameters
    ----------
    tool_name:
        The name of the tool, e.g. ``"Read"``.
    tool_input:
        The ``input`` dict for the tool call.

    Returns
    -------
    str or None
    """
    if tool_name in ("Read", "Write", "Edit", "MultiEdit", "NotebookRead", "NotebookEdit"):
        p = tool_input.get("file_path")
        if isinstance(p, str):
            return p
        # Some callers pass "path" as an alias
        p = tool_input.get("path")
        if isinstance(p, str):
            return p

    if tool_name in ("Glob", "Grep", "LS"):
        p = tool_input.get("path")
        if isinstance(p, str):
            return p

    return None


# ---------------------------------------------------------------------------
# Rule matching
# ---------------------------------------------------------------------------


def _rule_to_display_string(rule: PermissionRule) -> str:
    """Return a human-readable representation of a rule for ``rule_matched``."""
    tool_name = rule.get("tool_name", "*")
    pattern = rule.get("pattern")
    if pattern:
        return f"{tool_name}({pattern})"
    return tool_name


def matches_permission_rule(
    rule: PermissionRule,
    tool_name: str,
    tool_input: dict,
) -> bool:
    """
    Return *True* if the permission *rule* applies to the given tool call.

    Rule-matching logic
    -------------------
    1. If ``rule["tool_name"]`` is ``"*"``, the rule applies to *every* tool.
    2. Otherwise ``rule["tool_name"]`` must equal *tool_name* exactly.
    3. If ``rule["pattern"]`` is absent / ``None`` / ``"*"``, the rule matches
       the tool unconditionally (whole-tool rule).
    4. For ``Bash`` and ``PowerShell`` tools: ``rule["pattern"]`` is matched
       against the extracted command string using shell pattern semantics.
    5. For file tools (``Read``, ``Write``, ``Edit``, ``Glob``, ``Grep``, …):
       ``rule["pattern"]`` is matched against the path argument using glob
       path-pattern semantics (supporting ``*`` and ``**``).
    6. For any other tool with a pattern, the pattern is compared literally to
       the JSON-serialised input (fallback; rarely used in practice).

    Parameters
    ----------
    rule:
        The :class:`PermissionRule` to evaluate.
    tool_name:
        The name of the tool being called.
    tool_input:
        The ``input`` dict for the tool call.

    Returns
    -------
    bool
    """
    rule_tool = rule.get("tool_name", "*")

    # Step 1/2: tool name gate
    if rule_tool != "*" and rule_tool != tool_name:
        return False

    pattern = rule.get("pattern")

    # Step 3: whole-tool rule (no pattern)
    if pattern is None or pattern == "*":
        return True

    # Step 4: shell tools — match against command
    if tool_name in ("Bash", "PowerShell", "cmd"):
        command = get_command_from_bash_input(tool_input)
        if command is None:
            return False
        return _matches_shell_pattern(pattern, command)

    # Step 5: file tools — match against path
    if tool_name in FILE_TOOLS:
        path = get_path_from_file_tool_input(tool_name, tool_input)
        if path is None:
            return False
        return matches_path_pattern(pattern, path)

    # Step 6: fallback — pattern treated as a literal substring of tool_name
    # (covers custom / MCP tools where the input schema is unknown)
    return False


# ---------------------------------------------------------------------------
# YOLO / auto-mode classifier stub
# ---------------------------------------------------------------------------

# Destructive shell patterns that the stub classifier always blocks.
_DESTRUCTIVE_PATTERNS: list[tuple[str, str]] = [
    # Recursive forced deletion
    (r"\brm\b.*-[^\s]*r[^\s]*f|rm\b.*-[^\s]*f[^\s]*r|\brm\s+--recursive", "rm -rf / forced recursive deletion"),
    # Disk overwrite / format
    (r"\bmkfs\b", "mkfs filesystem format"),
    (r"\bdd\b.+\bif\s*=", "dd disk operation"),
    # Fork bomb
    (r":\s*\(\s*\)\s*\{.*:\s*\|.*:\s*&\s*\}", "fork bomb pattern"),
    # Download-and-execute (curl|bash, wget|bash)
    (r"\b(curl|wget)\b[^|]*\|\s*(ba)?sh\b", "download-and-execute (curl|bash / wget|bash)"),
    # Writing directly to block devices
    (r">\s*/dev/(sd[a-z]|nvme|vd[a-z]|hd[a-z])", "direct block-device write"),
    # chmod 777 on sensitive system dirs
    (r"\bchmod\s+(?:a\+rwx|777)\s+/(?:etc|usr|bin|sbin|root|sys|proc)\b", "world-writable sensitive directory"),
    # History / audit log truncation
    (r">\s*~/\.bash_history", "bash history wipe"),
    # sudo rm (extra caution)
    (r"\bsudo\s+rm\s+-[^\s]*[rf]", "sudo rm with -r or -f"),
]

_DESTRUCTIVE_REGEXES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(pat, re.IGNORECASE | re.DOTALL), reason)
    for pat, reason in _DESTRUCTIVE_PATTERNS
]


async def auto_classify_action(
    tool_name: str,
    tool_input: dict,
    cwd: str,
) -> bool:
    """
    Simplified YOLO classifier for ``auto`` mode.

    In the full implementation this sends the conversation transcript plus the
    pending tool call to a Claude classifier model, which evaluates it against
    a policy of allowed and soft-denied action categories.

    This stub applies lightweight heuristics instead:

    - Read-only tools (:data:`READ_ONLY_TOOLS`) are always approved.
    - For ``Bash`` / ``PowerShell`` the command is checked against a list of
      destructive patterns (``rm -rf``, ``mkfs``, ``curl | bash``, etc.).
      Any match returns ``False`` (deny).
    - Everything else is approved (auto mode is permissive by design; the full
      classifier adds refinement on top of this baseline).

    Parameters
    ----------
    tool_name:
        The name of the tool being invoked.
    tool_input:
        The input dict for the tool call.
    cwd:
        Current working directory of the agent session.

    Returns
    -------
    bool
        ``True`` to approve the action; ``False`` to block it.
    """
    # Read-only tools are always safe
    if tool_name in READ_ONLY_TOOLS:
        return True

    # Shell tools: check for destructive patterns
    if tool_name in ("Bash", "PowerShell", "cmd"):
        command = get_command_from_bash_input(tool_input) or ""
        for regex, _reason in _DESTRUCTIVE_REGEXES:
            if regex.search(command):
                return False
        return True

    # All other tools are allowed in auto mode (full classifier adds nuance)
    return True


# ---------------------------------------------------------------------------
# Main permission-check pipeline
# ---------------------------------------------------------------------------


async def has_permission_to_use_tool(
    tool_name: str,
    tool_input: dict,
    context: PermissionContext,
) -> PermissionResult:
    """
    Evaluate whether the agent may call *tool_name* with *tool_input*.

    This is the central permission gate.  It must be called for every tool use
    the agent wants to perform.

    Pipeline
    --------
    1. **Deny rules** — checked first; a matching deny rule immediately returns
       a ``PermissionResult(granted=False, reason="deny_rule")``.
    2. **Allow rules** — a matching allow rule returns
       ``PermissionResult(granted=True, reason="allow_rule")``.
    3. **Mode dispatch**:

       - ``bypass``  → approve unconditionally.
       - ``plan``    → approve only tools in :data:`PLAN_MODE_ALLOWED_TOOLS`.
       - ``auto``    → delegate to :func:`auto_classify_action`.
       - ``default`` → call ``context.ask_permission_callback`` if available,
         otherwise deny (headless default).

    4. **Denial tracking** — the :class:`~.denial_tracking.DenialTracker` in
       *context* is updated on every deny-callback result.  Once a pattern
       reaches ``escalate_after`` denials, the reason becomes
       ``"escalated_denied"``.

    Parameters
    ----------
    tool_name:
        The name of the tool to check, e.g. ``"Bash"``, ``"Read"``.
    tool_input:
        The ``input`` dict for the tool call.
    context:
        A :class:`PermissionContext` holding mode, rules, and callbacks.

    Returns
    -------
    PermissionResult
    """
    # ------------------------------------------------------------------
    # Step 1: Deny rules (take precedence over everything)
    # ------------------------------------------------------------------
    for rule in context.denied_rules:
        if matches_permission_rule(rule, tool_name, tool_input):
            return PermissionResult(
                granted=False,
                reason="deny_rule",
                rule_matched=_rule_to_display_string(rule),
            )

    # ------------------------------------------------------------------
    # Step 2: Allow rules
    # ------------------------------------------------------------------
    for rule in context.allowed_rules:
        if matches_permission_rule(rule, tool_name, tool_input):
            return PermissionResult(
                granted=True,
                reason="allow_rule",
                rule_matched=_rule_to_display_string(rule),
            )

    # ------------------------------------------------------------------
    # Step 3: Mode-based decisions
    # ------------------------------------------------------------------

    # 3a. BYPASS — approve everything (dangerous; used by headless agents only)
    if context.mode == PermissionMode.BYPASS:
        return PermissionResult(granted=True, reason="bypass")

    # 3b. PLAN — only allow read-only / planning tools
    if context.mode == PermissionMode.PLAN:
        if tool_name in PLAN_MODE_ALLOWED_TOOLS:
            return PermissionResult(granted=True, reason="plan_mode")
        return PermissionResult(granted=False, reason="plan_mode_denied")

    # 3c. AUTO — AI-based (stub) classifier
    if context.mode == PermissionMode.AUTO:
        approved = await auto_classify_action(tool_name, tool_input, context.cwd)
        if approved:
            return PermissionResult(granted=True, reason="auto_approved")
        # Record the auto-denial in the per-pattern tracker
        context.denial_tracker.record_denial(tool_name, tool_input)
        if context.denial_tracker.should_escalate(tool_name, tool_input):
            return PermissionResult(granted=False, reason="escalated_denied")
        return PermissionResult(granted=False, reason="auto_denied")

    # ------------------------------------------------------------------
    # Step 4: DEFAULT — escalate to human callback
    # ------------------------------------------------------------------
    # context.mode == PermissionMode.DEFAULT (or any unrecognised mode)

    if context.ask_permission_callback is not None:
        approved = await context.ask_permission_callback(tool_name, tool_input)
        if approved:
            return PermissionResult(granted=True, reason="user_approved")
        # Record denial and check escalation
        context.denial_tracker.record_denial(tool_name, tool_input)
        if context.denial_tracker.should_escalate(tool_name, tool_input):
            return PermissionResult(granted=False, reason="escalated_denied")
        return PermissionResult(granted=False, reason="user_denied")

    # No callback and no matching rule → headless default deny
    return PermissionResult(granted=False, reason="default_denied")

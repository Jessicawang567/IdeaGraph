"""
Denial tracking for the permission system.

Port of:
  src/utils/permissions/denialTracking.ts

The TypeScript source tracks two session-wide counters — ``consecutiveDenials``
and ``totalDenials`` — and triggers a fallback (prompt / abort) when either
exceeds a threshold.  The Python version adds per-call-pattern tracking
(keyed by a hash of ``(tool_name, tool_input)``) so callers can ask "how many
times has this *exact* invocation been denied?" as well.

The two layers are independent:
- ``DenialTracker``         (per-pattern tracking, specified by the SDK)
- ``SessionDenialTracker``  (session-wide counters, faithful to the TS source)
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from typing import Optional


# ---------------------------------------------------------------------------
# Constants (mirrors denialTracking.ts DENIAL_LIMITS)
# ---------------------------------------------------------------------------

#: Maximum consecutive denials before falling back to prompting / aborting.
MAX_CONSECUTIVE_DENIALS: int = 3

#: Maximum total denials in the whole session before falling back.
MAX_TOTAL_DENIALS: int = 20


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _input_hash(tool_name: str, tool_input: dict) -> str:
    """
    Return a stable hex digest that identifies a (tool_name, tool_input) pair.

    ``tool_input`` is serialised with sorted keys so that dict ordering does
    not affect equality.
    """
    payload = json.dumps(
        {"tool": tool_name, "input": tool_input},
        sort_keys=True,
        default=str,
    ).encode()
    return hashlib.sha256(payload).hexdigest()


# ---------------------------------------------------------------------------
# Per-pattern entry
# ---------------------------------------------------------------------------


@dataclass
class DenialEntry:
    """
    Records how many times a specific tool call pattern has been denied.

    Attributes
    ----------
    tool_name:
        The name of the tool, e.g. ``"Bash"``.
    input_hash:
        SHA-256 digest of the serialised tool input, used to identify the same
        call pattern across multiple invocations.
    count:
        Number of times this pattern has been denied.
    first_seen:
        Unix timestamp of the first denial.
    last_seen:
        Unix timestamp of the most recent denial.
    """

    tool_name: str
    input_hash: str
    count: int
    first_seen: float
    last_seen: float


# ---------------------------------------------------------------------------
# Per-pattern tracker
# ---------------------------------------------------------------------------


class DenialTracker:
    """
    Tracks repeated tool-call denials and signals escalation.

    Each unique (tool_name, tool_input) pair is tracked independently.  Once a
    pattern has been denied ``escalate_after`` times, :meth:`should_escalate`
    returns ``True``, indicating that the agent should escalate (e.g. interrupt
    with an error or surface a warning) rather than quietly denying again.

    Parameters
    ----------
    escalate_after:
        Number of denials for the *same* pattern before escalation is
        triggered.  Defaults to 3 (mirrors ``DENIAL_LIMITS.maxConsecutive``).
    """

    def __init__(self, escalate_after: int = MAX_CONSECUTIVE_DENIALS) -> None:
        self._escalate_after = escalate_after
        self._entries: dict[str, DenialEntry] = {}  # key: input_hash

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    def record_denial(self, tool_name: str, tool_input: dict) -> None:
        """
        Record a denial for the given tool call.

        Creates a new :class:`DenialEntry` if this pattern has not been seen
        before, otherwise increments its counter.

        Parameters
        ----------
        tool_name:
            Name of the tool that was denied.
        tool_input:
            Input dict passed to the tool.
        """
        key = _input_hash(tool_name, tool_input)
        now = time.time()
        if key in self._entries:
            entry = self._entries[key]
            self._entries[key] = DenialEntry(
                tool_name=entry.tool_name,
                input_hash=entry.input_hash,
                count=entry.count + 1,
                first_seen=entry.first_seen,
                last_seen=now,
            )
        else:
            self._entries[key] = DenialEntry(
                tool_name=tool_name,
                input_hash=key,
                count=1,
                first_seen=now,
                last_seen=now,
            )

    def should_escalate(self, tool_name: str, tool_input: dict) -> bool:
        """
        Return *True* if this pattern has been denied ``escalate_after`` times.

        Parameters
        ----------
        tool_name:
            Name of the tool to check.
        tool_input:
            Input dict passed to the tool.

        Returns
        -------
        bool
        """
        return self.get_denial_count(tool_name, tool_input) >= self._escalate_after

    def get_denial_count(self, tool_name: str, tool_input: dict) -> int:
        """
        Return how many times this pattern has been denied.

        Parameters
        ----------
        tool_name:
            Name of the tool to query.
        tool_input:
            Input dict passed to the tool.

        Returns
        -------
        int
            ``0`` if no denials have been recorded for this pattern.
        """
        key = _input_hash(tool_name, tool_input)
        entry = self._entries.get(key)
        return entry.count if entry is not None else 0

    def clear(self) -> None:
        """Reset all per-pattern denial tracking."""
        self._entries.clear()


# ---------------------------------------------------------------------------
# Session-wide tracker (mirrors the TS DenialTrackingState)
# ---------------------------------------------------------------------------


@dataclass
class SessionDenialState:
    """
    Session-wide consecutive and total denial counters.

    This is a direct port of the ``DenialTrackingState`` type in
    ``denialTracking.ts``.  The session tracker is intentionally separate from
    :class:`DenialTracker` so that the two concerns (per-pattern escalation vs.
    session-wide circuit-breaker) remain independent.

    Attributes
    ----------
    consecutive_denials:
        Number of classifier denials in a row since the last successful action.
    total_denials:
        Total classifier denials accumulated for the whole session.
    """

    consecutive_denials: int = 0
    total_denials: int = 0


def record_session_denial(state: SessionDenialState) -> SessionDenialState:
    """
    Return a new :class:`SessionDenialState` with both counters incremented.

    This is a pure function that mirrors ``recordDenial`` in
    ``denialTracking.ts``.

    Parameters
    ----------
    state:
        Current session denial state.

    Returns
    -------
    SessionDenialState
        New state with ``consecutive_denials`` and ``total_denials`` each
        incremented by 1.
    """
    return SessionDenialState(
        consecutive_denials=state.consecutive_denials + 1,
        total_denials=state.total_denials + 1,
    )


def record_session_success(state: SessionDenialState) -> SessionDenialState:
    """
    Return a new :class:`SessionDenialState` with consecutive denials reset.

    A successful tool use breaks the consecutive denial streak.  If
    ``consecutive_denials`` is already ``0`` the same object is returned
    (no allocation).

    Parameters
    ----------
    state:
        Current session denial state.

    Returns
    -------
    SessionDenialState
    """
    if state.consecutive_denials == 0:
        return state  # no change
    return SessionDenialState(
        consecutive_denials=0,
        total_denials=state.total_denials,
    )


def should_fallback_to_prompting(state: SessionDenialState) -> bool:
    """
    Return *True* when either denial limit is exceeded and the session should
    fall back to manual prompting.

    Mirrors ``shouldFallbackToPrompting`` in ``denialTracking.ts``.

    Parameters
    ----------
    state:
        Current session denial state.

    Returns
    -------
    bool
    """
    return (
        state.consecutive_denials >= MAX_CONSECUTIVE_DENIALS
        or state.total_denials >= MAX_TOTAL_DENIALS
    )

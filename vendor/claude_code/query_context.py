"""
query_context.py — port of src/utils/queryContext.ts (simplified subset)

Assembles the three system-prompt parts that form the API cache-key prefix:

  1. ``default_system_prompt`` — the base system prompt (or a custom override)
  2. ``user_context``          — CLAUDE.md content + current date
  3. ``system_context``        — git status snapshot

Together these three strings remain stable across turns in a session, which
maximises prompt-cache hit rate on the Anthropic API.

Only entrypoint-layer code (the query engine, CLI print mode) should call
:func:`fetch_system_prompt_parts` directly.  Tool-layer code should read
the assembled ``system`` parameter from the options it receives.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from .context import get_system_context, get_user_context


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclass
class SystemPromptParts:
    """The three cache-stable parts of the session system prompt.

    Attributes:
        default_system_prompt: The base system-prompt text.  Either the
            caller-supplied ``custom_system_prompt`` or an empty string when
            the prompt is assembled further up the call stack (e.g. by the
            query engine which injects tool descriptions, memory mechanics,
            etc.).
        user_context: Combined CLAUDE.md content plus the current date.
            Stable for the lifetime of the session.
        system_context: Git-status snapshot (branch, status, recent commits).
            Stable for the lifetime of the session.
    """

    default_system_prompt: str = ""
    user_context: str = ""
    system_context: str = ""


# ---------------------------------------------------------------------------
# Main helper
# ---------------------------------------------------------------------------


async def fetch_system_prompt_parts(
    cwd: str,
    model: str,
    custom_system_prompt: str | None = None,
) -> SystemPromptParts:
    """Fetch the three parts that form the API cache-key prefix.

    This is the Python equivalent of ``fetchSystemPromptParts`` in the
    TypeScript source.  The three pieces are fetched concurrently to minimise
    latency.

    When *custom_system_prompt* is provided:
    - ``default_system_prompt`` is set to that value.
    - ``system_context`` is returned as an empty string (the custom prompt
      replaces the default entirely; appending git context to a prompt the
      caller controls is the caller's responsibility).

    When *custom_system_prompt* is ``None``:
    - ``default_system_prompt`` is left empty; the caller (query engine) is
      expected to fill it with the full tool+memory system prompt.
    - ``system_context`` is populated with a git-status snapshot.

    Args:
        cwd:                  Working directory for CLAUDE.md discovery and
                              git-status retrieval.
        model:                Anthropic model string (reserved for future use,
                              e.g. model-specific prompt adjustments).
        custom_system_prompt: Optional caller-supplied system prompt override.

    Returns:
        A :class:`SystemPromptParts` instance with all three fields populated.
    """
    if custom_system_prompt is not None:
        # With a custom prompt, skip git context — it would be appended to a
        # prompt the caller did not design with that in mind.
        user_ctx = await get_user_context(cwd)
        return SystemPromptParts(
            default_system_prompt=custom_system_prompt,
            user_context=user_ctx,
            system_context="",
        )

    # Fetch user and system context concurrently.
    user_ctx, sys_ctx = await asyncio.gather(
        get_user_context(cwd),
        get_system_context(cwd),
    )
    return SystemPromptParts(
        default_system_prompt="",
        user_context=user_ctx,
        system_context=sys_ctx,
    )


__all__ = [
    "SystemPromptParts",
    "fetch_system_prompt_parts",
]

"""Public switch — pick an AI backend by name and get a ready-to-use client.

Mirrors the shape of ``prototype/research/llm/model_switcher.py``:
a ``MODES`` registry of name -> factory, a ``get_base_claude_client(name, **kw)``
entry point, and a ``register_mode`` extension hook.

Unlike the prototype's ``LLMProvider`` factory (which returned a chat-style
adapter), this switch returns a fully-configured ``ClaudeCodeClient`` because
base_claude speaks the Anthropic Messages API natively rather than the
OpenAI-shaped chat-completions API.
"""
from __future__ import annotations

from typing import Any, Callable, Optional

# ``_paths`` is imported by the package __init__ before this module loads,
# so ClaudeCodeClient is importable here.
from claude_code import ClaudeCodeClient  # noqa: E402

from .apikey import build_apikey_client
from .copilot import build_copilot_client
from .trapi import build_trapi_client


DEFAULT_MODE = "copilot"


_ModeFactory = Callable[..., ClaudeCodeClient]

MODES: dict[str, _ModeFactory] = {
    "apikey": build_apikey_client,
    "anthropic": build_apikey_client,  # alias for apikey
    "copilot": build_copilot_client,
    "trapi": build_trapi_client,
}


def available_modes() -> list[str]:
    """Return the sorted list of registered mode names."""
    return sorted(MODES)


def register_mode(name: str, factory: _ModeFactory) -> None:
    """Register a new mode factory.

    The *factory* must accept keyword-only arguments (``model``, ``base_url``,
    ``api_key``, plus any mode-specific kwargs) and return a configured
    ``ClaudeCodeClient`` (or subclass).
    """
    if not callable(factory):
        raise TypeError(f"factory for mode {name!r} must be callable, got {factory!r}")
    MODES[name] = factory


def get_base_claude_client(
    mode: Optional[str] = None,
    *,
    model: Optional[str] = None,
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
    **mode_kwargs: Any,
) -> ClaudeCodeClient:
    """Build a ``ClaudeCodeClient`` wired up for the chosen *mode*.

    Parameters
    ----------
    mode:
        One of :func:`available_modes`. Defaults to :data:`DEFAULT_MODE`
        (``"copilot"``).
    model:
        Optional model override. Each mode has a sensible default.
    base_url:
        Optional base-URL override. Each mode has a sensible default.
    api_key:
        Optional API key override. Each mode supplies its own default
        (e.g. AAD bearer for trapi, a sentinel string for copilot).
    **mode_kwargs:
        Forwarded verbatim to the chosen mode's factory. See ``copilot.py``
        / ``trapi.py`` for accepted keys (``scope``, ``api_version``,
        ``permission_mode``, ``cwd``, ``system_prompt``, etc.).
    """
    name = mode or DEFAULT_MODE
    factory = MODES.get(name)
    if factory is None:
        raise ValueError(
            f"Unknown AI mode: {name!r}. Available modes: {available_modes()}"
        )
    return factory(
        model=model,
        base_url=base_url,
        api_key=api_key,
        **mode_kwargs,
    )

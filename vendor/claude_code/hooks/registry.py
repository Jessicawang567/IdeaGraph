"""
Port of src/utils/hooks/AsyncHookRegistry.ts — async hook registry.

Provides a per-session registry for lifecycle hooks.  The global instance
is accessed via get_hook_registry(); tests may construct isolated
HookRegistry instances directly.
"""

from __future__ import annotations

import asyncio
import inspect
import logging
from collections import defaultdict
from typing import Any, Callable

from claude_code.hooks.hook_types import HookEvent, HookHandler

logger = logging.getLogger(__name__)


class HookRegistry:
    """Registry for lifecycle hooks.  Thread-safe, asyncio-compatible.

    Mirrors AsyncHookRegistry in the TypeScript source.  All mutations are
    synchronous (list append / remove); emit() is async so that awaitable
    handlers are properly awaited.
    """

    def __init__(self) -> None:
        self._hooks: dict[HookEvent, list[HookHandler]] = defaultdict(list)

    # ------------------------------------------------------------------
    # Registration
    # ------------------------------------------------------------------

    def register(self, event: HookEvent, handler: HookHandler) -> Callable[[], None]:
        """Register *handler* for *event*.

        Returns an unregister function that removes exactly this handler
        when called.  Registering the same handler twice will result in it
        being called twice; the returned canceller only removes one copy.
        """
        self._hooks[event].append(handler)

        def unregister() -> None:
            self.unregister(event, handler)

        return unregister

    def unregister(self, event: HookEvent, handler: HookHandler) -> None:
        """Remove *handler* from *event*.  No-op if not registered."""
        handlers = self._hooks.get(event)
        if handlers is None:
            return
        try:
            handlers.remove(handler)
        except ValueError:
            pass

    # ------------------------------------------------------------------
    # Emission
    # ------------------------------------------------------------------

    async def emit(self, event: HookEvent, *args: Any, **kwargs: Any) -> list[Any]:
        """Emit *event*, calling every registered handler in order.

        Both synchronous and asynchronous handlers are supported.  Results
        are collected and returned as a list (preserving insertion order).

        Exceptions raised by individual handlers are caught, logged at
        WARNING level, and do not prevent subsequent handlers from running.
        """
        results: list[Any] = []
        for handler in list(self._hooks.get(event, [])):
            try:
                result = handler(*args, **kwargs)
                if inspect.isawaitable(result):
                    result = await result
                results.append(result)
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Hook handler %r raised an exception for event %s: %s",
                    handler,
                    event,
                    exc,
                    exc_info=True,
                )
        return results

    async def emit_until_result(
        self, event: HookEvent, *args: Any, **kwargs: Any
    ) -> Any | None:
        """Emit *event*, stopping at the first handler that returns non-None.

        Handlers are called in registration order.  Returns the first
        non-None result, or None if all handlers returned None.
        """
        for handler in list(self._hooks.get(event, [])):
            try:
                result = handler(*args, **kwargs)
                if inspect.isawaitable(result):
                    result = await result
                if result is not None:
                    return result
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Hook handler %r raised an exception for event %s: %s",
                    handler,
                    event,
                    exc,
                    exc_info=True,
                )
        return None

    # ------------------------------------------------------------------
    # Cleanup
    # ------------------------------------------------------------------

    def clear(self, event: HookEvent | None = None) -> None:
        """Clear handlers for *event*, or all handlers if *event* is None."""
        if event is None:
            self._hooks.clear()
        else:
            self._hooks.pop(event, None)

    # ------------------------------------------------------------------
    # Introspection helpers (useful for testing)
    # ------------------------------------------------------------------

    def handler_count(self, event: HookEvent) -> int:
        """Return the number of handlers registered for *event*."""
        return len(self._hooks.get(event, []))


# ---------------------------------------------------------------------------
# Global registry — one instance per Python process / session
# ---------------------------------------------------------------------------

_global_registry: HookRegistry | None = None


def get_hook_registry() -> HookRegistry:
    """Return the global HookRegistry, creating it on first call.

    In production there is exactly one registry per process.  Tests that
    need isolation should construct HookRegistry() directly.
    """
    global _global_registry
    if _global_registry is None:
        _global_registry = HookRegistry()
    return _global_registry


def reset_hook_registry() -> None:
    """Reset the global registry.  Intended for testing only."""
    global _global_registry
    _global_registry = None

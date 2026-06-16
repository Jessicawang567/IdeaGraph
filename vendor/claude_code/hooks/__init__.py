"""
claude_code.hooks — lifecycle hook system.

Re-exports the public API surface so callers can do:

    from claude_code.hooks import HookEvent, HookRegistry, get_hook_registry
"""

from claude_code.hooks.hook_types import HookEvent, HookHandler
from claude_code.hooks.registry import HookRegistry, get_hook_registry

__all__ = [
    "HookEvent",
    "HookHandler",
    "HookRegistry",
    "get_hook_registry",
]

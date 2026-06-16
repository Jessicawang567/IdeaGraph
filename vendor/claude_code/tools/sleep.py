"""
sleep.py — port of SleepTool

Waits for a specified duration.  The user can interrupt the sleep at any time
by setting ``context.abort_signal``.

Port notes
----------
Unlike ``Bash(sleep N)``, this tool does not hold a shell process.  The
TypeScript original integrates with a UI tick/wake-up mechanism; the Python
port uses ``asyncio.sleep`` and watches the abort signal.
"""

from __future__ import annotations

import asyncio
from typing import Any

from ..tool import Tool, ToolResult, ToolUseContext

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_DESCRIPTION = """\
Wait for a specified duration. The user can interrupt the sleep at any time.

Use this when the user tells you to sleep or rest, when you have nothing to do, or when you're waiting for something.

You can call this concurrently with other tools — it won't interfere with them.

Prefer this over `Bash(sleep ...)` — it doesn't hold a shell process.\
"""

# ---------------------------------------------------------------------------
# Tool
# ---------------------------------------------------------------------------


class SleepTool(Tool):
    """Wait for a specified duration."""

    name = "Sleep"
    is_concurrency_safe = True
    is_read_only = True

    def get_description(self) -> str:
        return _DESCRIPTION

    def get_input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "duration_seconds": {
                    "type": "number",
                    "description": (
                        "Duration to sleep in seconds. May be fractional"
                        " (e.g. 0.5 for half a second)."
                    ),
                },
            },
            "required": ["duration_seconds"],
        }

    async def execute(
        self,
        tool_input: dict[str, Any],
        context: ToolUseContext,
    ) -> ToolResult:
        try:
            duration = float(tool_input.get("duration_seconds", 0))
        except (TypeError, ValueError):
            return ToolResult.error("duration_seconds must be a number.")

        if duration < 0:
            return ToolResult.error("duration_seconds must be non-negative.")

        # Cap to a reasonable maximum (1 hour) to avoid accidentally blocking.
        max_secs = 3600.0
        if duration > max_secs:
            return ToolResult.error(
                f"duration_seconds ({duration}) exceeds the maximum allowed"
                f" value of {max_secs} seconds (1 hour)."
            )

        interrupted = False
        if context.abort_signal is not None:
            # Sleep until either the duration elapses or the abort signal fires.
            sleep_task = asyncio.ensure_future(asyncio.sleep(duration))
            abort_task = asyncio.ensure_future(context.abort_signal.wait())
            done, pending = await asyncio.wait(
                {sleep_task, abort_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            for t in pending:
                t.cancel()
            interrupted = abort_task in done
        else:
            await asyncio.sleep(duration)

        if interrupted:
            return ToolResult(content="Sleep interrupted by user.", interrupted=True)

        duration_str = (
            f"{duration:.3g}s"
            if duration != int(duration)
            else f"{int(duration)}s"
        )
        return ToolResult(content=f"Slept for {duration_str}.")

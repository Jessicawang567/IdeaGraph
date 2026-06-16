"""
ask_user.py — port of AskUserQuestionTool

Asks the human operator a question and waits for a response.

Headless adaptation: instead of rendering a UI prompt, this tool calls
``context.ask_user_callback`` if one is set.  If no callback is available
(fully headless mode) it returns an explicit error so the model can handle
the case gracefully rather than hanging indefinitely.

Port notes
----------
The TypeScript original lives in:
  src/tools/AskUserQuestionTool/AskUserQuestionTool.ts

In the TypeScript version the tool renders a TUI dialog and blocks until the
user types a response.  The Python port is callback-driven:

  context.ask_user_callback(question: str, options: list[str]) -> str

The callback is expected to be an async coroutine so it integrates cleanly
with asyncio-based agent loops.
"""

from __future__ import annotations

import asyncio
from typing import Any

from ..tool import Tool, ToolResult, ToolUseContext

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_DESCRIPTION = """\
Ask the human operator a question and wait for their response.

Use this tool when you genuinely need input from the user to proceed — for
example when requirements are ambiguous, when you need a decision about two
valid approaches, or when the task requires credentials that were not provided.

Avoid using this tool for confirmations that could be inferred from context or
for status updates.  Only ask a question when you truly cannot proceed without
the answer.

Input:
- question: The question to ask the user (required).
- options: Optional list of suggested answers to present as choices. When
  provided the user can pick one of these options or type a custom response.\
"""

_HEADLESS_ERROR = (
    "No human available to answer questions in headless mode.  "
    "If you need user input, configure an ask_user_callback on the "
    "ToolUseContext before running the agent."
)


# ---------------------------------------------------------------------------
# Tool
# ---------------------------------------------------------------------------


class AskUserQuestionTool(Tool):
    """Ask the human operator a question and wait for the answer."""

    name = "AskUserQuestion"
    is_concurrency_safe = False
    is_read_only = True

    def get_description(self) -> str:
        return _DESCRIPTION

    def get_input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "question": {
                    "type": "string",
                    "description": "The question to ask the user.",
                },
                "options": {
                    "type": "array",
                    "description": (
                        "Optional list of suggested answers.  When provided the"
                        " user can select one of these or type a custom response."
                    ),
                    "items": {"type": "string"},
                },
            },
            "required": ["question"],
        }

    async def execute(
        self,
        tool_input: dict[str, Any],
        context: ToolUseContext,
    ) -> ToolResult:
        question: str = tool_input.get("question", "").strip()
        options: list[str] = tool_input.get("options") or []

        if not question:
            return ToolResult.error("question must not be empty.")

        callback = context.ask_user_callback
        if callback is None:
            return ToolResult.error(_HEADLESS_ERROR)

        try:
            # The callback may be a plain callable or a coroutine function.
            result = callback(question, options)
            if asyncio.iscoroutine(result):
                answer = await result
            else:
                answer = result  # type: ignore[assignment]
        except Exception as exc:  # noqa: BLE001
            return ToolResult.error(f"Error obtaining user response: {exc}")

        if not isinstance(answer, str):
            answer = str(answer)

        return ToolResult(content=answer)

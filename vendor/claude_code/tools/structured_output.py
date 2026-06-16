"""
structured_output.py — StructuredOutputTool

Returns structured JSON output from the agent.  The output is stored in
``context.options["structured_output"]`` so that the caller can retrieve
the final structured result after the agent turn finishes.

This tool is used by agent harnesses that expect typed outputs from Claude
(e.g. extracting a JSON schema-conforming result from an open-ended task).
"""

from __future__ import annotations

import json
from typing import Any

from ..tool import Tool, ToolResult, ToolUseContext

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_STRUCTURED_OUTPUT_KEY = "structured_output"

_DESCRIPTION = """\
Returns structured JSON output from the agent.

Use this tool when you have completed your analysis and want to return a
typed/structured result to the caller.  The content must conform to the
schema implied by type_name.

Usage:
- type_name: A short identifier for the result type (e.g. "SearchResult", "FileList").
- content: A JSON-serialisable object containing the structured result.

The caller will retrieve the structured output from the session after the
agent turn completes.\
"""

# ---------------------------------------------------------------------------
# Tool
# ---------------------------------------------------------------------------


class StructuredOutputTool(Tool):
    """Return structured JSON output from the agent."""

    name = "StructuredOutput"
    is_concurrency_safe = True
    is_read_only = True

    def get_description(self) -> str:
        return _DESCRIPTION

    def get_input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "type_name": {
                    "type": "string",
                    "description": (
                        "A short identifier for the result type"
                        " (e.g. \"SearchResult\", \"FileList\")."
                    ),
                },
                "content": {
                    "type": "object",
                    "description": "The structured JSON-serialisable result.",
                },
            },
            "required": ["type_name", "content"],
        }

    async def execute(
        self,
        tool_input: dict[str, Any],
        context: ToolUseContext,
    ) -> ToolResult:
        type_name: str = str(tool_input.get("type_name", "output"))
        content: Any = tool_input.get("content", {})

        # Validate that content is JSON-serialisable.
        try:
            serialised = json.dumps(content, ensure_ascii=False, indent=2)
        except (TypeError, ValueError) as e:
            return ToolResult.error(f"content is not JSON-serialisable: {e}")

        # Store in context so the caller can retrieve it.
        context.options[_STRUCTURED_OUTPUT_KEY] = {
            "type_name": type_name,
            "content": content,
        }

        return ToolResult(
            content=(
                f"Structured output of type '{type_name}' recorded successfully.\n"
                f"{serialised}"
            )
        )

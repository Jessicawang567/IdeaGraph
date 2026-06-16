"""
tool_search.py — port of ToolSearchTool

Searches the list of available tools by keyword and returns matching results.

Port notes
----------
The TypeScript original lives in:
  src/tools/ToolSearchTool/ToolSearchTool.ts

The TS version is used when the full tool list is too large to fit in the
context window — the model calls ToolSearch to discover which tools it needs
before calling them.  The Python port implements the same keyword-matching
logic against ``context.options["tools"]`` (the list of Tool instances
available in the current session).

Search algorithm:
  1. Tokenise the query into lowercase words.
  2. Score each tool by counting token matches against:
       - tool name (weight 3)
       - search hint (weight 2, from tool.get_search_hint())
       - description first line (weight 1)
  3. Return tools with score > 0, sorted by descending score, up to MAX_RESULTS.

Special syntax supported:
  - ``select:ToolName``  → exact match, returns full schema for that tool
  - ``prefix:foo``       → returns all tools whose name starts with "foo"
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from ..tool import Tool, ToolResult, ToolUseContext

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_DESCRIPTION = """\
Searches the list of available tools by name, description, or keyword.

Use this tool when you need to find a tool that matches a specific task but
you are not sure of its exact name.

Input:
- query: Search keywords or a special command (required).

Special syntax:
- select:ToolName   → Load and return the full input schema for a specific tool
- prefix:foo        → Return all tools whose name starts with "foo"

Examples:
- query: "read file"        → finds file-reading tools
- query: "select:WebFetch"  → returns the full schema for WebFetch
- query: "prefix:mcp__"     → returns all MCP tools\
"""

_MAX_RESULTS = 20
_NAME_WEIGHT = 3
_HINT_WEIGHT = 2
_DESC_WEIGHT = 1


# ---------------------------------------------------------------------------
# Scoring helpers
# ---------------------------------------------------------------------------


def _tokenise(text: str) -> list[str]:
    """Split *text* into lowercase word tokens."""
    return re.findall(r"[a-z0-9]+", text.lower())


def _score_tool(tokens: list[str], tool: Tool) -> int:
    """Return a relevance score for *tool* given query *tokens*."""
    score = 0
    name_tokens = _tokenise(tool.name)
    hint_tokens = _tokenise(tool.get_search_hint() or "")
    desc = tool.get_description()
    first_line = desc.split("\n")[0] if desc else ""
    desc_tokens = _tokenise(first_line)

    for token in tokens:
        if token in name_tokens:
            score += _NAME_WEIGHT
        if token in hint_tokens:
            score += _HINT_WEIGHT
        if token in desc_tokens:
            score += _DESC_WEIGHT
    return score


def _tool_summary(tool: Tool) -> dict[str, str]:
    """Return a short summary dict for a tool (no schema)."""
    desc = tool.get_description()
    first_line = desc.split("\n")[0].strip() if desc else ""
    return {"name": tool.name, "description": first_line}


def _tool_full(tool: Tool) -> dict[str, Any]:
    """Return name, description, and full input_schema for a tool."""
    return {
        "name": tool.name,
        "description": tool.get_description(),
        "input_schema": tool.get_input_schema(),
    }


# ---------------------------------------------------------------------------
# Tool
# ---------------------------------------------------------------------------


class ToolSearchTool(Tool):
    """Search available tools by keyword."""

    name = "ToolSearch"
    is_concurrency_safe = True
    is_read_only = True

    def get_description(self) -> str:
        return _DESCRIPTION

    def get_search_hint(self) -> str | None:
        return "find discover lookup tool list available"

    def get_input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": (
                        "Search keywords or a special command.  "
                        "Use 'select:ToolName' to get the full schema for a "
                        "specific tool, or 'prefix:foo' to list tools by prefix."
                    ),
                },
            },
            "required": ["query"],
        }

    async def execute(
        self,
        tool_input: dict[str, Any],
        context: ToolUseContext,
    ) -> ToolResult:
        query: str = tool_input.get("query", "").strip()
        if not query:
            return ToolResult.error("query must not be empty.")

        # Retrieve the available tools list from context.
        tools: list[Tool] = context.options.get("tools", [])
        if not tools:
            return ToolResult.error(
                "No tools are registered in the current context.  "
                "This is likely a configuration error."
            )

        # ------------------------------------------------------------------
        # Special syntax: select:ToolName
        # ------------------------------------------------------------------
        select_match = re.match(r"^select:(.+)$", query, re.IGNORECASE)
        if select_match:
            target_name = select_match.group(1).strip()
            for tool in tools:
                if tool.tool_matches_name(target_name):
                    data = json.dumps(_tool_full(tool), ensure_ascii=False, indent=2)
                    return ToolResult(content=f"Tool found:\n{data}")
            return ToolResult.error(
                f"No tool named '{target_name}' is available.  "
                "Use a plain keyword search to discover available tools."
            )

        # ------------------------------------------------------------------
        # Special syntax: prefix:foo
        # ------------------------------------------------------------------
        prefix_match = re.match(r"^prefix:(.*)$", query, re.IGNORECASE)
        if prefix_match:
            prefix = prefix_match.group(1).strip().lower()
            matched = [
                _tool_summary(t) for t in tools
                if t.name.lower().startswith(prefix)
            ]
            if not matched:
                return ToolResult.error(
                    f"No tools found with name prefix '{prefix}'."
                )
            data = json.dumps(matched, ensure_ascii=False, indent=2)
            return ToolResult(
                content=f"{len(matched)} tool(s) with prefix '{prefix}':\n{data}"
            )

        # ------------------------------------------------------------------
        # Keyword search
        # ------------------------------------------------------------------
        tokens = _tokenise(query)
        if not tokens:
            return ToolResult.error("No searchable tokens found in the query.")

        scored = [
            (tool, _score_tool(tokens, tool))
            for tool in tools
        ]
        matched = [(t, s) for t, s in scored if s > 0]
        matched.sort(key=lambda x: (-x[1], x[0].name))

        if not matched:
            return ToolResult.error(
                f"No tools matched the query: '{query}'.  "
                "Try different keywords, or use 'prefix:' to browse by name prefix."
            )

        results = [_tool_summary(t) for t, _ in matched[:_MAX_RESULTS]]
        data = json.dumps(results, ensure_ascii=False, indent=2)
        total = len(matched)
        shown = min(total, _MAX_RESULTS)
        suffix = f" (showing top {shown} of {total})" if total > _MAX_RESULTS else ""

        return ToolResult(
            content=f"{total} tool(s) matched '{query}'{suffix}:\n{data}"
        )

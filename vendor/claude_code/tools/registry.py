"""
registry.py — tool registry and assembly.

Port of src/tools.ts.

This module is the single source of truth for the set of built-in tools
available in the Python agent.  It provides:

  get_all_base_tools()   — all built-in tool instances
  get_tools()            — filtered tools based on mode / allowlist
  assemble_tool_pool()   — combine built-in + MCP tools, deduplicate, sort
  tools_to_api_format()  — convert tool list to Anthropic API dicts

Port notes
----------
The TS version has many optional feature-flagged tools (SleepTool,
CronCreateTool, etc.) and environment-variable gates.  The Python port
includes a fixed set of tools that covers the full public API surface.
Feature flags / environment gates are handled at the caller level by
passing ``allowed_tools``.
"""

from __future__ import annotations

from ..tool import Tool
from .ask_user import AskUserQuestionTool
from .bash import BashTool
from .file_edit import FileEditTool
from .file_read import FileReadTool
from .file_write import FileWriteTool
from .glob import GlobTool
from .grep import GrepTool
from .sleep import SleepTool
from .structured_output import StructuredOutputTool
from .todo_write import TodoWriteTool
from .tool_search import ToolSearchTool
from .web_fetch import WebFetchTool
from .web_search import WebSearchTool
from .paper_search import PaperSearchTool, PaperLookupTool, PaperRelatedTool

# ---------------------------------------------------------------------------
# Tool registry
# ---------------------------------------------------------------------------


def get_all_base_tools() -> list[Tool]:
    """Return all built-in tool instances.

    This is the exhaustive list of every built-in tool available in the Python
    agent — the source of truth analogous to getAllBaseTools() in tools.ts.

    Returns fresh instances on every call so callers can mutate them without
    affecting each other.
    """
    return [
        FileReadTool(),
        FileWriteTool(),
        FileEditTool(),
        GlobTool(),
        GrepTool(),
        BashTool(),
        TodoWriteTool(),
        SleepTool(),
        StructuredOutputTool(),
        AskUserQuestionTool(),
        WebFetchTool(),
        WebSearchTool(),
        PaperSearchTool(),
        PaperLookupTool(),
        PaperRelatedTool(),
        ToolSearchTool(),
    ]


def get_tools(
    permission_mode: str = "default",
    allowed_tools: list[str] | None = None,
    mcp_tools: list[Tool] | None = None,
) -> list[Tool]:
    """Return filtered tools based on mode and allowlist.

    Parameters
    ----------
    permission_mode:
        The current permission mode.  When ``"plan"`` only read-only tools are
        included unless explicitly allowlisted.
    allowed_tools:
        Optional explicit list of tool names to include.  When provided, only
        tools whose names are in this list are returned.  MCP tools are still
        merged in if ``mcp_tools`` is also provided.
    mcp_tools:
        Optional list of MCP-provided tool instances to include alongside
        built-in tools.

    Returns
    -------
    list[Tool]
        Filtered list of tool instances ready for use.

    Port of getTools() from tools.ts.
    """
    base = get_all_base_tools()

    # Permission-mode filtering.
    if permission_mode == "plan":
        # In plan mode only read-only tools are available unless explicitly
        # listed in allowed_tools.
        base = [t for t in base if t.is_read_only]

    # Explicit allowlist filtering.
    if allowed_tools is not None:
        allowed_set = set(allowed_tools)
        base = [t for t in base if t.name in allowed_set]

    # Merge MCP tools if provided.
    extra = list(mcp_tools or [])
    if allowed_tools is not None:
        allowed_set = set(allowed_tools)
        extra = [t for t in extra if t.name in allowed_set]

    return assemble_tool_pool(base, extra)


def assemble_tool_pool(
    base_tools: list[Tool],
    mcp_tools: list[Tool] | None = None,
) -> list[Tool]:
    """Merge built-in and MCP tools, deduplicate, and sort deterministically.

    Built-in tools take precedence over MCP tools with the same name.  Both
    partitions are sorted alphabetically by name for prompt-cache stability
    (matches the comment in assembleToolPool() from tools.ts).

    Port of assembleToolPool() from tools.ts.
    """
    extra = list(mcp_tools or [])

    # Deduplicate: built-ins win.  Build a set of built-in names first.
    builtin_names = {t.name for t in base_tools}
    filtered_mcp = [t for t in extra if t.name not in builtin_names]

    # Sort each partition by name for stability.
    sorted_base = sorted(base_tools, key=lambda t: t.name)
    sorted_mcp = sorted(filtered_mcp, key=lambda t: t.name)

    return sorted_base + sorted_mcp


def tools_to_api_format(tools: list[Tool]) -> list[dict]:
    """Convert a list of Tool instances to Anthropic API tool dicts.

    Each dict has the shape:
    ``{"name": str, "description": str, "input_schema": dict}``

    This is the format expected by the Anthropic ``messages.create()`` API
    ``tools`` parameter.
    """
    result: list[dict] = []
    for tool in tools:
        entry: dict = {
            "name": tool.name,
            "description": tool.get_description(),
            "input_schema": tool.get_input_schema(),
        }
        result.append(entry)
    return result

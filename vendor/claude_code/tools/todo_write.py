"""
todo_write.py — port of TodoWriteTool

Manages a session-scoped todo list stored in ``context.options["todos"]``.

The todo list is persisted for the lifetime of the session (in memory only —
it is not written to disk).  This matches the behaviour of the TypeScript
original which keeps todos in React state / app state.
"""

from __future__ import annotations

from typing import Any

from ..tool import Tool, ToolResult, ToolUseContext

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_TODOS_KEY = "todos"

_DESCRIPTION = """\
Use this tool to create and manage a structured task list for your current coding session. This helps you track progress, organize complex tasks, and demonstrate thoroughness to the user.
It also helps the user understand the progress of the task and overall progress of their requests.

## When to Use This Tool
Use this tool proactively in these scenarios:

1. Complex multi-step tasks - When a task requires 3 or more distinct steps or actions
2. Non-trivial and complex tasks - Tasks that require careful planning or multiple operations
3. User explicitly requests todo list - When the user directly asks you to use the todo list
4. User provides multiple tasks - When users provide a list of things to be done (numbered or comma-separated)
5. After receiving new instructions - Immediately capture user requirements as todos
6. When you start working on a task - Mark it as in_progress BEFORE beginning work. Ideally you should only have one todo as in_progress at a time
7. After completing a task - Mark it as completed and add any new follow-up tasks discovered during implementation

## When NOT to Use This Tool

Skip using this tool when:
1. There is only a single, straightforward task
2. The task is trivial and tracking it provides no organizational benefit
3. The task can be completed in less than 3 trivial steps
4. The task is purely conversational or informational

## Task States and Management

1. **Task States**: Use these states to track progress:
   - pending: Task not yet started
   - in_progress: Currently working on (limit to ONE task at a time)
   - completed: Task finished successfully

   **IMPORTANT**: Task descriptions must have two forms:
   - content: The imperative form describing what needs to be done (e.g., "Run tests", "Build the project")
   - activeForm: The present continuous form shown during execution (e.g., "Running tests", "Building the project")

2. **Task Management**:
   - Update task status in real-time as you work
   - Mark tasks complete IMMEDIATELY after finishing (don't batch completions)
   - Exactly ONE task must be in_progress at any time (not less, not more)
   - Complete current tasks before starting new ones
   - Remove tasks that are no longer relevant from the list entirely

When in doubt, use this tool. Being proactive with task management demonstrates attentiveness and ensures you complete all requirements successfully.\
"""

# ---------------------------------------------------------------------------
# Tool
# ---------------------------------------------------------------------------


class TodoWriteTool(Tool):
    """Create and manage a structured todo list for the current session."""

    name = "TodoWrite"
    is_concurrency_safe = False
    is_read_only = False

    def get_description(self) -> str:
        return _DESCRIPTION

    def get_input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "todos": {
                    "type": "array",
                    "description": "The updated todo list",
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {
                                "type": "string",
                                "description": "Unique identifier for the todo item",
                            },
                            "content": {
                                "type": "string",
                                "description": (
                                    "The imperative form of the task"
                                    " (e.g., \"Run tests\", \"Build the project\")"
                                ),
                            },
                            "status": {
                                "type": "string",
                                "enum": ["pending", "in_progress", "completed"],
                                "description": "Current status of the task",
                            },
                            "priority": {
                                "type": "string",
                                "enum": ["high", "medium", "low"],
                                "description": "Priority level of the task",
                            },
                            "activeForm": {
                                "type": "string",
                                "description": (
                                    "The present continuous form shown during execution"
                                    " (e.g., \"Running tests\", \"Building the project\")"
                                ),
                            },
                        },
                        "required": ["content", "status"],
                    },
                }
            },
            "required": ["todos"],
        }

    async def execute(
        self,
        tool_input: dict[str, Any],
        context: ToolUseContext,
    ) -> ToolResult:
        todos: list[dict[str, Any]] = tool_input.get("todos", [])

        # Validate todos list.
        for item in todos:
            if not isinstance(item, dict):
                return ToolResult.error("Each todo item must be an object.")
            if "content" not in item:
                return ToolResult.error("Each todo item must have a 'content' field.")
            status = item.get("status", "pending")
            if status not in ("pending", "in_progress", "completed"):
                return ToolResult.error(
                    f"Invalid status '{status}'. Must be 'pending', 'in_progress',"
                    " or 'completed'."
                )

        # Store in context.
        context.options[_TODOS_KEY] = todos

        # Build a summary for the model.
        pending = sum(1 for t in todos if t.get("status") == "pending")
        in_progress = sum(1 for t in todos if t.get("status") == "in_progress")
        completed = sum(1 for t in todos if t.get("status") == "completed")

        summary_lines = [
            f"Todo list updated successfully ({len(todos)} item(s)):",
            f"  - pending:     {pending}",
            f"  - in_progress: {in_progress}",
            f"  - completed:   {completed}",
        ]
        return ToolResult(content="\n".join(summary_lines))

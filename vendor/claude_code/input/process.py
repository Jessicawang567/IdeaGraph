"""
input/process.py — simplified port of src/utils/processUserInput/processUserInput.ts.

In the full TS version, processUserInput handles paste detection, image attachments,
slash commands, @file references, agent mentions, etc.  For the headless Python port
we only need:
  1. Slash command detection and routing
  2. @file reference resolution
  3. Image attachment handling (base64 encode local image files)
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class ProcessedInput:
    messages: list[dict]      # messages to append to conversation
    should_query: bool         # False if slash command was handled locally
    result_text: str | None   # result from local slash command


async def process_user_input(
    input_text: str,
    cwd: str,
    session_id: str,
) -> ProcessedInput:
    """
    Process raw user input for the agent.

    Handles:
    1. Slash commands (/commit, /review, etc.) → should_query=False for local ones
    2. @file references → resolve and attach file content
    3. Free-form text → wrap in user message

    Returns ProcessedInput with the messages to append and whether to query the model.
    """
    from claude_code.slash_parse import (
        extract_at_file_refs,
        is_slash_command,
        parse_slash_command,
    )
    from claude_code.messages.builders import image_block, text_block, user_message

    # ------------------------------------------------------------------
    # 1. Slash command detection
    # ------------------------------------------------------------------
    if is_slash_command(input_text):
        parsed = parse_slash_command(input_text)
        if parsed:
            # All slash commands are forwarded to the model as user messages;
            # none are handled locally in the headless port.
            content_blocks = [text_block(input_text)]
            return ProcessedInput(
                messages=[user_message(content_blocks)],
                should_query=True,
                result_text=None,
            )

    # ------------------------------------------------------------------
    # 2. Extract @file references
    # ------------------------------------------------------------------
    clean_text, file_refs = extract_at_file_refs(input_text)

    content_blocks: list[dict[str, Any]] = []

    # Map of image suffix → MIME type
    _IMAGE_MEDIA_TYPES: dict[str, str] = {
        "png": "image/png",
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "gif": "image/gif",
        "webp": "image/webp",
    }

    for file_path in file_refs:
        path = Path(file_path)
        if not path.is_absolute():
            path = Path(cwd) / path

        if path.exists():
            suffix = path.suffix.lower().lstrip(".")
            if suffix in _IMAGE_MEDIA_TYPES:
                # Base64-encode image and attach as an image block
                with open(path, "rb") as fh:
                    data = base64.b64encode(fh.read()).decode()
                media_type = _IMAGE_MEDIA_TYPES[suffix]
                content_blocks.append(image_block(data, media_type))
                content_blocks.append(text_block(f"[Attached: {file_path}]"))
            else:
                # Read text file and wrap in <file> tags
                try:
                    file_content = path.read_text(encoding="utf-8", errors="replace")
                    content_blocks.append(
                        text_block(f'<file path="{file_path}">\n{file_content}\n</file>')
                    )
                except Exception:
                    content_blocks.append(text_block(f"[Could not read: {file_path}]"))
        else:
            content_blocks.append(text_block(f"[File not found: {file_path}]"))

    # ------------------------------------------------------------------
    # 3. Main text (with @refs stripped when any were resolved)
    # ------------------------------------------------------------------
    main_text = clean_text.strip() if file_refs else input_text.strip()
    if main_text:
        content_blocks.append(text_block(main_text))

    if not content_blocks:
        content_blocks = [text_block(input_text)]

    return ProcessedInput(
        messages=[user_message(content_blocks)],
        should_query=True,
        result_text=None,
    )

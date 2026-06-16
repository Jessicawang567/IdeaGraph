"""
paper_search.py — Semantic Scholar academic-paper tools.

Three tools that wrap the shared S2 client in util_s2.py:

  - PaperSearchTool  — keyword discovery on the academic graph
  - PaperLookupTool  — metadata for a single paper (URL / arXiv / DOI)
  - PaperRelatedTool — citation-graph traversal: references / citations / similar

Each tool writes the full S2 record into ``util_s2._record_cache`` before
returning a trimmed result to the agent. Downstream consumers (master-side
judgments, future justification/citation features) read the full records
from that cache.

Authoring notes
---------------
- The agent sees only ``title / url / venue / year / citationCount / tldr /
  abstractPreview`` per paper — enough to triage without dumping full
  metadata into context.
- Errors (network, rate-limit exhaustion, bad IDs) come back as
  ``ToolResult.error`` so the agent can fall back to WebSearch/WebFetch.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from ..tool import Tool, ToolResult, ToolUseContext
from .. import util_s2

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Shared formatting
# ---------------------------------------------------------------------------


def _store_and_trim(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Write each full record to the S2 cache, return trimmed view for agent."""
    out: list[dict[str, Any]] = []
    for rec in records:
        if not isinstance(rec, dict) or not rec:
            continue
        util_s2.store_record(rec)
        out.append(util_s2.format_record_for_agent(rec))
    return out


def _format_results(items: list[dict[str, Any]], header: str) -> str:
    if not items:
        return f"{header}\n\n(no results)"
    return f"{header}\n\n" + json.dumps(items, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------------------
# PaperSearch
# ---------------------------------------------------------------------------

_SEARCH_DESC = """\
Searches the Semantic Scholar academic graph (214M papers) for research
papers matching a keyword query. PREFER this over WebSearch when looking
for academic / research papers.

Each result includes title, canonical URL (arxiv preferred), venue, year,
citation count, AI-generated one-sentence summary (`tldr`), and a short
abstract preview — enough to triage without a follow-up fetch.

Use cases:
- Discovering foundational papers on a research topic
- Finding evaluation methods / study designs in a field
- Locating recent work on a specific technique

Input:
- query: natural-language search query (required)
- limit: max results, 1–20 (default 10)\
"""


class PaperSearchTool(Tool):
    name = "PaperSearch"
    is_concurrency_safe = True
    is_read_only = True

    def get_description(self) -> str:
        return _SEARCH_DESC

    def get_input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Natural-language search query.",
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum number of results (1–20).",
                    "minimum": 1,
                    "maximum": 20,
                    "default": 10,
                },
            },
            "required": ["query"],
        }

    def get_search_hint(self) -> str | None:
        return "find academic research papers semantic scholar"

    async def execute(
        self,
        tool_input: dict[str, Any],
        context: ToolUseContext,
    ) -> ToolResult:
        query = (tool_input.get("query") or "").strip()
        if not query:
            return ToolResult.error("query must not be empty.")
        limit = int(tool_input.get("limit") or 10)
        limit = max(1, min(20, limit))

        try:
            records = await util_s2.search_papers(query, limit=limit)
        except RuntimeError as exc:
            return ToolResult.error(f"PaperSearch failed: {exc}")

        trimmed = _store_and_trim(records)
        header = f"PaperSearch results for: {query}  (n={len(trimmed)})"
        return ToolResult(content=_format_results(trimmed, header))


# ---------------------------------------------------------------------------
# PaperLookup
# ---------------------------------------------------------------------------

_LOOKUP_DESC = """\
Looks up a single paper on Semantic Scholar by URL or paper identifier.
Returns title, abstract, venue, year, citation count, authors, and AI tldr.

Use this when you have a specific paper URL (arXiv, DOI, or
semanticscholar.org link) and want its structured metadata without
fetching the full landing page.

Input:
- url_or_id: any of
    - arXiv URL  (https://arxiv.org/abs/2305.11483)
    - DOI URL    (https://doi.org/10.1145/3544548.3581225)
    - S2 URL     (https://www.semanticscholar.org/paper/<paperId>)
    - bare ID    (ARXIV:2305.11483 / DOI:10.1145/... / 40-char S2 paperId)\
"""


class PaperLookupTool(Tool):
    name = "PaperLookup"
    is_concurrency_safe = True
    is_read_only = True

    def get_description(self) -> str:
        return _LOOKUP_DESC

    def get_input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "url_or_id": {
                    "type": "string",
                    "description": "Paper URL (arXiv/DOI/S2) or bare ID.",
                },
            },
            "required": ["url_or_id"],
        }

    def get_search_hint(self) -> str | None:
        return "metadata for a known paper arxiv doi"

    async def execute(
        self,
        tool_input: dict[str, Any],
        context: ToolUseContext,
    ) -> ToolResult:
        raw = (tool_input.get("url_or_id") or "").strip()
        if not raw:
            return ToolResult.error("url_or_id must not be empty.")

        # Accept either a URL we can parse or a bare ID.
        s2_id = util_s2.url_to_s2_id(raw) or raw

        try:
            record = await util_s2.lookup_paper(s2_id)
        except RuntimeError as exc:
            return ToolResult.error(f"PaperLookup failed: {exc}")

        if not record:
            return ToolResult.error(f"No paper found for: {raw}")

        util_s2.store_record(record)
        trimmed = util_s2.format_record_for_agent(record)
        # Lookup is single-paper; include abstract in full (not just preview).
        trimmed["abstract"] = record.get("abstract") or ""
        trimmed.pop("abstractPreview", None)
        header = f"PaperLookup result for: {raw}"
        return ToolResult(content=f"{header}\n\n{json.dumps(trimmed, indent=2, ensure_ascii=False)}")


# ---------------------------------------------------------------------------
# PaperRelated
# ---------------------------------------------------------------------------

_RELATED_DESC = """\
Traverses Semantic Scholar's citation graph from a known paper to find
related work. Three modes:

- references: papers the seed paper CITES (foundational / prior art)
- citations:  papers that CITE the seed paper (newer follow-ups, often
              addressing gaps the seed left open)
- similar:    algorithmically-recommended similar papers

Use this AFTER PaperSearch finds a strong seed paper — graph traversal
is higher-signal than re-querying with new keywords.

Input:
- url_or_id: seed paper URL or ID (same formats as PaperLookup)
- mode: "references" | "citations" | "similar"  (required)
- limit: max results, 1–20 (default 10)\
"""


class PaperRelatedTool(Tool):
    name = "PaperRelated"
    is_concurrency_safe = True
    is_read_only = True

    def get_description(self) -> str:
        return _RELATED_DESC

    def get_input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "url_or_id": {
                    "type": "string",
                    "description": "Seed paper URL or ID.",
                },
                "mode": {
                    "type": "string",
                    "enum": ["references", "citations", "similar"],
                    "description": "Graph-traversal mode.",
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum number of results (1–20).",
                    "minimum": 1,
                    "maximum": 20,
                    "default": 10,
                },
            },
            "required": ["url_or_id", "mode"],
        }

    def get_search_hint(self) -> str | None:
        return "citation graph traversal references similar papers"

    async def execute(
        self,
        tool_input: dict[str, Any],
        context: ToolUseContext,
    ) -> ToolResult:
        raw = (tool_input.get("url_or_id") or "").strip()
        mode = (tool_input.get("mode") or "").strip()
        if not raw:
            return ToolResult.error("url_or_id must not be empty.")
        if mode not in ("references", "citations", "similar"):
            return ToolResult.error("mode must be one of: references, citations, similar.")
        limit = int(tool_input.get("limit") or 10)
        limit = max(1, min(20, limit))

        s2_id = util_s2.url_to_s2_id(raw) or raw

        try:
            if mode == "references":
                records = await util_s2.paper_references(s2_id, limit=limit)
            elif mode == "citations":
                records = await util_s2.paper_citations(s2_id, limit=limit)
            else:  # similar
                records = await util_s2.recommended_papers(s2_id, limit=limit)
        except RuntimeError as exc:
            return ToolResult.error(f"PaperRelated ({mode}) failed: {exc}")

        trimmed = _store_and_trim(records)
        header = f"PaperRelated ({mode}) from {raw}  (n={len(trimmed)})"
        return ToolResult(content=_format_results(trimmed, header))

"""
web_search.py — port of WebSearchTool

Performs a web search and returns a list of results.

Port notes
----------
The TypeScript original lives in:
  src/tools/WebSearchTool/WebSearchTool.ts

The TS version uses Anthropic's built-in ``web_search`` beta feature (the
model calls a native tool).  In the Python SDK the equivalent is the
``web_search`` beta via Anthropic's ``computer-use-2024-10-22`` or
``web-search-2025-03-05`` betas.

This port provides two execution strategies, tried in order:

1. **Anthropic SDK web_search** (preferred): passes the search query to an
   Anthropic API call that has the ``web_search_20250305`` beta tool enabled.
   This requires the ``ANTHROPIC_API_KEY`` environment variable to be set.

2. **SerpAPI fallback** (optional): if ``SERP_API_KEY`` is set in the
   environment, falls back to SerpAPI for the actual search.  Install:
   ``pip install google-search-results``.

3. **Stub / no-op**: if neither API key is available, returns a descriptive
   error so the model can gracefully tell the user that search is unavailable.

Dependencies:
  pip install anthropic          (already required by the project)
  pip install google-search-results  (optional SerpAPI fallback)
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

from ..tool import Tool, ToolResult, ToolUseContext

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_DESCRIPTION = """\
Performs a web search and returns a list of relevant results.

Each result includes a title, URL, and a short snippet of the matching content.
Backed by Microsoft TRAPI's web_search_preview when configured; the backend
biases results toward authoritative primary sources (peer-reviewed papers,
arXiv preprints, conference proceedings, official documentation) over
blogs, news, or vendor marketing.

Use this tool when you need up-to-date information that may not be in your
training data, such as:
- Recent events or news
- Current prices, versions, or availability
- Documentation for new libraries or APIs
- Verification of facts that may have changed
- Discovery of academic / research papers on a topic

For academic discovery, constrain queries with `site:arxiv.org`,
`site:semanticscholar.org`, or `filetype:pdf` for stronger paper signal.

Input:
- query: The search query string (required).\
"""

_MAX_RESULTS = 10
_SNIPPET_MAX_CHARS = 500

# Per-process cache of strategies that have already proven unavailable
# (e.g. missing env var, AAD auth failure). Once a strategy fails this
# way once we stop retrying it for the remainder of the process to avoid
# burning latency on every WebSearch call.
_DISABLED_STRATEGIES: set[str] = set()

# ---------------------------------------------------------------------------
# Search strategies
# ---------------------------------------------------------------------------


async def _search_via_anthropic(query: str) -> list[dict[str, str]]:
    """Use Anthropic's web_search beta to perform the search.

    Returns a list of result dicts with ``title``, ``url``, and ``snippet``
    keys.  Raises ``RuntimeError`` on failure.
    """
    try:
        import anthropic  # type: ignore[import-untyped]
    except ImportError as exc:
        raise RuntimeError(
            "anthropic package is required.  Install it with: pip install anthropic"
        ) from exc

    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        raise RuntimeError("ANTHROPIC_API_KEY environment variable is not set.")

    client = anthropic.AsyncAnthropic(api_key=api_key)

    # Use the web_search beta tool.  We ask the model to return the results as
    # structured JSON so we can parse them reliably.
    system = (
        "You are a search assistant.  When given a search query, use the "
        "web_search tool to search the web and then return ONLY a JSON array "
        "of objects with keys 'title', 'url', and 'snippet'.  Return at most "
        f"{_MAX_RESULTS} results.  Do not include any other text."
    )
    messages = [{"role": "user", "content": f"Search query: {query}"}]

    try:
        response = await client.beta.messages.create(
            model="claude-haiku-4-5",
            max_tokens=2048,
            system=system,
            messages=messages,  # type: ignore[arg-type]
            tools=[{"type": "web_search_20250305", "name": "web_search"}],  # type: ignore[list-item]
            betas=["web-search-2025-03-05"],
        )
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"Anthropic web_search failed: {exc}") from exc

    # Extract text content from the response.
    text = ""
    for block in response.content:
        if hasattr(block, "text"):
            text += block.text

    # Parse JSON results.
    text = text.strip()
    # Strip markdown code fences if present.
    if text.startswith("```"):
        lines = text.splitlines()
        text = "\n".join(
            line for line in lines
            if not line.startswith("```")
        ).strip()

    try:
        results = json.loads(text)
        if not isinstance(results, list):
            raise ValueError("Expected a JSON array")
    except (json.JSONDecodeError, ValueError) as exc:
        raise RuntimeError(
            f"Failed to parse web search results as JSON: {exc}\nRaw: {text[:500]}"
        ) from exc

    # Normalise and truncate snippets.
    clean: list[dict[str, str]] = []
    for item in results:
        if not isinstance(item, dict):
            continue
        snippet = str(item.get("snippet", ""))
        if len(snippet) > _SNIPPET_MAX_CHARS:
            snippet = snippet[:_SNIPPET_MAX_CHARS] + "…"
        clean.append({
            "title": str(item.get("title", "")),
            "url": str(item.get("url", "")),
            "snippet": snippet,
        })
    return clean


async def _search_via_trapi_oai(query: str) -> list[dict[str, str]]:
    """Use Microsoft TRAPI's Azure-OpenAI Responses endpoint with the
    ``web_search_preview`` built-in tool.

    Requires ``TRAPI_OAI_BASE_URL`` (e.g.
    ``https://trapi.research.microsoft.com/<host>/gcr/shared/openai/v1``).
    Auth is AAD bearer via the same scope as Anthropic-TRAPI
    (``TRAPI_SCOPE``, default ``api://trapi/.default``).
    """
    base_url = os.environ.get("TRAPI_OAI_BASE_URL", "")
    if not base_url:
        raise RuntimeError("TRAPI_OAI_BASE_URL environment variable is not set.")
    model = os.environ.get("TRAPI_OAI_MODEL", "gpt-5.5_2026-04-24")
    scope = os.environ.get("TRAPI_SCOPE", "api://trapi/.default")

    try:
        from openai import AsyncOpenAI  # type: ignore[import-untyped]
    except ImportError as exc:
        raise RuntimeError(
            "openai package is required for TRAPI web search. "
            "Install with: pip install openai"
        ) from exc
    try:
        from azure.identity import (  # type: ignore[import-untyped]
            AzureCliCredential,
            ChainedTokenCredential,
            ManagedIdentityCredential,
        )
    except ImportError as exc:
        raise RuntimeError(
            "azure-identity package is required for TRAPI web search. "
            "Install with: pip install azure-identity"
        ) from exc

    cred = ChainedTokenCredential(AzureCliCredential(), ManagedIdentityCredential())
    try:
        token = cred.get_token(scope).token
    except Exception as exc:  # azure.core ClientAuthenticationError etc.
        raise RuntimeError(
            "TRAPI web search could not acquire an AAD token "
            f"({type(exc).__name__}). Run `az login` (or provide a managed "
            f"identity) for scope {scope!r}. Original error: {exc}"
        ) from exc

    client = AsyncOpenAI(api_key=token, base_url=base_url)

    instructions = (
        "You are a web search assistant. Use the web_search_preview tool to "
        "search the web for the user's query. Strongly prefer authoritative "
        "primary sources \u2014 peer-reviewed papers, arXiv preprints, "
        "conference proceedings, university / research-lab pages, and "
        "official documentation \u2014 over blogs, news, vendor marketing, "
        "or Wikipedia. When the query targets academic topics, prioritise "
        "arxiv.org, semanticscholar.org, ACM, IEEE, NeurIPS / ICML / CHI "
        "proceedings, and PDF results. Return ONLY a JSON array of up to "
        f"{_MAX_RESULTS} objects with keys 'title', 'url', and 'snippet'. "
        "No prose, no markdown fences."
    )
    try:
        resp = await client.responses.create(
            model=model,
            instructions=instructions,
            input=query,
            tools=[{"type": "web_search_preview"}],
        )
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"TRAPI Responses web_search_preview failed: {exc}") from exc

    text = (getattr(resp, "output_text", "") or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        text = "\n".join(l for l in lines if not l.startswith("```")).strip()

    try:
        results = json.loads(text)
        if not isinstance(results, list):
            raise ValueError("Expected a JSON array")
    except (json.JSONDecodeError, ValueError) as exc:
        raise RuntimeError(
            f"Failed to parse TRAPI web search results as JSON: {exc}\n"
            f"Raw: {text[:500]}"
        ) from exc

    clean: list[dict[str, str]] = []
    for item in results:
        if not isinstance(item, dict):
            continue
        snippet = str(item.get("snippet", ""))
        if len(snippet) > _SNIPPET_MAX_CHARS:
            snippet = snippet[:_SNIPPET_MAX_CHARS] + "…"
        clean.append({
            "title": str(item.get("title", "")),
            "url": str(item.get("url", "")),
            "snippet": snippet,
        })
    return clean


async def _search_via_serpapi(query: str) -> list[dict[str, str]]:
    """Use SerpAPI as a fallback search provider.

    Requires ``SERP_API_KEY`` environment variable and the
    ``google-search-results`` package.
    """
    api_key = os.environ.get("SERP_API_KEY", "")
    if not api_key:
        raise RuntimeError("SERP_API_KEY environment variable is not set.")

    try:
        from serpapi import GoogleSearch  # type: ignore[import-untyped]
    except ImportError as exc:
        raise RuntimeError(
            "google-search-results package is required for SerpAPI fallback.  "
            "Install it with: pip install google-search-results"
        ) from exc

    params = {
        "q": query,
        "api_key": api_key,
        "num": _MAX_RESULTS,
        "hl": "en",
    }

    # SerpAPI's Python client is synchronous; run in thread pool.
    import asyncio
    loop = asyncio.get_event_loop()

    def _sync_search() -> dict:
        search = GoogleSearch(params)
        return dict(search.get_dict())

    raw = await loop.run_in_executor(None, _sync_search)

    organic = raw.get("organic_results", [])
    results: list[dict[str, str]] = []
    for item in organic[:_MAX_RESULTS]:
        snippet = str(item.get("snippet", ""))
        if len(snippet) > _SNIPPET_MAX_CHARS:
            snippet = snippet[:_SNIPPET_MAX_CHARS] + "…"
        results.append({
            "title": str(item.get("title", "")),
            "url": str(item.get("link", "")),
            "snippet": snippet,
        })
    return results


def _format_results(results: list[dict[str, str]], query: str) -> str:
    """Format search results as a readable text block."""
    if not results:
        return f"No results found for: {query}"

    lines = [f"Search results for: {query}\n"]
    for i, result in enumerate(results, start=1):
        title = result.get("title", "(no title)")
        url = result.get("url", "")
        snippet = result.get("snippet", "")
        lines.append(f"{i}. {title}")
        if url:
            lines.append(f"   URL: {url}")
        if snippet:
            lines.append(f"   {snippet}")
        lines.append("")

    return "\n".join(lines).rstrip()


# ---------------------------------------------------------------------------
# Tool
# ---------------------------------------------------------------------------


class WebSearchTool(Tool):
    """Perform a web search and return a list of results."""

    name = "WebSearch"
    is_concurrency_safe = True
    is_read_only = True

    def get_description(self) -> str:
        return _DESCRIPTION

    def get_input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "The search query string.",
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

        errors: list[str] = []

        # Strategy 1 (preferred when running in trapi mode): TRAPI Azure-OpenAI
        # Responses API with the built-in web_search_preview tool.
        if os.environ.get("TRAPI_OAI_BASE_URL") and "trapi" not in _DISABLED_STRATEGIES:
            try:
                results = await _search_via_trapi_oai(query)
                return ToolResult(content=_format_results(results, query))
            except Exception as exc:  # noqa: BLE001 — degrade, never crash the tool
                logger.debug("TRAPI web_search_preview failed: %s", exc)
                errors.append(f"TRAPI web_search_preview: {exc}")
                _DISABLED_STRATEGIES.add("trapi")

        # Strategy 2: Anthropic SDK web_search beta.
        if os.environ.get("ANTHROPIC_API_KEY") and "anthropic" not in _DISABLED_STRATEGIES:
            try:
                results = await _search_via_anthropic(query)
                return ToolResult(content=_format_results(results, query))
            except Exception as exc:  # noqa: BLE001 — degrade, never crash the tool
                logger.debug("Anthropic web_search failed: %s", exc)
                errors.append(f"Anthropic web_search: {exc}")
                _DISABLED_STRATEGIES.add("anthropic")

        # Strategy 3: SerpAPI fallback.
        if os.environ.get("SERP_API_KEY") and "serpapi" not in _DISABLED_STRATEGIES:
            try:
                results = await _search_via_serpapi(query)
                return ToolResult(content=_format_results(results, query))
            except Exception as exc:  # noqa: BLE001 — degrade, never crash the tool
                logger.debug("SerpAPI search failed: %s", exc)
                errors.append(f"SerpAPI: {exc}")
                _DISABLED_STRATEGIES.add("serpapi")

        # No search backend available.
        detail = "  " + "\n  ".join(errors) if errors else "  No backend configured."
        return ToolResult.error(
            "Web search is unavailable in this environment.\n"
            "To enable search, set one of:\n"
            "  TRAPI_OAI_BASE_URL — uses Microsoft TRAPI's Azure OpenAI Responses\n"
            "                       endpoint with web_search_preview (AAD auth)\n"
            "  ANTHROPIC_API_KEY  — uses Anthropic's web_search beta\n"
            "  SERP_API_KEY       — uses SerpAPI (requires google-search-results)\n\n"
            f"Errors encountered:\n{detail}"
        )

"""
util_s2.py — shared Semantic Scholar (S2) API client.

Used by the PaperSearch / PaperLookup / PaperRelated tools to query Ai2's
free academic-graph API. Also importable from master-side Python.

Design points
-------------
- **Throttling**: a module-level ``asyncio.Semaphore(2)`` caps our own
  concurrency, and a per-process minimum spacing (``_MIN_SPACING_S``)
  enforces ≥100 ms between calls. This protects the shared anonymous
  S2 rate budget (1000 RPS global, throttled during peak hours).
- **Retry**: on HTTP 429 / 503 we retry up to 4 times with exponential
  backoff (1, 2, 4, 8 s), honouring the ``Retry-After`` header when
  present. On final failure we raise ``RuntimeError`` so callers (tools)
  can surface a clean error to the agent.
- **Auth**: set ``SEMANTIC_SCHOLAR_API_KEY`` to use the keyed tier
  (1 RPS guaranteed per requester). Without a key we use the anonymous
  tier — works fine for low volume but may see sporadic 429s.
- **Canonical URLs**: ``canonical_url(record)`` returns a stable URL we
  use as the cache key — arxiv.org/abs/<id> when available, else
  semanticscholar.org/paper/<paperId>.

Dependencies
------------
  pip install httpx
"""

from __future__ import annotations

import asyncio
import logging
import os
import random
import re
import time
from typing import Any

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_API_BASE = "https://api.semanticscholar.org"
_GRAPH = f"{_API_BASE}/graph/v1"
_REC = f"{_API_BASE}/recommendations/v1"

# Default fields requested on every paper-returning endpoint. Chosen to
# populate the cache once and avoid follow-up lookups.
PAPER_FIELDS = (
    "paperId,title,abstract,year,venue,citationCount,referenceCount,"
    "authors,externalIds,openAccessPdf,tldr"
)

_TIMEOUT_S = 20.0
_MAX_ATTEMPTS = 6
# Exponential-ish backoff with extra headroom for the trailing attempts.
# Actual sleep adds jitter (0..1s) on top to desynchronise concurrent callers
# that hit the same 429 window.
_BACKOFF_S = (1, 2, 4, 8, 16, 32)
_MIN_SPACING_S = 0.10

# Module-level concurrency / spacing state.
_sema: asyncio.Semaphore | None = None
_last_call_ts: float = 0.0
_spacing_lock: asyncio.Lock | None = None


def _get_sema() -> asyncio.Semaphore:
    global _sema
    if _sema is None:
        _sema = asyncio.Semaphore(2)
    return _sema


def _get_spacing_lock() -> asyncio.Lock:
    global _spacing_lock
    if _spacing_lock is None:
        _spacing_lock = asyncio.Lock()
    return _spacing_lock


def _headers() -> dict[str, str]:
    h = {"Accept": "application/json"}
    key = os.environ.get("SEMANTIC_SCHOLAR_API_KEY", "").strip()
    if key:
        h["x-api-key"] = key
    return h


# ---------------------------------------------------------------------------
# Core request helper
# ---------------------------------------------------------------------------


async def _request(
    path: str,
    *,
    params: dict[str, Any] | None = None,
    method: str = "GET",
    json_body: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Issue a single S2 API call with throttling, retry, and JSON parsing.

    Raises RuntimeError on permanent failure.
    """
    try:
        import httpx  # type: ignore[import-untyped]
    except ImportError as exc:
        raise RuntimeError(
            "httpx is required for util_s2. Install: pip install httpx"
        ) from exc

    url = path if path.startswith("http") else f"{_API_BASE}{path}"

    async with _get_sema():
        # Per-process minimum spacing between any two S2 calls.
        global _last_call_ts
        async with _get_spacing_lock():
            now = time.monotonic()
            gap = now - _last_call_ts
            if gap < _MIN_SPACING_S:
                await asyncio.sleep(_MIN_SPACING_S - gap)
            _last_call_ts = time.monotonic()

        last_err: str = ""
        for attempt in range(_MAX_ATTEMPTS):
            try:
                async with httpx.AsyncClient(timeout=_TIMEOUT_S, headers=_headers()) as c:
                    if method == "GET":
                        r = await c.get(url, params=params)
                    else:
                        r = await c.post(url, params=params, json=json_body)
            except httpx.TimeoutException as exc:
                last_err = f"timeout: {exc}"
                logger.debug("S2 timeout on %s (attempt %d): %s", url, attempt + 1, exc)
            except httpx.RequestError as exc:
                last_err = f"network: {exc}"
                logger.debug("S2 network error on %s (attempt %d): %s", url, attempt + 1, exc)
            else:
                # Got a response — decide based on status.
                if r.status_code in (429, 503):
                    # Honour Retry-After if present, else exponential backoff.
                    retry_after = r.headers.get("Retry-After")
                    try:
                        wait_s = float(retry_after) if retry_after else _BACKOFF_S[attempt]
                    except ValueError:
                        wait_s = _BACKOFF_S[attempt]
                    # Add jitter so concurrent callers don't re-collide.
                    wait_s += random.uniform(0.0, 1.0)
                    last_err = f"HTTP {r.status_code} (rate-limited)"
                    logger.debug(
                        "S2 %s on %s (attempt %d) — sleeping %.1fs",
                        r.status_code, url, attempt + 1, wait_s,
                    )
                    await asyncio.sleep(wait_s)
                    continue
                if r.status_code >= 400:
                    raise RuntimeError(
                        f"S2 HTTP {r.status_code} for {url}: {r.text[:300]}"
                    )
                try:
                    return r.json()
                except ValueError as exc:
                    raise RuntimeError(
                        f"S2 returned non-JSON for {url}: {exc}"
                    ) from exc

            # On transient error path: sleep before next attempt unless last.
            if attempt < _MAX_ATTEMPTS - 1:
                await asyncio.sleep(_BACKOFF_S[attempt] + random.uniform(0.0, 1.0))

        raise RuntimeError(
            f"S2 request failed after {_MAX_ATTEMPTS} attempts: {url} — {last_err}"
        )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


async def search_papers(query: str, limit: int = 10) -> list[dict[str, Any]]:
    """Keyword search on the academic graph."""
    data = await _request(
        "/graph/v1/paper/search",
        params={"query": query, "limit": limit, "fields": PAPER_FIELDS},
    )
    return list(data.get("data") or [])


async def lookup_paper(paper_id: str) -> dict[str, Any]:
    """Fetch a single paper by S2 ID, arXiv ID (``ARXIV:1234.5678``), DOI
    (``DOI:10.1145/...``), or any other supported ID prefix."""
    return await _request(
        f"/graph/v1/paper/{paper_id}",
        params={"fields": PAPER_FIELDS},
    )


async def paper_references(paper_id: str, limit: int = 10) -> list[dict[str, Any]]:
    """Papers that the given paper cites."""
    data = await _request(
        f"/graph/v1/paper/{paper_id}/references",
        params={"limit": limit, "fields": PAPER_FIELDS},
    )
    # Each row is {"contextsWithIntent": [...], "citedPaper": {...}}.
    return [row.get("citedPaper") or {} for row in (data.get("data") or [])]


async def paper_citations(paper_id: str, limit: int = 10) -> list[dict[str, Any]]:
    """Papers that cite the given paper."""
    data = await _request(
        f"/graph/v1/paper/{paper_id}/citations",
        params={"limit": limit, "fields": PAPER_FIELDS},
    )
    return [row.get("citingPaper") or {} for row in (data.get("data") or [])]


async def recommended_papers(paper_id: str, limit: int = 10) -> list[dict[str, Any]]:
    """Algorithmically similar papers from the recommendations service."""
    data = await _request(
        f"/recommendations/v1/papers/forpaper/{paper_id}",
        params={"limit": limit, "fields": PAPER_FIELDS},
    )
    return list(data.get("recommendedPapers") or [])


# ---------------------------------------------------------------------------
# URL helpers
# ---------------------------------------------------------------------------

_ARXIV_RE = re.compile(r"arxiv\.org/(?:abs|pdf)/([0-9]{4}\.[0-9]{4,6})", re.IGNORECASE)
_DOI_RE = re.compile(r"(?:doi\.org/|/doi/(?:abs/|full/)?)(10\.[0-9]{4,9}/[^\s?#]+)", re.IGNORECASE)
_S2_PAPER_RE = re.compile(r"semanticscholar\.org/paper/(?:[^/]+/)?([0-9a-f]{40})", re.IGNORECASE)


def url_to_s2_id(url: str) -> str | None:
    """Return an S2-compatible paper ID string for ``url``, or None.

    Examples
    --------
    >>> url_to_s2_id("https://arxiv.org/abs/2305.11483")
    'ARXIV:2305.11483'
    >>> url_to_s2_id("https://doi.org/10.1145/3544548.3581225")
    'DOI:10.1145/3544548.3581225'
    """
    if not url:
        return None
    m = _ARXIV_RE.search(url)
    if m:
        return f"ARXIV:{m.group(1)}"
    m = _DOI_RE.search(url)
    if m:
        return f"DOI:{m.group(1).rstrip('.,)')}"
    m = _S2_PAPER_RE.search(url)
    if m:
        return m.group(1)
    return None


def canonical_url(record: dict[str, Any]) -> str:
    """Return a stable URL for a paper record. Prefers arXiv when present."""
    ext = record.get("externalIds") or {}
    arxiv = ext.get("ArXiv") or ext.get("arXiv")
    if arxiv:
        return f"https://arxiv.org/abs/{arxiv}"
    pid = record.get("paperId") or ""
    if pid:
        return f"https://www.semanticscholar.org/paper/{pid}"
    # Last-resort fallbacks.
    doi = ext.get("DOI")
    if doi:
        return f"https://doi.org/{doi}"
    return ""


# ---------------------------------------------------------------------------
# Module-level paper cache (write-through from tools, read by master)
# ---------------------------------------------------------------------------
#
# Tools call ``store_record`` for every paper they encounter so that
# downstream consumers (master-side judgments, future justification/citation
# features) have access to full S2 metadata even for papers the agent
# ultimately discards. Keyed by ``canonical_url(record)``.

_record_cache: dict[str, dict[str, Any]] = {}


def store_record(record: dict[str, Any]) -> str:
    """Store a full S2 record in the module-level cache. Returns canonical URL."""
    url = canonical_url(record)
    if url:
        _record_cache[url] = record
    return url


def get_record(url: str) -> dict[str, Any] | None:
    """Retrieve a stored S2 record by canonical URL."""
    return _record_cache.get(url)


def all_records() -> dict[str, dict[str, Any]]:
    """Return the full record cache (read-only view)."""
    return dict(_record_cache)


def clear_cache() -> None:
    _record_cache.clear()


def format_record_for_agent(record: dict[str, Any]) -> dict[str, Any]:
    """Trim a full S2 record down to what the agent needs to see.

    The full record is still written to the master-side paper_cache; the
    agent only needs the discovery essentials.
    """
    tldr = (record.get("tldr") or {}).get("text") or ""
    oa_pdf = ((record.get("openAccessPdf") or {}).get("url")) or ""
    return {
        "title": record.get("title") or "",
        "url": canonical_url(record),
        "venue": record.get("venue") or "",
        "year": record.get("year"),
        "citationCount": record.get("citationCount") or 0,
        "tldr": tldr,
        "abstractPreview": (record.get("abstract") or "")[:600],
        "openAccessPdf": oa_pdf,
    }

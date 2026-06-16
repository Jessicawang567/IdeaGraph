"""
web_fetch.py — port of WebFetchTool

Fetches a URL over HTTP/HTTPS and returns the page content as plain text.

Port notes
----------
The TypeScript original lives in:
  src/tools/WebFetchTool/WebFetchTool.ts

Key differences from the TS version:
- Uses ``httpx`` for async HTTP (install: ``pip install httpx``).
- HTML-to-text conversion strips tags via a simple regex/html.parser approach
  rather than a full DOM library — accurate enough for most documentation.
- Content is truncated to MAX_CONTENT_CHARS to avoid overflowing the context
  window; this matches the TS truncation behaviour.
- When ``prompt`` is provided the content is returned as-is and the caller
  (the LLM) is expected to apply the prompt mentally.  The TS version calls
  a sub-agent to summarise; the Python port returns the raw text and notes
  the filtering prompt, keeping the implementation dependency-free.

Dependencies:
  pip install httpx
  (optional) pip install beautifulsoup4 lxml  — improves HTML stripping
"""

from __future__ import annotations

import asyncio
import html
import logging
import re
import urllib.parse
from typing import Any

from ..tool import Tool, ToolResult, ToolUseContext

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_DESCRIPTION = """\
Fetches content from a specified URL and returns it as plain text.

Takes a URL and an optional prompt as input.  The page is fetched over
HTTP/HTTPS, converted from HTML to plain text, and returned.  If a prompt is
provided it is included in the response so you can use it to filter or
summarise the content yourself.

Usage notes:
- The URL must be a fully-formed valid URL (http:// or https://).
- HTTP URLs are automatically upgraded to HTTPS when possible.
- Content is truncated to a reasonable size to fit in the context window.
- Use this tool to retrieve documentation, web pages, or API responses.
- Results may be summarised if the content is very large.\
"""

MAX_CONTENT_CHARS = 100_000  # ~100 KB — generous but bounded

# Hard size cap on the *raw* downloaded bytes. Protects the paper-extraction
# path from textbook-scale PDFs while still allowing typical research papers
# (which are usually < 20 MB even with embedded figures).
MAX_DOWNLOAD_BYTES = 64 * 1024 * 1024  # 64 MB

# User-agent that looks like a normal browser to avoid 403s from bot filters.
_USER_AGENT = (
    "Mozilla/5.0 (compatible; ClaudeCode/1.0; +https://www.anthropic.com)"
)

_FETCH_TIMEOUT_SECS = 30.0

# ---------------------------------------------------------------------------
# HTML → plain text helpers
# ---------------------------------------------------------------------------


def _strip_html(raw: str) -> str:
    """Convert *raw* HTML to plain text.

    Tries ``BeautifulSoup`` first (better quality), falls back to a regex
    approach when the optional dependency is not installed.
    """
    try:
        from bs4 import BeautifulSoup  # type: ignore[import-untyped]

        soup = BeautifulSoup(raw, "html.parser")

        # Remove non-content elements.
        for tag in soup(["script", "style", "noscript", "iframe", "head", "nav",
                          "footer", "aside"]):
            tag.decompose()

        text = soup.get_text(separator="\n")
    except ImportError:
        # Regex-based fallback: remove tags, decode entities.
        text = re.sub(r"<[^>]+>", " ", raw)

    # Decode HTML entities (&amp; &lt; etc.).
    text = html.unescape(text)

    # Collapse whitespace: normalise runs of blank lines to at most two.
    lines = [line.strip() for line in text.splitlines()]
    cleaned: list[str] = []
    blank_run = 0
    for line in lines:
        if not line:
            blank_run += 1
            if blank_run <= 2:
                cleaned.append("")
        else:
            blank_run = 0
            cleaned.append(line)

    return "\n".join(cleaned).strip()


def _upgrade_to_https(url: str) -> str:
    """Rewrite ``http://`` to ``https://`` unless it's a localhost URL."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme == "http" and parsed.hostname not in ("localhost", "127.0.0.1",
                                                            "::1"):
        return url.replace("http://", "https://", 1)
    return url


# ---------------------------------------------------------------------------
# HTTP fetch
# ---------------------------------------------------------------------------


async def _fetch(url: str, timeout: float = _FETCH_TIMEOUT_SECS) -> tuple[str, str, bytes, str]:
    """Fetch *url* and return ``(content_text, final_url, raw_bytes, content_type)``.

    ``content_text`` is the HTML-stripped text (legacy behaviour). ``raw_bytes``
    and ``content_type`` are surfaced so callers can dispatch on the actual
    response (e.g. route PDFs through the paper extractor).

    Raises ``RuntimeError`` on non-2xx responses or network failures.
    """
    try:
        import httpx  # type: ignore[import-untyped]
    except ImportError as exc:
        raise RuntimeError(
            "httpx is required for WebFetch.  Install it with: pip install httpx"
        ) from exc

    headers = {
        "User-Agent": _USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,text/plain,application/pdf,*/*",
        "Accept-Language": "en-US,en;q=0.9",
    }

    async with httpx.AsyncClient(
        follow_redirects=True,
        timeout=timeout,
        headers=headers,
    ) as client:
        try:
            # Stream so we can enforce MAX_DOWNLOAD_BYTES without buffering
            # gigabyte-scale responses into memory first.
            async with client.stream("GET", url) as response:
                final_url = str(response.url)

                if response.status_code >= 400:
                    raise RuntimeError(
                        f"HTTP {response.status_code} {response.reason_phrase} for {url}"
                    )

                # Fast-path reject via Content-Length when the server provides it.
                cl = response.headers.get("content-length")
                if cl and cl.isdigit() and int(cl) > MAX_DOWNLOAD_BYTES:
                    raise RuntimeError(
                        f"Response size {int(cl):,} bytes exceeds the "
                        f"{MAX_DOWNLOAD_BYTES:,}-byte cap for {url}. "
                        "Try the abstract / landing page URL instead "
                        "(e.g. arxiv.org/abs/<id> rather than /pdf/<id>)."
                    )

                content_type = response.headers.get("content-type", "")

                chunks: list[bytes] = []
                total = 0
                async for chunk in response.aiter_bytes():
                    total += len(chunk)
                    if total > MAX_DOWNLOAD_BYTES:
                        raise RuntimeError(
                            f"Response exceeded the {MAX_DOWNLOAD_BYTES:,}-byte "
                            f"download cap for {url}. Try the abstract / landing "
                            "page URL instead (e.g. arxiv.org/abs/<id> rather "
                            "than /pdf/<id>)."
                        )
                    chunks.append(chunk)
                raw_bytes = b"".join(chunks)
        except httpx.TimeoutException as exc:
            raise RuntimeError(f"Request timed out after {timeout}s: {exc}") from exc
        except httpx.RequestError as exc:
            raise RuntimeError(f"Network error fetching {url}: {exc}") from exc

        try:
            raw_text = raw_bytes.decode(response.encoding or "utf-8", errors="replace")
        except (LookupError, AttributeError):
            raw_text = raw_bytes.decode("utf-8", errors="replace")

        # Convert HTML to plain text (legacy fallback used when the extractor
        # path doesn't apply).
        if "html" in content_type or raw_text.lstrip().startswith("<"):
            text = _strip_html(raw_text)
        else:
            text = raw_text

        return text, final_url, raw_bytes, content_type


# ---------------------------------------------------------------------------
# Tool
# ---------------------------------------------------------------------------


class WebFetchTool(Tool):
    """Fetch a URL and return its content as plain text."""

    name = "WebFetch"
    is_concurrency_safe = True
    is_read_only = True

    def get_description(self) -> str:
        return _DESCRIPTION

    def get_input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": (
                        "The URL to fetch content from.  Must be a fully-formed"
                        " valid URL (http:// or https://)."
                    ),
                },
                "prompt": {
                    "type": "string",
                    "description": (
                        "Optional prompt describing what information to extract"
                        " from the page.  When provided, it is included in the"
                        " response as a reminder of what you were looking for."
                    ),
                },
            },
            "required": ["url", "prompt"],
        }

    async def execute(
        self,
        tool_input: dict[str, Any],
        context: ToolUseContext,
    ) -> ToolResult:
        url: str = tool_input.get("url", "").strip()
        prompt: str = tool_input.get("prompt", "").strip()

        if not url:
            return ToolResult.error("url must not be empty.")

        # Basic URL validation.
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in ("http", "https"):
            return ToolResult.error(
                f"Unsupported URL scheme '{parsed.scheme}'.  Only http:// and"
                " https:// URLs are supported."
            )
        if not parsed.netloc:
            return ToolResult.error(f"Invalid URL: '{url}'")

        # Prefer HTTPS.
        url = _upgrade_to_https(url)

        # Respect abort signal: wrap the fetch in a task and cancel on abort.
        abort_signal = context.abort_signal

        try:
            if abort_signal is not None:
                fetch_task = asyncio.ensure_future(_fetch(url))
                abort_task = asyncio.ensure_future(abort_signal.wait())
                done, pending = await asyncio.wait(
                    {fetch_task, abort_task},
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for t in pending:
                    t.cancel()
                if abort_task in done:
                    return ToolResult(content="WebFetch aborted by user.", interrupted=True)
                text, final_url, raw_bytes, ctype = fetch_task.result()
            else:
                text, final_url, raw_bytes, ctype = await _fetch(url)
        except RuntimeError as exc:
            return ToolResult.error(str(exc))
        except Exception as exc:  # noqa: BLE001
            logger.debug("WebFetch unexpected error for %s: %s", url, exc)
            return ToolResult.error(f"Unexpected error fetching {url}: {exc}")

        # ------------------------------------------------------------------
        # Paper extraction path
        # ------------------------------------------------------------------
        # If the response looks like a PDF, OR we're configured with a
        # papers_dir (a master run wants every paper persisted), route the
        # bytes through the shared extractor so future fetches of the same
        # paper hit the on-disk markdown instead of re-downloading.
        try:
            from .. import paper_extract as _pe

            cached = _pe.get_saved(final_url) or _pe.get_saved(url)
            if cached is not None:
                rel = cached.md_path
                note = (
                    f"\n\n[Reused cached markdown: {rel} "
                    f"(status={cached.status})]"
                )
                return ToolResult(content=cached.display() + note)

            head = raw_bytes[:8] if raw_bytes else b""
            is_pdf = head.startswith(b"%PDF-") or "pdf" in (ctype or "").lower()
            papers_dir = context.options.get("papers_dir") if context else None
            if papers_dir:
                from pathlib import Path as _Path
                papers_dir = _Path(papers_dir) if not isinstance(papers_dir, _Path) else papers_dir
                _pe.set_papers_dir(papers_dir)

            # Only persist to papers/ when this looks like an actual paper:
            #   - the response is a PDF, OR
            #   - the URL host is a known paper / preprint / publisher.
            # This stops generic API responses, blog posts, and tool docs
            # from cluttering the papers folder.
            is_paper_host = _pe.looks_like_paper_url(final_url) or _pe.looks_like_paper_url(url)
            should_convert = is_pdf or is_paper_host
            if should_convert:
                # Try to get a title hint from S2 if available.
                title = None
                try:
                    from .. import util_s2 as _s2
                    rec = _s2.get_record(final_url) or _s2.get_record(url)
                    if rec:
                        title = rec.get("title")
                except Exception:  # noqa: BLE001
                    rec = None

                # The master injects an async validator via context.options
                # so the extractor can flag broken extractions.
                validator = (context.options or {}).get("paper_validator") if context else None
                hint_extra = (context.options or {}).get("paper_hint") if context else ""
                if prompt:
                    hint_extra = (hint_extra + " | " if hint_extra else "") + f"prompt={prompt}"

                result = await _pe.save_paper(
                    raw_bytes, ctype, final_url,
                    title=title, validator=validator,
                    validator_hint=hint_extra or "",
                )
                # Also register under the request URL if it differs.
                if url != final_url:
                    _pe.register_existing(
                        url, result.md_path, result.md_text,
                        kind=result.kind, status=result.status, note=result.note,
                    )

                md_out = result.display()
                truncated = False
                if len(md_out) > MAX_CONTENT_CHARS:
                    md_out = md_out[:MAX_CONTENT_CHARS]
                    truncated = True
                tail = (
                    f"\n\n[Saved full text to {result.md_path} "
                    f"(status={result.status}; kind={result.kind}). "
                    "Open it with the Read tool for figures.]"
                )
                if truncated:
                    tail = (
                        f"\n\n[Content truncated to {MAX_CONTENT_CHARS:,} characters; "
                        f"full markdown at {result.md_path}.]"
                    )
                parts: list[str] = []
                if final_url != url:
                    parts.append(f"URL (after redirects): {final_url}\n")
                if prompt:
                    parts.append(f"Prompt: {prompt}\n")
                parts.append(md_out)
                parts.append(tail)
                return ToolResult(content="".join(parts))
        except ImportError:
            pass
        except Exception as exc:  # noqa: BLE001
            logger.debug("WebFetch paper-extract path failed for %s: %s", url, exc)
            # Fall through to legacy HTML-stripping behaviour.

        # Truncate to a reasonable size.
        truncated = False
        if len(text) > MAX_CONTENT_CHARS:
            text = text[:MAX_CONTENT_CHARS]
            truncated = True

        # Build response.
        parts: list[str] = []
        if final_url != url:
            parts.append(f"URL (after redirects): {final_url}\n")
        if prompt:
            parts.append(f"Prompt: {prompt}\n")
        parts.append(text)
        if truncated:
            parts.append(
                f"\n\n[Content truncated to {MAX_CONTENT_CHARS:,} characters."
                " Use a more specific URL or prompt to narrow the content.]"
            )

        return ToolResult(content="".join(parts))

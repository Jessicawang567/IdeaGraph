"""
paper_extract.py — fetch-agnostic paper → markdown extractor.

Used by every code path that downloads a paper (master prefetch, WebFetch
tool, and any future fetcher). Responsibilities:

  1. Detect content kind from the *fetched bytes* (magic-byte sniff +
     HTTP Content-Type as a hint). Never guesses from the URL.
  2. Convert PDF → markdown (one ``## Page N`` section per page) using
     ``pypdf``; extract embedded raster images via ``page.images`` into
     ``<name>_assets/`` and reference them by **relative path** so the
     consuming agent can open them on demand with the Read tool.
  3. Convert HTML → markdown via ``markdownify`` (falls back to a plain
     text strip if the lib is unavailable).
  4. Idempotent registry: keyed by canonical URL. A second call for the
     same paper returns the cached path without re-parsing / re-fetching.
  5. Optional ``validator`` hook (master injects an AI sanity-check). If
     the verdict is ``junk``, the extractor records the status on the
     SaveResult; callers decide the fallback policy.

Naming: prefers a slugified ``title`` (from an S2 record or caller),
falls back to the arXiv id parsed from the URL, then to a short URL hash.

Only ``normalize_to_fulltext`` does any *URL* rewriting — purely to swap
arXiv ``/abs/<id>`` for ``/pdf/<id>`` and to prefer an S2 ``openAccessPdf``
link when present. Detection of what came back is still done from bytes.

Dependencies:
  pip install pypdf Pillow markdownify
"""

from __future__ import annotations

import hashlib
import io
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional
from urllib.parse import urlparse

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Module state
# ---------------------------------------------------------------------------

# canonical-url → markdown path. Populated on first save; reused thereafter.
_registry: dict[str, "SaveResult"] = {}

# Where new papers get written. Set once per run by the master (or defaults
# to "<cwd>/papers" inside the WebFetch tool when running standalone).
_papers_dir: Optional[Path] = None

# Optional default validator installed by the master. Used when callers
# don't pass an explicit ``validator=`` argument to ``save_paper``.
_default_validator: Optional["ValidatorFn"] = None


def set_papers_dir(path: Path) -> None:
    """Set the directory new ``.md`` papers should be written to.

    Idempotent; safe to call multiple times. Creates the directory.
    """
    global _papers_dir
    _papers_dir = Path(path)
    _papers_dir.mkdir(parents=True, exist_ok=True)


def set_default_validator(fn: Optional["ValidatorFn"]) -> None:
    """Install a module-level default validator (used when no explicit one)."""
    global _default_validator
    _default_validator = fn


def get_papers_dir() -> Optional[Path]:
    return _papers_dir


def get_markdown_path(url: str) -> Optional[Path]:
    """Return the cached markdown path for ``url``, or None."""
    entry = _registry.get(_registry_key(url))
    return entry.md_path if entry else None


def get_saved(url: str) -> Optional["SaveResult"]:
    """Return the full cached SaveResult for ``url``, or None."""
    return _registry.get(_registry_key(url))


def clear_registry() -> None:
    _registry.clear()


# ---------------------------------------------------------------------------
# Public types
# ---------------------------------------------------------------------------


@dataclass
class SaveResult:
    md_path: Path
    md_text: str
    kind: str  # "pdf" | "html" | "text"
    status: str  # "ok" | "suspect" | "junk" | "failed"
    note: str = ""  # human-readable note (e.g. validator reason)

    def display(self) -> str:
        """Markdown text plus a soft banner if the conversion is suspect."""
        if self.status in ("ok",):
            return self.md_text
        banner = (
            f"> \u26a0 Extraction status: **{self.status}**"
            + (f" — {self.note}" if self.note else "")
            + "\n\n"
        )
        return banner + self.md_text


# Validator signature: takes (title, md_text, hint) returns ("ok"|"junk"|"suspect", reason).
ValidatorFn = Callable[[str, str, str], Awaitable[tuple[str, str]]]


# ---------------------------------------------------------------------------
# URL helpers
# ---------------------------------------------------------------------------

_ARXIV_ABS_RE = re.compile(
    r"^(https?://(?:www\.)?arxiv\.org)/abs/([0-9]{4}\.[0-9]{4,6}(?:v\d+)?)/?$",
    re.IGNORECASE,
)
_ARXIV_ID_RE = re.compile(
    r"arxiv\.org/(?:abs|pdf)/([0-9]{4}\.[0-9]{4,6})(?:v\d+)?",
    re.IGNORECASE,
)


def normalize_to_fulltext(url: str, s2_record: Optional[dict[str, Any]] = None) -> str:
    """Rewrite ``url`` to prefer the full paper over an abstract page.

    - If an S2 record carries ``openAccessPdf.url`` → use it.
    - If the URL is ``arxiv.org/abs/<id>`` → swap to ``arxiv.org/pdf/<id>``.
    - Otherwise return ``url`` unchanged.
    """
    if s2_record:
        oa = (s2_record.get("openAccessPdf") or {}).get("url") or ""
        if oa:
            return oa
    m = _ARXIV_ABS_RE.match(url.strip())
    if m:
        return f"{m.group(1)}/pdf/{m.group(2)}"
    return url


def _arxiv_id(url: str) -> str:
    m = _ARXIV_ID_RE.search(url or "")
    return m.group(1) if m else ""


def _registry_key(url: str) -> str:
    """Stable key: collapse arxiv abs/pdf variants and strip version suffix."""
    if not url:
        return ""
    aid = _arxiv_id(url)
    if aid:
        return f"arxiv:{aid}"
    return url.split("#", 1)[0].rstrip("/")


# ---------------------------------------------------------------------------
# Naming
# ---------------------------------------------------------------------------

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _slug(text: str, max_len: int = 80) -> str:
    s = _SLUG_RE.sub("-", (text or "").lower()).strip("-")
    return s[:max_len].rstrip("-") if s else ""


def _pick_name(url: str, title: Optional[str]) -> str:
    """Pick a filesystem-safe slug for a paper.

    Priority:
      1. arXiv id ``arxiv-<id>`` — universally unambiguous when present.
      2. Slugified title.
      3. ``<host>-<sha1[:10]>`` — opaque but stable last resort.
    """
    aid = _arxiv_id(url)
    if aid:
        return f"arxiv-{aid}"
    if title:
        s = _slug(title)
        if s:
            return s
    h = hashlib.sha1((url or "").encode("utf-8")).hexdigest()[:10]
    host = urlparse(url).netloc.replace(".", "-") if url else "paper"
    return f"{host}-{h}"


# ---------------------------------------------------------------------------
# Title sniffing (used when caller doesn't pass an explicit title)
# ---------------------------------------------------------------------------


def _sniff_pdf_title(pdf_bytes: bytes) -> str:
    """Best-effort: return the PDF document title from its metadata, or ''."""
    try:
        from pypdf import PdfReader  # type: ignore[import-untyped]
        r = PdfReader(io.BytesIO(pdf_bytes))
        meta = r.metadata or {}
        title = (meta.get("/Title") or getattr(meta, "title", "") or "").strip()
        # Skip junky/generic titles often left by LaTeX templates.
        if title and title.lower() not in ("untitled", "microsoft word", "pdf"):
            return title
    except Exception:  # noqa: BLE001
        pass
    return ""


_HTML_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)


def _sniff_html_title(html: str) -> str:
    m = _HTML_TITLE_RE.search(html or "")
    if not m:
        return ""
    import html as _h
    t = _h.unescape(m.group(1)).strip()
    return re.sub(r"\s+", " ", t)[:200]


# ---------------------------------------------------------------------------
# Paper-host heuristic — used by WebFetch to decide whether to persist HTML
# ---------------------------------------------------------------------------

_PAPER_HOST_SUBSTRINGS = (
    "arxiv.org", "biorxiv.org", "medrxiv.org",
    "doi.org", "semanticscholar.org",
    "openreview.net", "papers.nips.cc", "proceedings.mlr.press",
    "aclanthology.org", "dl.acm.org", "ieeexplore.ieee.org",
    "link.springer.com", "nature.com", "science.org", "sciencedirect.com",
    "jmlr.org", "jstor.org", "researchgate.net",
)


def looks_like_paper_url(url: str) -> bool:
    """Heuristic: is ``url`` plausibly a research paper landing or PDF?"""
    if not url:
        return False
    u = url.lower()
    if u.endswith(".pdf"):
        return True
    host = urlparse(u).netloc
    return any(s in host for s in _PAPER_HOST_SUBSTRINGS)


# ---------------------------------------------------------------------------
# Detection (bytes-first)
# ---------------------------------------------------------------------------


def _detect_kind(content: bytes, content_type: str) -> str:
    """Return one of ``"pdf"`` | ``"html"`` | ``"text"``.

    Magic bytes win over Content-Type when they disagree (servers lie).
    """
    head = content[:8] if content else b""
    if head.startswith(b"%PDF-"):
        return "pdf"
    ct = (content_type or "").lower()
    if "pdf" in ct and len(content) > 4:
        # Header says PDF but no %PDF- magic — likely an error page.
        # Fall through to HTML/text classification.
        pass
    if b"<html" in content[:2048].lower() or b"<!doctype html" in content[:2048].lower():
        return "html"
    if "html" in ct or "xml" in ct:
        return "html"
    return "text"


# ---------------------------------------------------------------------------
# PDF → markdown
# ---------------------------------------------------------------------------


def _pdf_to_markdown(
    pdf_bytes: bytes,
    out_dir: Path,
    name: str,
    *,
    source_url: str,
    title: Optional[str],
) -> tuple[str, int, int]:
    """Convert ``pdf_bytes`` → markdown string. Writes images alongside.

    Returns ``(markdown, page_count, image_count)``.
    """
    try:
        from pypdf import PdfReader  # type: ignore[import-untyped]
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError(
            "pypdf is required for PDF extraction. Install: pip install pypdf"
        ) from exc

    reader = PdfReader(io.BytesIO(pdf_bytes))

    assets_dir = out_dir / f"{name}_assets"
    parts: list[str] = []
    header_title = title or name
    parts.append(f"# {header_title}\n")
    parts.append(f"_Source:_ <{source_url}>\n")
    parts.append("")

    image_count = 0
    page_count = len(reader.pages)

    for idx, page in enumerate(reader.pages, start=1):
        parts.append(f"## Page {idx}\n")
        # Text
        try:
            text = page.extract_text() or ""
        except Exception as exc:  # noqa: BLE001
            text = ""
            parts.append(f"<!-- page {idx} text extraction failed: {exc} -->")
        text = text.strip()
        if text:
            parts.append(text)

        # Embedded raster images (best-effort).
        try:
            page_images = list(getattr(page, "images", []) or [])
        except Exception:  # noqa: BLE001
            page_images = []

        for img_i, img in enumerate(page_images, start=1):
            try:
                assets_dir.mkdir(parents=True, exist_ok=True)
                # pypdf ImageFile exposes .name (with extension) and .data.
                ext = Path(getattr(img, "name", "") or "").suffix.lower() or ".png"
                if ext not in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tiff"):
                    ext = ".png"
                fname = f"p{idx}_img{img_i}{ext}"
                (assets_dir / fname).write_bytes(img.data)
                rel = f"{name}_assets/{fname}"
                parts.append(f"\n![p{idx} fig{img_i}]({rel})\n")
                image_count += 1
            except Exception as exc:  # noqa: BLE001
                parts.append(f"\n<!-- image p{idx}/{img_i} skipped: {exc} -->\n")
        parts.append("")  # blank line between pages

    return "\n".join(parts).rstrip() + "\n", page_count, image_count


# ---------------------------------------------------------------------------
# HTML → markdown
# ---------------------------------------------------------------------------


def _html_to_markdown(
    html: str,
    *,
    source_url: str,
    title: Optional[str],
) -> str:
    """Convert an HTML string to markdown.

    Uses ``markdownify`` when available, otherwise falls back to the same
    BeautifulSoup-based stripping that ``web_fetch._strip_html`` does.
    """
    header_title = title or urlparse(source_url).netloc or "Document"
    header = f"# {header_title}\n\n_Source:_ <{source_url}>\n\n"

    try:
        from markdownify import markdownify as _md  # type: ignore[import-untyped]
        body = _md(html, heading_style="ATX", strip=["script", "style", "noscript"])
        body = re.sub(r"\n{3,}", "\n\n", body).strip()
        return header + body + "\n"
    except ImportError:
        pass

    # Fallback: text strip via bs4 → regex.
    try:
        from bs4 import BeautifulSoup  # type: ignore[import-untyped]

        soup = BeautifulSoup(html, "html.parser")
        for tag in soup(["script", "style", "noscript", "iframe", "head"]):
            tag.decompose()
        text = soup.get_text(separator="\n")
    except ImportError:
        text = re.sub(r"<[^>]+>", " ", html)

    import html as _h
    text = _h.unescape(text)
    lines = [ln.strip() for ln in text.splitlines()]
    cleaned: list[str] = []
    blank = 0
    for ln in lines:
        if not ln:
            blank += 1
            if blank <= 2:
                cleaned.append("")
        else:
            blank = 0
            cleaned.append(ln)
    return header + "\n".join(cleaned).strip() + "\n"


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------


async def save_paper(
    content: bytes,
    content_type: str,
    url: str,
    *,
    out_dir: Optional[Path] = None,
    title: Optional[str] = None,
    validator: Optional[ValidatorFn] = None,
    validator_hint: str = "",
) -> SaveResult:
    """Persist ``content`` as ``<name>.md`` under ``out_dir`` and register it.

    Idempotent: if the URL is already in the registry, returns the cached
    SaveResult immediately without re-parsing or re-validating.

    Parameters
    ----------
    content
        Raw bytes from the HTTP response.
    content_type
        The HTTP Content-Type header (used only as a hint; magic bytes win).
    url
        The fetched URL. Stored in the markdown header as the source.
    out_dir
        Directory to write into. Falls back to the module-level papers dir,
        then to ``Path.cwd() / "papers"``.
    title
        Optional human-readable title (e.g. from an S2 record). Used for
        the filename slug and the markdown H1.
    validator
        Optional async callback invoked with ``(title, md_text, hint)`` →
        ``(verdict, reason)``. ``verdict`` is one of ``"ok"`` | ``"suspect"``
        | ``"junk"``. The extractor only records the result on the
        SaveResult; the caller decides the fallback policy.
    validator_hint
        Any extra free-text context the validator should consider (e.g. the
        search query, S2 tldr, venue/year). Passed through unchanged.
    """
    # 1. Registry short-circuit — never re-fetch / re-parse / re-validate.
    key = _registry_key(url)
    cached = _registry.get(key)
    if cached and cached.md_path.exists():
        return cached

    # 2. Resolve output dir.
    target = out_dir or _papers_dir or (Path.cwd() / "papers")
    target.mkdir(parents=True, exist_ok=True)

    # 3. Pick a name and check the on-disk file too (in case a previous run
    #    wrote it but the in-memory registry was cleared).
    name = _pick_name(url, title)
    md_path = target / f"{name}.md"
    if md_path.exists() and not cached:
        try:
            existing_text = md_path.read_text(encoding="utf-8")
            result = SaveResult(
                md_path=md_path,
                md_text=existing_text,
                kind="pdf" if "## Page 1" in existing_text else "html",
                status="ok",
                note="reused existing file on disk",
            )
            _registry[key] = result
            return result
        except OSError:
            pass

    # 4. Detect kind from bytes.
    kind = _detect_kind(content, content_type)

    # 4b. Sniff a title from the bytes if the caller didn't give us one.
    #     This is what lets the agent's WebFetch (no S2 record handy) still
    #     land on a recognisable filename instead of a host-hash.
    effective_title = title
    if not effective_title:
        if kind == "pdf":
            effective_title = _sniff_pdf_title(content)
        elif kind == "html":
            try:
                effective_title = _sniff_html_title(content.decode("utf-8", errors="replace"))
            except Exception:  # noqa: BLE001
                effective_title = ""

    # Recompute name now that we may have a title.
    name = _pick_name(url, effective_title)
    md_path = target / f"{name}.md"
    # Re-check the on-disk cache under the (possibly better) name.
    if md_path.exists():
        try:
            existing_text = md_path.read_text(encoding="utf-8")
            result = SaveResult(
                md_path=md_path,
                md_text=existing_text,
                kind="pdf" if "## Page 1" in existing_text else "html",
                status="ok",
                note="reused existing file on disk",
            )
            _registry[key] = result
            return result
        except OSError:
            pass

    # 5. Convert.
    try:
        if kind == "pdf":
            md_text, _pages, _imgs = _pdf_to_markdown(
                content, target, name, source_url=url, title=effective_title,
            )
        else:
            try:
                html_str = content.decode("utf-8", errors="replace")
            except Exception:  # noqa: BLE001
                html_str = ""
            if kind == "html":
                md_text = _html_to_markdown(html_str, source_url=url, title=effective_title)
            else:
                # Plain text or unknown — wrap as-is.
                hdr = f"# {effective_title or name}\n\n_Source:_ <{url}>\n\n"
                md_text = hdr + html_str
    except Exception as exc:  # noqa: BLE001
        logger.warning("paper_extract: conversion failed for %s: %s", url, exc)
        md_text = f"# {effective_title or name}\n\n_Source:_ <{url}>\n\n<!-- extraction failed: {exc} -->\n"
        result = SaveResult(
            md_path=md_path, md_text=md_text, kind=kind, status="failed",
            note=f"conversion error: {exc}",
        )
        md_path.write_text(md_text, encoding="utf-8")
        _registry[key] = result
        return result

    # 6. Write to disk.
    md_path.write_text(md_text, encoding="utf-8")

    # 7. Validate (optional).
    status = "ok"
    note = ""
    effective_validator = validator if validator is not None else _default_validator
    if effective_validator is not None:
        try:
            verdict, reason = await effective_validator(effective_title or name, md_text, validator_hint)
            verdict = (verdict or "ok").lower().strip()
            if verdict not in ("ok", "junk", "suspect"):
                verdict = "suspect"
            status = verdict
            note = reason or ""
        except Exception as exc:  # noqa: BLE001
            logger.debug("paper_extract: validator failed for %s: %s", url, exc)
            status = "suspect"
            note = f"validator error: {exc}"

    result = SaveResult(md_path=md_path, md_text=md_text, kind=kind, status=status, note=note)
    _registry[key] = result
    return result


def register_existing(url: str, md_path: Path, md_text: str, *, kind: str = "html",
                       status: str = "ok", note: str = "") -> SaveResult:
    """Manually inject a SaveResult (used by fallback flows)."""
    result = SaveResult(md_path=md_path, md_text=md_text, kind=kind, status=status, note=note)
    _registry[_registry_key(url)] = result
    return result

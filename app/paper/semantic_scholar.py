"""
Semantic Scholar API citation verification.

Queries the free Semantic Scholar Graph API (no key required) to retrieve
verified bibliographic metadata for papers identified in the uploaded corpus.

Features:
  - Extracts arXiv IDs and constructs smart search queries from filenames.
  - Local JSON caching in data/citation_cache.json — no duplicate API hits.
  - Graceful offline fallback: returns None on any network/timeout failure.
  - Fully safe to call in 100% offline mode — no exceptions will propagate.
"""

from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# ─── Paths ────────────────────────────────────────────────────────────────────

try:
    from app.config import DOCS_DIR
    CACHE_PATH = Path(DOCS_DIR).parent / "citation_cache.json"
except Exception:
    CACHE_PATH = Path("data/citation_cache.json")

# ─── API Settings ─────────────────────────────────────────────────────────────

_S2_BASE = "https://api.semanticscholar.org/graph/v1"
_FIELDS = "title,authors,year,venue,externalIds,publicationTypes"
_TIMEOUT = 5.0   # seconds — fail fast to keep pipeline snappy
_RATE_DELAY = 0.5  # seconds between API calls (S2 limit: 100 req/5 min)

# ─── In-memory cache layer (per-process) ──────────────────────────────────────

_memory_cache: dict[str, dict | None] = {}
_cache_loaded: bool = False


def _load_cache() -> dict[str, Any]:
    """Load the persisted JSON cache from disk, or return empty dict."""
    global _cache_loaded
    if _cache_loaded:
        return {}
    _cache_loaded = True
    try:
        if CACHE_PATH.exists():
            return json.loads(CACHE_PATH.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.debug("Citation cache load failed: %s", exc)
    return {}


def _save_cache(cache: dict[str, Any]) -> None:
    """Persist cache back to disk, silently ignoring write errors."""
    try:
        CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        CACHE_PATH.write_text(
            json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except Exception as exc:
        logger.debug("Citation cache save failed: %s", exc)


# ─── ID / Query Extraction ────────────────────────────────────────────────────

_ARXIV_FILE_RE = re.compile(r"^(\d{4}\.\d{4,5})(?:v\d+)?\.pdf$", re.I)
_ARXIV_ID_RE = re.compile(r"(\d{4}\.\d{4,5})(?:v\d+)?", re.I)


def _extract_arxiv_id(filename: str) -> str | None:
    """Return arXiv ID string (e.g. '2106.06047') from a filename, or None."""
    base = Path(filename).name
    m = _ARXIV_FILE_RE.match(base)
    if m:
        return m.group(1)
    m = _ARXIV_ID_RE.search(base)
    return m.group(1) if m else None


def _filename_to_query(filename: str) -> str:
    """
    Turn a non-arXiv PDF filename into a readable search query.
    Example: 'federated_learning_healthcare_2021.pdf' → 'federated learning healthcare'
    """
    base = Path(filename).stem
    # Strip year-like tokens and version numbers
    cleaned = re.sub(r"\b(19|20)\d{2}\b", "", base)
    cleaned = re.sub(r"\bv\d+\b", "", cleaned, flags=re.I)
    # Replace underscores, hyphens with spaces
    cleaned = re.sub(r"[_\-]+", " ", cleaned)
    # Strip leading author fragment (e.g. "smith2021_")
    cleaned = re.sub(r"^[a-zA-Z]{2,15}\s+", "", cleaned, count=1)
    return " ".join(cleaned.split())[:120]


# ─── API Calls ────────────────────────────────────────────────────────────────

def _fetch_by_arxiv_id(arxiv_id: str) -> dict | None:
    """Direct paper lookup by arXiv ID via S2 API."""
    try:
        import requests
        url = f"{_S2_BASE}/paper/arXiv:{arxiv_id}"
        resp = requests.get(url, params={"fields": _FIELDS}, timeout=_TIMEOUT)
        if resp.status_code == 200:
            return resp.json()
        logger.debug("S2 arXiv lookup %s returned %s", arxiv_id, resp.status_code)
    except Exception as exc:
        logger.debug("S2 arXiv fetch failed (%s): %s", arxiv_id, exc)
    return None


def _fetch_by_search(query: str) -> dict | None:
    """Search S2 by title query, return the best matching paper."""
    if not query.strip():
        return None
    try:
        import requests
        url = f"{_S2_BASE}/paper/search"
        params = {"query": query, "fields": _FIELDS, "limit": 1}
        resp = requests.get(url, params=params, timeout=_TIMEOUT)
        if resp.status_code == 200:
            data = resp.json()
            papers = data.get("data", [])
            if papers:
                return papers[0]
        logger.debug("S2 search '%s' returned %s", query[:40], resp.status_code)
    except Exception as exc:
        logger.debug("S2 search failed ('%s'): %s", query[:40], exc)
    return None


# ─── Metadata Formatting ──────────────────────────────────────────────────────

def _format_authors(authors: list[dict]) -> str:
    """
    Format author list in IEEE style.
    Up to 3 authors listed; beyond that append 'et al.'
    """
    if not authors:
        return "Unknown"
    names = []
    for a in authors[:4]:
        name = a.get("name", "").strip()
        if name:
            # Convert "Firstname Lastname" → "F. Lastname"
            parts = name.split()
            if len(parts) >= 2:
                initials = ". ".join(p[0] for p in parts[:-1] if p) + "."
                name = f"{initials} {parts[-1]}"
            names.append(name)
    if len(authors) > 3:
        return ", ".join(names[:3]) + " et al."
    return ", ".join(names)


def _normalize_result(raw: dict, filename: str) -> dict:
    """Turn a raw S2 API result into our standard metadata dict."""
    authors = _format_authors(raw.get("authors") or [])
    year = str(raw.get("year") or "n.d.")
    title = (raw.get("title") or "").strip() or "Title unavailable"
    venue = (raw.get("venue") or "").strip()
    arxiv_id = (raw.get("externalIds") or {}).get("ArXiv", "")

    return {
        "authors": authors,
        "year": year,
        "title": title,
        "venue": venue,
        "arxiv_id": arxiv_id,
        "filename": filename,
        "verified": True,
    }


# ─── Public API ───────────────────────────────────────────────────────────────

def lookup_citation(filename: str) -> dict | None:
    """
    Retrieve verified citation metadata for a corpus filename.

    Strategy:
      1. Check in-memory cache (instant).
      2. Check persistent JSON cache on disk (fast).
      3. Try Semantic Scholar API — arXiv ID lookup first, then keyword search.
      4. Persist the result (or explicit None sentinel) to disk cache.
      5. On ANY network/timeout failure → return None (offline fallback).

    Returns:
      dict with keys: authors, year, title, venue, arxiv_id, filename, verified=True
      OR None if lookup failed / offline / paper not found.
    """
    key = filename.lower()

    # 1. In-memory hit
    if key in _memory_cache:
        return _memory_cache[key]

    # 2. Persistent disk cache
    disk_cache = _load_cache()
    if key in disk_cache:
        result = disk_cache[key]  # May be None (stored miss)
        _memory_cache[key] = result
        return result

    # 3. API lookup
    raw: dict | None = None
    arxiv_id = _extract_arxiv_id(filename)

    if arxiv_id:
        raw = _fetch_by_arxiv_id(arxiv_id)
        time.sleep(_RATE_DELAY)
    else:
        query = _filename_to_query(filename)
        if query:
            raw = _fetch_by_search(query)
            time.sleep(_RATE_DELAY)

    # 4. Normalize and cache
    result = _normalize_result(raw, filename) if raw else None
    _memory_cache[key] = result
    disk_cache[key] = result
    _save_cache(disk_cache)

    if result:
        logger.info("S2 verified: '%s' → '%s' (%s)", filename, result["title"][:60], result["year"])
    else:
        logger.debug("S2 no result for: %s", filename)

    return result


def format_verified_reference(index: int, filename: str) -> str | None:
    """
    Attempt to format a complete IEEE-style reference using verified S2 metadata.

    Returns a formatted string like:
      [1] J. Doe, R. Smith. "Deep Learning for NLP." EMNLP, 2023.
    Or None if verification failed (caller should use fallback).
    """
    meta = lookup_citation(filename)
    if not meta:
        return None

    title = meta["title"]
    authors = meta["authors"]
    year = meta["year"]
    venue = meta.get("venue", "")
    arxiv_id = meta.get("arxiv_id", "")

    venue_part = f" {venue}," if venue else ""
    arxiv_part = f" arXiv:{arxiv_id}." if arxiv_id and not venue else "."

    return (
        f"[{index}] {authors}, \"{title}.\"{venue_part} {year}{arxiv_part}"
    )


def clear_cache() -> None:
    """Clear both in-memory and on-disk citation caches. Useful for testing."""
    global _memory_cache, _cache_loaded
    _memory_cache = {}
    _cache_loaded = False
    try:
        if CACHE_PATH.exists():
            CACHE_PATH.unlink()
    except Exception:
        pass

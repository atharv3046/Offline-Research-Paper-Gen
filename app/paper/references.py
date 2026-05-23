"""
Build formatted References from indexed PDF filenames and corpus metadata.
Supports arXiv-style IDs, numbered citations in order of first appearance,
and optional Semantic Scholar API verification for high-fidelity metadata.
"""

from __future__ import annotations

import re
from typing import Any

from app.paper.arxiv_metadata import ARXIV_METADATA, format_arxiv_reference

# Semantic Scholar verification — imported lazily so offline mode never breaks
_s2_available: bool | None = None  # None = not yet probed


def _try_s2_format(index: int, source: str) -> str | None:
    """
    Attempt to format a reference using live Semantic Scholar API data.
    Returns None on any failure (network error, offline, not found, etc.).
    """
    global _s2_available
    # If we already know S2 is unreachable in this session, skip immediately.
    if _s2_available is False:
        return None
    try:
        from app.paper.semantic_scholar import format_verified_reference
        result = format_verified_reference(index, source)
        _s2_available = True   # At least one call succeeded
        return result
    except Exception:
        _s2_available = False  # Mark offline for the rest of this session
        return None

ARXIV_ID_PATTERN = re.compile(
    r"(?:arxiv[:\s_]*|/)?(?P<id>\d{4}\.\d{4,5})(?:v\d+)?",
    re.IGNORECASE,
)
INLINE_CITE_PATTERN = re.compile(
    r"\[([^\]]+\.(?:pdf|txt|md)|arxiv[:\s]*\d{4}\.\d{4,5}(?:v\d+)?)\]",
    re.IGNORECASE,
)
RAW_ARXIV_FILE = re.compile(r"^(\d{4}\.\d{5})(?:v\d+)?\.pdf$", re.I)


def _parse_arxiv_id(source: str) -> str | None:
    base = source.replace("\\", "/").split("/")[-1]
    m = RAW_ARXIV_FILE.match(base)
    if m:
        return m.group(1)
    m = ARXIV_ID_PATTERN.search(base)
    return m.group("id") if m else None


def _parse_filename(source: str) -> dict[str, str]:
    """Infer bibliographic fields from PDF filename patterns."""
    base = source.replace(".pdf", "").replace(".txt", "").replace(".md", "")
    arxiv_id = _parse_arxiv_id(source)

    year = "n.d."
    if arxiv_id:
        year_m = re.search(r"(?<![\d.])(19|20)\d{2}(?!\.\d)", base)
        if year_m and year_m.group(0) not in (arxiv_id[:4], arxiv_id.split(".")[0]):
            year = year_m.group(0)
    else:
        year_m = re.search(r"(19|20)\d{2}", base)
        year = year_m.group(0) if year_m else "n.d."

    author_m = re.match(r"^([a-zA-Z]+)\d{4}", base)
    if author_m:
        author_name = author_m.group(1).capitalize()
        authors = f"{author_name} et al."
    else:
        parts = re.split(r"[_\-\s]+", base)
        authors = " ".join(p.capitalize() for p in parts[:2]) if parts else "Unknown"

    if arxiv_id:
        title = "Title unavailable from filename metadata"
    else:
        title_part = re.sub(r"^[a-zA-Z]+\d{4}[_\-]?", "", base)
        title_part = re.sub(r"(19|20)\d{2}", "", title_part)
        title_part = re.sub(r"(?:v\d+)?$", "", title_part)
        title = title_part.replace("_", " ").replace("-", " ").strip().title()
        if not title:
            title = "Title unavailable from filename metadata"

    return {
        "authors": authors,
        "year": year,
        "title": title,
        "filename": source,
        "arxiv_id": arxiv_id or "",
    }


def format_reference_entry(index: int, source: str) -> str:
    """
    Format a single bibliography line.

    Lookup priority:
      1. Semantic Scholar API (verified live metadata, cached locally).
      2. Hard-coded ARXIV_METADATA dict (curated offline fallback).
      3. Filename-parsing heuristics (always-available final fallback).
    """
    # 1. Try Semantic Scholar verification (online, non-blocking fallback)
    s2_entry = _try_s2_format(index, source)
    if s2_entry:
        return s2_entry

    # 2. Offline fallback: hard-coded arXiv metadata or filename parsing
    meta = _parse_filename(source)
    if meta["arxiv_id"]:
        if meta["arxiv_id"] in ARXIV_METADATA:
            return format_arxiv_reference(meta["arxiv_id"], index)
        if meta["title"] != "Title unavailable from filename metadata":
            return (
                f"[{index}] {meta['authors']} \"{meta['title']}.\" "
                f"ArXiv preprint arXiv:{meta['arxiv_id']} ({meta['year']})."
            )
        return format_arxiv_reference(meta["arxiv_id"], index)

    # 3. Generic filename-parsed entry
    return (
        f"[{index}] {meta['authors']} \"{meta['title']}.\" "
        f"Local research corpus ({meta['year']}). "
        f"[Corpus document: {meta['filename']}]"
    )


def collect_citation_order(paper: str, sources: list[str]) -> list[str]:
    """Order sources by first inline [filename] appearance in the paper."""
    known = {s.lower(): s for s in sources}
    ordered: list[str] = []
    seen: set[str] = set()

    for match in INLINE_CITE_PATTERN.finditer(paper):
        raw = match.group(1).strip()
        key = raw.lower()
        if key in seen:
            continue
        if key in known:
            ordered.append(known[key])
            seen.add(key)
            continue
        for src in sources:
            if src.lower() == key or key in src.lower():
                if src.lower() not in seen:
                    ordered.append(src)
                    seen.add(src.lower())
                break

    for src in sorted(sources):
        if src.lower() not in seen:
            ordered.append(src)
    return ordered


def replace_inline_citations_with_numbers(paper: str, ordered_sources: list[str]) -> str:
    """Replace [filename.pdf] with [N] matching bibliography order."""
    src_to_num = {s: i + 1 for i, s in enumerate(ordered_sources)}

    def _repl(match: re.Match[str]) -> str:
        raw = match.group(1).strip()
        for src, num in src_to_num.items():
            if raw.lower() == src.lower() or raw.lower() in src.lower():
                return f"[{num}]"
        arxiv = _parse_arxiv_id(raw)
        if arxiv:
            for src, num in src_to_num.items():
                if arxiv in src:
                    return f"[{num}]"
        return match.group(0)

    return INLINE_CITE_PATTERN.sub(_repl, paper)


def build_references_section(sources: list[str], paper: str | None = None) -> str:
    """Programmatic References section — numbered, arXiv-aware."""
    if not sources:
        return "## References\n\nNo uploaded sources were indexed in the knowledge base."

    ordered = collect_citation_order(paper, sources) if paper else list(dict.fromkeys(sources))

    lines = ["## References", ""]
    for i, src in enumerate(ordered, 1):
        lines.append(format_reference_entry(i, src))
    return "\n".join(lines)


def build_numbered_paper_and_references(
    paper: str, sources: list[str]
) -> tuple[str, str]:
    """Renumber inline cites and build References in appearance order."""
    ordered = collect_citation_order(paper, sources)
    body = replace_inline_citations_with_numbers(paper, ordered)
    refs = build_references_section(ordered, paper=body)
    return body, refs


def extract_verbatim_metrics(passages: list[dict[str, Any]]) -> str:
    """
    Pull numeric claims ONLY from retrieved text for Results section grounding.
    """
    if not passages:
        return (
            "NO NUMERIC METRICS FOUND IN UPLOADED CORPUS. "
            "Do not report percentages, accuracy, or training times. "
            "Write: Quantitative benchmarks were not available in the reviewed corpus; "
            "qualitative synthesis is presented instead. "
            "Minimum 3 substantive paragraphs: (a) key findings, (b) comparisons, (c) implications."
        )

    metric_pattern = re.compile(
        r".{0,80}(\d+\.?\d*\s*%|\d+\.?\d*\s*(?:ms|seconds?|minutes?|hours|"
        r"epochs?|accuracy|F1|precision|recall|BLEU|ROUGE|parameters|GB|MB))"
        r".{0,80}",
        re.IGNORECASE,
    )

    found: list[str] = []
    seen: set[str] = set()
    for p in passages:
        text = p.get("text", "")
        source = p.get("metadata", {}).get("source", "unknown")
        for m in metric_pattern.finditer(text):
            snippet = m.group(0).strip()
            key = snippet[:80]
            if key not in seen and len(snippet) > 10:
                seen.add(key)
                found.append(f"- [{source}] \"{snippet.strip()}\"")

    if not found:
        return (
            "NO NUMERIC METRICS FOUND IN UPLOADED CORPUS. "
            "Do not invent experimental results. "
            "Write: Quantitative benchmarks were not available in the reviewed corpus; "
            "qualitative synthesis is presented instead. "
            "Minimum 3 substantive paragraphs grounded in retrieved context."
        )

    header = (
        "VERBATIM METRICS FROM UPLOADED PAPERS "
        "(use ONLY these numbers; each MUST keep its [filename] citation):\n"
    )
    return header + "\n".join(found[:25])

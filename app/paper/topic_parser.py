"""Split research topic input into title, optional instructions, and format template."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.paper.filenames import _INSTRUCTION_PREFIX, _pick_title_line

_ARXIV_RE = re.compile(
    r"(?:arxiv[:\s]*)?(?:https?://(?:www\.)?arxiv\.org/(?:abs|pdf)/)?(\d{4}\.\d{4,5}(?:v\d+)?)",
    re.IGNORECASE,
)

_QUOTED_TITLE = re.compile(
    r"""['"“”‘’]([^'\"“”‘’\n]{12,200})['"“”‘’]""",
)

_GENERATE_ON = re.compile(
    r"(?i)generate\s+(?:my\s+)?(?:research\s+)?paper\s+on\s*:?\s*\n?\s*['\"“”‘’]?(.+?)['\"“”‘’]?\s*$",
)


@dataclass
class ParsedTopic:
    raw: str
    title: str
    instructions: str
    format_template_arxiv: str | None = None


def extract_arxiv_id(text: str) -> str | None:
    m = _ARXIV_RE.search(text or "")
    return m.group(1) if m else None


def _title_from_quotes(text: str) -> str | None:
    matches = _QUOTED_TITLE.findall(text)
    for candidate in reversed(matches):
        c = candidate.strip()
        if len(c) >= 12 and not re.match(r"^(write|generate|create)\s", c, re.I):
            return c
    return None


def looks_like_instruction_block(text: str) -> bool:
    lower = text.lower()
    markers = (
        "formatting requirements",
        "structure style",
        "important rules",
        "requirements:",
        "do not copy text",
        "only imitate the format",
        "first create only",
        "section numbering",
        "use only uploaded",
        "no hallucinated",
    )
    if sum(1 for m in markers if m in lower) >= 2:
        return True
    if re.search(
        r"(?m)^\s*\d+\.\s+(Abstract|Introduction|Literature|Methodology|References)\b",
        text,
    ):
        if "write ieee" in lower or "write an ieee" in lower or "academic research paper" in lower:
            return True
    return bool(_INSTRUCTION_PREFIX.match(text.split("\n", 1)[0].strip()))


def parse_topic_input(
    raw: str,
    format_template_arxiv: str | None = None,
) -> ParsedTopic:
    """Separate short paper title from pasted generation instructions."""
    text = (raw or "").strip()
    arxiv = format_template_arxiv or extract_arxiv_id(text)

    title = _title_from_quotes(text)
    instructions = ""

    if not title:
        m = _GENERATE_ON.search(text)
        if m:
            title = m.group(1).strip().strip("\"'“”‘’")

    if not title:
        title = _pick_title_line(text)

    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if len(lines) >= 2 and re.match(r"^(write|generate|create|draft)\b", lines[0], re.I):
        if not _title_from_quotes(text) and len(lines[1]) >= 12:
            title = lines[1].strip("\"'“”‘’")

    if looks_like_instruction_block(text):
        instructions = text
        if not title or title == text or len(title) > 200:
            title = _title_from_quotes(text) or _pick_title_line(text)
        if _INSTRUCTION_PREFIX.match(title or ""):
            title = _pick_title_line(text)

    if not title or len(title) > 220:
        for line in text.splitlines():
            line = line.strip()
            if 12 <= len(line) <= 180 and not _INSTRUCTION_PREFIX.match(line):
                if not re.match(r"^(formatting|structure|important|requirements)\b", line, re.I):
                    title = line.strip("\"'“”‘’")
                    break

    title = re.sub(r"\s+", " ", (title or "Research Paper").strip())
    if len(title) > 200:
        title = title[:200].rsplit(" ", 1)[0]

    if not instructions and text != title and looks_like_instruction_block(text):
        instructions = text

    return ParsedTopic(
        raw=text,
        title=title or "Research Paper",
        instructions=instructions.strip(),
        format_template_arxiv=arxiv,
    )


def extract_paper_title(paper_text: str, fallback: str = "Research Paper") -> str:
    m = re.search(r"^#\s+(.+)$", paper_text or "", re.MULTILINE)
    if m:
        t = m.group(1).strip()
        if t and not looks_like_instruction_block(t):
            return t
    return parse_topic_input(fallback).title

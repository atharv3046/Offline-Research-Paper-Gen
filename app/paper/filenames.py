"""Safe filenames for Windows/macOS/Linux export paths."""

from __future__ import annotations

import re
from datetime import datetime

_INSTRUCTION_PREFIX = re.compile(
    r"^(?:write|generate|create|draft)\s+"
    r"(?:an?\s+)?(?:ieee[- ]?style\s+)?(?:academic\s+)?(?:research\s+)?"
    r"paper\b\s*(?:(?:on|about|for)[:,\s]*)?",
    re.IGNORECASE,
)


def _pick_title_line(text: str) -> str:
    lines = [ln.strip() for ln in str(text).splitlines() if ln.strip()]
    if not lines:
        return ""
    if len(lines) > 1 and _INSTRUCTION_PREFIX.match(lines[0]):
        return lines[1]
    m = re.search(r"paper\s+(?:on|about|for)\s+(.+)", lines[0], re.IGNORECASE)
    if m:
        return m.group(1).strip()
    if _INSTRUCTION_PREFIX.match(lines[0]):
        return _INSTRUCTION_PREFIX.sub("", lines[0]).strip()
    return lines[0]


def safe_output_slug(text: str, max_len: int = 48) -> str:
    """
    Build a filesystem-safe slug from a research topic (may contain newlines or prompts).
    """
    if not text or not str(text).strip():
        return "research_paper"

    line = _pick_title_line(text)
    if not line:
        return "research_paper"

    # Remove quotes around title
    line = line.strip("\"'“”‘’")

    # Newlines/tabs → space; drop Windows-forbidden characters
    line = re.sub(r"[\r\n\t]+", " ", line)
    line = re.sub(r'[<>:"/\\|?*]', "", line)
    line = re.sub(r"[^\w\s-]", "", line, flags=re.UNICODE)
    line = re.sub(r"\s+", "_", line).strip("_-")

    if not line:
        return "research_paper"

    slug = line[:max_len].rstrip("_-")
    return slug or "research_paper"


def default_paper_filename(topic: str, extension: str) -> str:
    """e.g. paper_transformer_based_healthcare_20260525_023736.pdf"""
    ext = extension.lstrip(".")
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    slug = safe_output_slug(topic)
    return f"paper_{slug}_{stamp}.{ext}"

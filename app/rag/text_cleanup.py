"""Normalize extracted text before chunking and embedding."""

from __future__ import annotations

import re


def clean_chunk(text: str) -> str:
    """Remove space before punctuation and collapse whitespace."""
    if not text:
        return ""
    text = re.sub(r"\s+([.,;:!?])", r"\1", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def deduplicate_paragraphs(text: str) -> str:
    """Keep first occurrence of each paragraph.

    Compares paragraphs after collapsing all internal whitespace so that
    near-duplicates with slightly different spacing (e.g. single vs double
    spaces, extra newlines) are still detected and removed.
    """
    seen: set[str] = set()
    result: list[str] = []
    for para in text.split("\n\n"):
        # Normalise whitespace for comparison only; preserve original spacing
        key = re.sub(r"\s+", " ", para).strip()
        if key and key not in seen:
            seen.add(key)
            result.append(para.strip())
    return "\n\n".join(result)

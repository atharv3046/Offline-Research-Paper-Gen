"""
Programmatic paper editing: deduplication, section reordering, metric guardrails.
"""

from __future__ import annotations

import re
from typing import Any

# Canonical section order (References handled separately)
CANONICAL_SECTION_ORDER = [
    "title",
    "abstract",
    "introduction",
    "related work",
    "methodology",
    "architecture",
    "evaluation / results",
    "results",
    "evaluation",
    "discussion",
    "limitations",
    "future work",
    "conclusion",
    "appendix",
]

SECTION_ALIASES: dict[str, str] = {
    "title": "title",
    "abstract": "abstract",
    "introduction": "introduction",
    "related work": "related work",
    "literature review": "related work",
    "background": "related work",
    "methodology": "methodology",
    "methods": "methodology",
    "method": "methodology",
    "architecture": "architecture",
    "system architecture": "architecture",
    "evaluation / results": "evaluation / results",
    "evaluation and results": "evaluation / results",
    "evaluation": "evaluation / results",
    "results": "evaluation / results",
    "experimental results": "evaluation / results",
    "experiments": "evaluation / results",
    "discussion": "discussion",
    "limitations": "limitations",
    "limitation": "limitations",
    "future work": "future work",
    "future directions": "future work",
    "conclusion": "conclusion",
    "conclusions": "conclusion",
    "references": "references",
    "bibliography": "references",
    "appendix": "appendix",
    "supplementary material": "appendix",
}

DISPLAY_HEADINGS: dict[str, str] = {
    "title": "Title",
    "abstract": "Abstract",
    "introduction": "Introduction",
    "related work": "Related Work",
    "methodology": "Methodology",
    "architecture": "Architecture",
    "evaluation / results": "Evaluation / Results",
    "discussion": "Discussion",
    "limitations": "Limitations",
    "future work": "Future Work",
    "conclusion": "Conclusion",
    "appendix": "Appendix",
}

ORDER_FOR_OUTPUT = [
    "title",
    "abstract",
    "introduction",
    "related work",
    "methodology",
    "architecture",
    "evaluation / results",
    "discussion",
    "limitations",
    "future work",
    "conclusion",
    "appendix",
]

METRIC_TERMS = re.compile(
    r"\b(accuracy|precision|recall|f1|f-1|perplexity|bleu|rouge|auc|mAP|"
    r"loss|epoch|benchmark|improvement)\b",
    re.I,
)
NUMBER_PATTERN = re.compile(
    r"\b\d+\.?\d*\s*(%|percent|ms|seconds?|minutes?|hours?|epochs?|"
    r"GB|MB|TB|parameters?)\b|\b\d+\.?\d*\b",
    re.I,
)
CITATION_INLINE = re.compile(r"\[[^\]]+\]")


def _normalize_heading(name: str) -> str:
    key = re.sub(r"\s+", " ", name.strip().lower())
    key = key.replace("&", "and")
    return SECTION_ALIASES.get(key, key)


def _normalize_sentence(s: str) -> str:
    s = re.sub(r"\s+", " ", s.strip().lower())
    s = re.sub(r"\[[^\]]+\]", "", s)
    return s.strip()


def deduplicate_paragraphs(text: str) -> str:
    """Remove duplicate paragraphs and duplicate sentences within the document."""
    if not text:
        return text

    seen_paras: set[str] = set()
    seen_sentences: set[str] = set()
    output_blocks: list[str] = []

    blocks = re.split(r"\n(?=##\s+)", text)
    for block in blocks:
        if block.startswith("##"):
            output_blocks.append(block)
            continue

        paras = re.split(r"\n\n+", block)
        kept_paras: list[str] = []
        for para in paras:
            para = para.strip()
            if not para or para.startswith("#"):
                if para:
                    kept_paras.append(para)
                continue

            norm_para = _normalize_sentence(para)
            if len(norm_para) > 40 and norm_para in seen_paras:
                continue

            sentences = re.split(r"(?<=[.!?])\s+", para)
            unique_sents: list[str] = []
            for sent in sentences:
                sent = sent.strip()
                if not sent:
                    continue
                norm = _normalize_sentence(sent)
                if len(norm) < 25:
                    unique_sents.append(sent)
                    continue
                if norm in seen_sentences:
                    continue
                seen_sentences.add(norm)
                unique_sents.append(sent)

            if not unique_sents:
                continue

            new_para = " ".join(unique_sents)
            norm_new = _normalize_sentence(new_para)
            if len(norm_new) > 40:
                if norm_new in seen_paras:
                    continue
                seen_paras.add(norm_new)
            kept_paras.append(new_para)

        if kept_paras:
            output_blocks.append("\n\n".join(kept_paras))

    return "\n\n".join(output_blocks).strip()


def _split_sections(text: str) -> tuple[str, dict[str, str]]:
    """Split markdown into preamble (# title) and ## sections."""
    preamble_parts: list[str] = []
    sections: dict[str, str] = {}

    parts = re.split(r"\n(?=##\s+)", text.strip())
    for part in parts:
        if not part.strip():
            continue
        m = re.match(r"^##\s+(.+?)\s*$", part, re.MULTILINE)
        if not m:
            preamble_parts.append(part.strip())
            continue

        heading = m.group(1).strip()
        body = part[m.end() :].strip()
        norm = _normalize_heading(heading)
        if norm == "references":
            continue
        if norm in sections:
            sections[norm] = sections[norm] + "\n\n" + body
        else:
            sections[norm] = body

    preamble = "\n\n".join(preamble_parts).strip()
    return preamble, sections


def reorder_sections(text: str) -> str:
    """Reorder ## sections to canonical academic structure."""
    preamble, sections = _split_sections(text)
    ordered: list[str] = []

    if preamble:
        if preamble.startswith("# ") and "title" not in sections:
            ordered.append(preamble)
        else:
            ordered.append(preamble)

    for key in ORDER_FOR_OUTPUT:
        if key == "title":
            if key in sections:
                ordered.append(f"## {DISPLAY_HEADINGS[key]}\n\n{sections[key]}")
            continue
        if key not in sections:
            continue
        ordered.append(f"## {DISPLAY_HEADINGS.get(key, key.title())}\n\n{sections[key]}")

    # Any unmatched sections appended before conclusion if not references
    known = set(ORDER_FOR_OUTPUT)
    for key, body in sections.items():
        if key not in known and key != "references":
            title = DISPLAY_HEADINGS.get(key, key.title())
            block = f"## {title}\n\n{body}"
            if block not in ordered:
                ordered.append(block)

    return "\n\n".join(ordered).strip()


def corpus_has_metrics(verbatim_block: str) -> bool:
    return "NO NUMERIC METRICS FOUND" not in verbatim_block.upper()


def strip_uncited_metrics(text: str, verbatim_block: str) -> str:
    """
    Remove or soften sentences with metric-like numbers lacking an inline citation.
    """
    if corpus_has_metrics(verbatim_block):
        return text

    replacement = (
        "Quantitative benchmarks were not available in the reviewed corpus; "
        "qualitative synthesis is presented instead."
    )

    paragraphs = text.split("\n\n")
    cleaned: list[str] = []
    in_results = False

    for para in paragraphs:
        if re.match(r"^##\s+.*(result|evaluation)", para, re.I):
            in_results = True
            cleaned.append(para)
            continue
        if re.match(r"^##\s+", para):
            in_results = False
            cleaned.append(para)
            continue

        if not in_results:
            cleaned.append(_scrub_sentence_metrics(para))
            continue

        if NUMBER_PATTERN.search(para) and (
            METRIC_TERMS.search(para) or "%" in para
        ):
            if not CITATION_INLINE.search(para):
                continue
        cleaned.append(_scrub_sentence_metrics(para))

    out = "\n\n".join(cleaned)
    if in_results or "evaluation / results" in text.lower():
        results_body = _get_section_body(out, "evaluation / results") or _get_section_body(
            out, "results"
        )
        if results_body and len(results_body.split()) < 120:
            out = _ensure_qualitative_results_block(out, replacement)
    return out


def _scrub_sentence_metrics(para: str) -> str:
    sentences = re.split(r"(?<=[.!?])\s+", para)
    kept: list[str] = []
    for sent in sentences:
        if NUMBER_PATTERN.search(sent) and METRIC_TERMS.search(sent):
            if not CITATION_INLINE.search(sent):
                continue
        if NUMBER_PATTERN.search(sent) and "%" in sent:
            if not CITATION_INLINE.search(sent):
                continue
        kept.append(sent)
    return " ".join(kept) if kept else para


def _get_section_body(text: str, section_key: str) -> str | None:
    _, sections = _split_sections(text)
    return sections.get(section_key)


def _ensure_qualitative_results_block(text: str, fallback: str) -> str:
    _, sections = _split_sections(text)
    key = "evaluation / results" if "evaluation / results" in sections else "results"
    if key not in sections:
        sections["evaluation / results"] = (
            f"{fallback}\n\n"
            "### Key Findings from Literature\n\n"
            f"{fallback} The reviewed sources emphasize thematic trends and methodological "
            "comparisons rather than unified benchmark scores.\n\n"
            "### Comparative Observations\n\n"
            "Across the indexed papers, approaches differ in assumptions, data regimes, "
            "and reported outcomes; synthesis highlights convergent design patterns.\n\n"
            "### Implications\n\n"
            "These qualitative patterns inform design trade-offs and motivate the "
            "architecture and methodology choices developed in preceding sections."
        )
    else:
        body = sections[key]
        if "qualitative synthesis" not in body.lower():
            sections[key] = f"{fallback}\n\n{body}"
    parts = []
    preamble, _ = _split_sections(text)
    if preamble:
        parts.append(preamble)
    for k in ORDER_FOR_OUTPUT:
        if k in sections:
            parts.append(f"## {DISPLAY_HEADINGS.get(k, k.title())}\n\n{sections[k]}")
    return "\n\n".join(parts)


def apply_editor_pass(
    text: str,
    verbatim_metrics: str = "",
) -> str:
    """Run deduplication, reorder, and metric guardrails."""
    out = deduplicate_paragraphs(text)
    out = strip_uncited_metrics(out, verbatim_metrics)
    out = reorder_sections(out)
    out = deduplicate_paragraphs(out)
    return out.strip()


def count_section_words(text: str) -> dict[str, int]:
    _, sections = _split_sections(text)
    return {k: len(v.split()) for k, v in sections.items()}


def short_sections(text: str, min_words: int = 150) -> list[str]:
    return [k for k, w in count_section_words(text).items() if w < min_words]

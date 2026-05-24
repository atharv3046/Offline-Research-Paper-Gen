"""
Post-process LLM paper output: remove leakage, hallucinations, placeholders,
meta-commentary, and broken citations.

Implements code-level safety nets for the 10-rule academic integrity framework.
"""

from __future__ import annotations

import re


# ─── Prompt leakage patterns ─────────────────────────────────────────────

LEAKAGE_PATTERNS = [
    r"(?i)write\s+(?:an?\s+)?ieee[- ]?style\s+academic\s+research\s+paper",
    r"(?i)formatting requirements\s*:",
    r"(?i)structure style\s*:",
    r"(?i)important rules\s*:",
    r"(?i)use the uploaded paper\s*\(arxiv",
    r"(?i)only imitate the format",
    r"(?i)first create only the formatted outline",
    r"(?i)do not copy text/content from the reference",
    r"(?i)generate meaningful conceptual diagrams only",
    r"(?i)no hallucinated facts",
    r"(?i)use only uploaded research papers as evidence",
    r"(?i)develop an academic research paper on",
    r"(?i)write a comprehensive related work",
    r"(?i)research topic:\s*",
    r"(?i)allowed sources\s*\(",
    r"(?i)field-specific guidance",
    r"(?i)retrieved excerpts from local",
    r"(?i)polish this into a complete",
    r"(?i)output the complete refined paper",
    r"(?i)never repeat the user",
    r"(?i)do not echo prompts",
    r"(?i)paperforge",
    r"(?i)chromadb rag",
    r"(?i)offline rag pipeline",
    r"(?i)multi-agent llm pipeline",
    r"(?i)chain-of-thought",
    r"(?i)system instructions",
    r"(?i)user prompt",
    r"(?i)internal agent reasoning",
]

# ─── Meta-commentary phrases ─────────────────────────────────────────────

META_PHRASES = [
    "note:",
    "please note",
    "the above output",
    "as an ai",
    "this is a rewritten",
    "formatted according to",
    "may not exactly match",
    "here is the",
    "here is my",
    "in markdown format",
    "polished research paper",
    "i have rewritten",
    "i have formatted",
    "as requested",
    "per your instructions",
    "as per the instructions",
    "the following output",
    "disclaimer:",
    "i will now",
    "let me",
    "i'll provide",
    "below is the",
    "i've written",
    "i have written",
    "as instructed",
    "following your",
]


def strip_meta_commentary(text: str) -> str:
    """Remove lines that contain LLM meta-commentary or self-references."""
    lines = text.split("\n")
    cleaned: list[str] = []
    for line in lines:
        lower = line.lower().strip()
        if any(lower.startswith(phrase) or (phrase in lower and len(lower) < 300)
               for phrase in META_PHRASES):
            continue
        cleaned.append(line)
    return "\n".join(cleaned)


# ─── Hallucination detection patterns ────────────────────────────────────

# Patterns for commonly hallucinated metrics (removed if entire line/sentence)
HALLUCINATED_METRIC_PATTERNS = [
    r"\d+\.?\d*\s*%\s*improvement",
    r"\d+\.?\d*\s*%\s*accuracy",
    r"\d+\.?\d*\s*%\s*precision",
    r"\d+\.?\d*\s*%\s*recall",
    r"\d+\.?\d*\s*%\s*f1",
    r"\d+\.?\d*\s*%\s*reduction",
    r"\d+\s*minutes?\s+training",
    r"85\s*%\s*accuracy",
    r"12\s*%\s*improvement",
    r"achieved an accuracy of \d",
    r"achieved a precision of \d",
    r"reported an f1.score of \d",
    r"our (model|approach|method|system|framework) (achieved|attained|obtained|reached)",
]

# Patterns indicating fabricated experiments/datasets
FABRICATED_EXPERIMENT_PATTERNS = [
    r"(?i)we (conducted|performed|ran|carried out) (an? )?(series of )?experiments?",
    r"(?i)we (collected|gathered|curated|compiled) (a |the )?dataset",
    r"(?i)we (trained|fine-tuned|evaluated) our (model|system|network|architecture)",
    r"(?i)our (proposed |novel )?(model|system|network|architecture|framework) (achieved|attained|obtained|outperformed)",
    r"(?i)the proposed (model|approach|method) was (tested|evaluated|validated) on",
    r"(?i)we (implemented|developed|built) (a |the |our )?(prototype|system|tool|platform)",
    r"(?i)table \d+ (shows|presents|summarizes) (the |our )?(experimental |benchmark )?results",
    r"(?i)as shown in table \d+.*accuracy",
]

# Phrases indicating the LLM is pretending it did research
SELF_ATTRIBUTION_PHRASES = [
    "we propose a novel",
    "our experimental results",
    "our proposed framework",
    "we demonstrate that",
    "our findings indicate",
    "we have successfully",
    "our implementation",
    "we developed",
    "our experiments show",
    "we validated our",
    "we benchmarked",
    "our benchmark results",
    "in our experiments",
    "our evaluation shows",
    "we tested our",
    "we measured the",
]


def strip_fabricated_experiments(text: str) -> str:
    """Remove sentences that claim experiments were conducted when they weren't.

    Only removes sentences that match fabrication patterns AND contain
    unsupported metric claims (no inline citation in the same sentence).
    """
    lines = text.split("\n")
    cleaned: list[str] = []
    for line in lines:
        lower = line.lower().strip()
        # Skip empty lines
        if not lower:
            cleaned.append(line)
            continue

        # Check for fabricated experiment claims without citations
        has_fabrication = any(re.search(p, line, re.IGNORECASE)
                             for p in FABRICATED_EXPERIMENT_PATTERNS)
        has_citation = bool(re.search(r"\[[^\]]+\.pdf\]|\[\d+\]|\[[A-Z][a-z]+,?\s*\d{4}\]", line))

        # If it claims experiments but has no citation, it's likely hallucinated
        if has_fabrication and not has_citation:
            continue

        # Check for self-attribution phrases without citations
        has_self_attr = any(phrase in lower for phrase in SELF_ATTRIBUTION_PHRASES)
        if has_self_attr and not has_citation and len(lower) < 400:
            continue

        cleaned.append(line)
    return "\n".join(cleaned)


# ─── Placeholder patterns ────────────────────────────────────────────────

PLACEHOLDER_PATTERNS = [
    r"\[insert figure here\]",
    r"\[Insert figure here\]",
    r"placeholder,?\s*replace with actual content",
    r"\[Allowed Sources[^\]]*\]",
    r"\[allowed sources[^\]]*\]",
    r"\[filename\.pdf\]",
    r"\(Draft — refine in output\)",
    r"\(See refined output\)",
    r"TODO:",
    r"TBD",
    r"XXX",
    r"lorem ipsum",
    r"\[insert .+? here\]",
    r"\[add .+? here\]",
    r"\[to be added\]",
    r"\[to be completed\]",
    r"\[placeholder\]",
]

# Raw arXiv filenames used as inline cites (should be [N] after renumbering)
RAW_ARXIV_CITE = re.compile(
    r"\[(\d{4}\.\d{5}(?:v\d+)?\.pdf)\]",
    re.I,
)


def _strip_appendix_leakage(text: str) -> str:
    """Remove Appendix sections that are mostly prompt repetition."""
    parts = re.split(r"(?=\n## )", text)
    kept: list[str] = []
    for part in parts:
        if re.match(r"##\s+Appendix", part, re.I):
            leak_count = sum(
                1 for p in LEAKAGE_PATTERNS if re.search(p, part)
            )
            if leak_count >= 2 or part.lower().count("develop an academic") >= 2:
                continue
        kept.append(part)
    return "".join(kept) if kept else text


def sanitize_paper(text: str, topic: str = "") -> str:
    """Clean final paper markdown before PDF export.

    Applies the full chain of safety nets:
    1. Strip meta-commentary (LLM self-references)
    2. Strip fabricated experiments (unsupported claims)
    3. Remove placeholders
    4. Remove hallucinated metrics
    5. Remove prompt leakage
    6. Remove arXiv raw cites
    7. Remove instruction-echo paragraphs
    8. Strip appendix leakage
    9. Clean up whitespace
    """
    if not text:
        return text

    out = text

    # 1. Strip LLM meta-commentary
    out = strip_meta_commentary(out)

    # 2. Strip fabricated experiment claims
    out = strip_fabricated_experiments(out)

    # 3. Remove placeholders
    for pat in PLACEHOLDER_PATTERNS:
        out = re.sub(pat, "", out, flags=re.IGNORECASE)

    # 4. Remove hallucinated metrics (sentences containing unsupported numbers)
    for pat in HALLUCINATED_METRIC_PATTERNS:
        out = re.sub(r"[^.\n]*" + pat + r"[^.\n]*\.?", "", out, flags=re.IGNORECASE)

    # 5. Remove prompt leakage
    for pat in LEAKAGE_PATTERNS:
        out = re.sub(pat + r"[^\n]*", "", out)

    # 6. Remove raw arXiv citations
    out = RAW_ARXIV_CITE.sub("", out)

    # 7. Remove numbered instruction outlines (1. Abstract 2. Introduction …)
    out = re.sub(
        r"(?ms)^\s*\d+\.\s+(?:Abstract|Introduction|Literature Review|Problem Statement|"
        r"Proposed Architecture|Methodology|Evaluation|Challenges|Future Scope|Conclusion|References)"
        r"[^\n]*(?:\n(?!\s*\d+\.\s)[^\n]*)*",
        "",
        out,
    )

    # 8. Remove paragraphs that are mostly instruction echo
    paragraphs = out.split("\n\n")
    cleaned_paras: list[str] = []
    for para in paragraphs:
        lower = para.lower()
        if lower.count("develop an academic research paper") >= 1 and len(para) < 500:
            continue
        if re.search(r"write\s+ieee[- ]?style\s+academic\s+research\s+paper", lower):
            continue
        if sum(
            1
            for m in (
                "formatting requirements",
                "important rules",
                "structure style",
                "no hallucinated",
            )
            if m in lower
        ) >= 2:
            continue
        if re.match(r"^#{1,3}\s+(Appendix|Supplementary)", para, re.I):
            if "develop an academic" in lower or "allowed sources" in lower:
                continue
        cleaned_paras.append(para)
    out = "\n\n".join(cleaned_paras)

    # 9. Strip appendix leakage
    out = _strip_appendix_leakage(out)

    # 10. Clean up whitespace
    out = re.sub(r"\n{3,}", "\n\n", out)
    out = re.sub(r"[ \t]+\n", "\n", out)
    out = re.sub(r"\s+([.,;:!?])", r"\1", out)

    return out.strip()


def replace_references_section(paper: str, references_md: str) -> str:
    """Replace ## References ... with programmatic bibliography."""
    parts = re.split(r"^##\s+References\s*$", paper, maxsplit=1, flags=re.MULTILINE | re.I)
    body = parts[0].rstrip()
    return body + "\n\n" + references_md

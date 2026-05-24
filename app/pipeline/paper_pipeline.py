"""
Sequential 4-agent pipeline for automated research paper generation.
Outline → Literature Review → Section Writer (per-section) → Content Refiner (per-section)
"""

from __future__ import annotations

import logging
import re
import time
from typing import Any, Callable

from app.agents.content_refiner import ContentRefinerAgent
from app.agents.literature_review import LiteratureReviewAgent
from app.agents.outline import OutlineAgent
from app.agents.section_writer import SectionWriterAgent
from app.config import MAX_PAPER_WORDS, MAX_PDF_PAGES, MIN_PDF_PAGES, TARGET_PAPER_WORDS
from app.field_config import build_field_context, get_field_section_hint
from app.agents.prompts import FORMAT_TEMPLATE_RULES, MASTER_REFINER_PROMPT
from app.paper.editor import apply_editor_pass, corpus_has_metrics, short_sections
from app.paper.topic_parser import parse_topic_input
from app.paper.references import (
    build_numbered_paper_and_references,
    extract_verbatim_metrics,
)
from app.paper.sanitizer import replace_references_section, sanitize_paper
from app.rag.indexer import (
    format_context,
    list_indexed_sources,
    retrieve,
    retrieve_for_literature,
)

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[dict[str, Any]], None]
AbortCallback = Callable[[], bool]


class PipelineAbortedError(Exception):
    """Raised when the user cancels an in-flight generation job."""


def _estimate_from_outline(outline: str, sections_to_write: list[str]) -> dict[str, int]:
    headings = re.findall(r"^#{1,3}\s+(.+)$", outline, re.MULTILINE)
    section_count = len(headings) if headings else len(sections_to_write) + 3
    planned_words = (
        LITERATURE_WORD_TARGET
        + sum(SECTION_WORD_TARGETS.get(s, 1000) for s in sections_to_write)
        + 300
    )
    planned_pages = min(MAX_PDF_PAGES, max(MIN_PDF_PAGES, round(planned_words / 350)))
    return {
        "planned_sections": section_count,
        "planned_words": planned_words,
        "planned_pages": planned_pages,
    }


def _format_template_context(arxiv_id: str) -> str:
    """Retrieve structure/heading excerpts from the format-template paper in the corpus."""
    chunks: list[dict] = []
    seen: set[str] = set()
    for query in (
        f"arXiv {arxiv_id} abstract keywords section headings",
        f"{arxiv_id} introduction methodology evaluation conclusion references",
        f"section structure figure table caption {arxiv_id}",
    ):
        for hit in retrieve(query, k=4):
            key = (hit.get("content") or "")[:100]
            if key in seen:
                continue
            seen.add(key)
            chunks.append(hit)
    if not chunks:
        return (
            f"(arXiv:{arxiv_id} not found in the knowledge base — "
            "upload that PDF first, then regenerate.)"
        )
    parts: list[str] = []
    for hit in chunks[:10]:
        src = hit.get("source") or hit.get("metadata", {}).get("source", "source")
        body = (hit.get("content") or "")[:1400]
        parts.append(f"--- [{src}] ---\n{body}")
    return "\n\n".join(parts)


def _count_inline_citations(text: str) -> int:
    return len(
        set(
            re.findall(
                r"\[([^\]]+\.(?:pdf|txt|md))\]",
                text,
                flags=re.IGNORECASE,
            )
        )
    )

SECTIONS_TO_WRITE = [
    "Introduction",
    "Methodology",
    "Architecture",
    "Results",
    "Discussion",
    "Limitations",
    "Future Work",
    "Conclusion",
]

SECTION_FIELD_KEY = {
    "Introduction": "outline",
    "Methodology": "methodology",
    "Architecture": "methodology",
    "Results": "results",
    "Discussion": "discussion",
    "Limitations": "discussion",
    "Future Work": "discussion",
    "Conclusion": "discussion",
}

# Word targets tuned for 15–20 PDF pages (~5 figures + front matter)
SECTION_WORD_TARGETS = {
    "Introduction": 650,
    "Methodology": 650,
    "Architecture": 550,
    "Results": 700,
    "Discussion": 650,
    "Limitations": 320,
    "Future Work": 320,
    "Conclusion": 450,
}
LITERATURE_WORD_TARGET = 900
REFINER_WORD_TARGET = TARGET_PAPER_WORDS

SECTION_REFINE_TARGETS = {
    "Related Work": 850,
    "Introduction": 600,
    "Methodology": 600,
    "Architecture": 500,
    "Results": 650,
    "Evaluation / Findings": 650,
    "Discussion": 600,
    "Limitations": 300,
    "Future Work": 300,
    "Future Scope": 300,
    "Conclusion": 400,
    "Abstract": 220,
}


def _emit(callback: ProgressCallback | None, event: dict[str, Any]) -> None:
    if callback:
        callback(event)


def _extract_section_list(outline: str) -> list[str]:
    headings = re.findall(r"^#{1,3}\s+(.+)$", outline, re.MULTILINE)
    cleaned = []
    skip = {"abstract", "references", "related work", "literature review", "acknowledgments"}
    for h in headings:
        name = h.strip()
        if name.lower() in skip:
            continue
        if name not in cleaned:
            cleaned.append(name)

    for section in SECTIONS_TO_WRITE:
        if section not in cleaned:
            cleaned.append(section)
    return [s for s in cleaned if s in SECTIONS_TO_WRITE] or SECTIONS_TO_WRITE


def _unique_sources(passages: list[dict]) -> list[str]:
    sources = []
    for p in passages:
        src = p.get("metadata", {}).get("source", "Unknown")
        if src and src not in sources:
            sources.append(src)
    return sources


# ─── Auto-Expansion / Self-Correction ────────────────────────────────────────

def _word_count(text: str) -> int:
    """Return the number of words in the given text (excluding headings)."""
    # Strip markdown headings for a fairer count of body prose
    body = re.sub(r"^#{1,4}\s+.+$", "", text, flags=re.MULTILINE)
    return len(body.split())


def _trim_paper_to_word_limit(text: str, max_words: int = MAX_PAPER_WORDS) -> str:
    """Trim trailing sections if the draft exceeds the page budget."""
    current = _word_count(text)
    if current <= max_words:
        return text

    parts = re.split(r"(?=\n## )", text.strip())
    kept: list[str] = []
    total = 0
    for part in parts:
        wc = _word_count(part)
        if total + wc > max_words and kept:
            break
        kept.append(part.strip())
        total += wc

    trimmed = "\n\n".join(p for p in kept if p)
    logger.warning(
        "Paper trimmed from %d to ~%d words (budget %d for 15–20 pages)",
        current,
        _word_count(trimmed),
        max_words,
    )
    return trimmed


def _ensure_section_length(
    section_name: str,
    content: str,
    target_words: int,
    agent_cls,
    model: str,
    topic: str,
    allowed_sources: str,
    extra_context: str = "",
    max_retries: int = 1,
) -> str:
    """
    If the section is below 80% of target_words, issue a targeted
    continuation/expansion prompt and append the output seamlessly.

    Uses up to max_retries expansion rounds to converge on the target.
    """
    threshold = int(target_words * 0.80)
    attempt = 0

    while attempt < max_retries:
        current_words = _word_count(content)
        if current_words >= threshold:
            break

        needed = target_words - current_words
        logger.info(
            "Section '%s' is %d words (target %d) — expanding by ~%d words (attempt %d)",
            section_name, current_words, target_words, needed, attempt + 1,
        )

        continuation_prompt = (
            f"SECTION: {section_name}\n"
            f"TOPIC: {topic}\n"
            f"ALLOWED SOURCES (cite ONLY these): {allowed_sources}\n"
            f"{extra_context}\n\n"
            f"CURRENT DRAFT (do NOT repeat this — continue seamlessly from the last sentence):\n"
            f"{content[-2000:]}\n\n"  # last 2000 chars provides context without blowing the window
            f"The section currently has approximately {current_words} words which is below the "
            f"minimum target of {target_words} words. "
            f"Write {needed} more words of substantive academic prose that continue "
            f"the existing draft without repeating anything already written. "
            f"Add new depth, examples, analysis, implications, or sub-topics. "
            f"Use inline citations [filename.pdf] from ALLOWED SOURCES. "
            f"Do NOT output a heading. Output ONLY the continuation prose."
        )

        try:
            continuation = agent_cls.run(continuation_prompt, model)
            # Strip any accidental heading re-echo from the continuation
            continuation = re.sub(r"^#{1,4}\s+" + re.escape(section_name) + r"\s*\n", "", continuation.strip(), flags=re.I)
            if continuation.strip():
                content = content.rstrip() + "\n\n" + continuation.strip()
        except Exception as exc:
            logger.warning("Expansion attempt %d failed for '%s': %s", attempt + 1, section_name, exc)
            break

        attempt += 1

    final_words = _word_count(content)
    logger.info("Section '%s' final word count: %d (target: %d)", section_name, final_words, target_words)
    return content


# ─── Section-Level Content Refiner ───────────────────────────────────────────

def _refine_section(
    section_name: str,
    draft: str,
    topic: str,
    model: str,
    allowed_sources: str,
    verbatim_metrics: str,
    field_ctx: str,
) -> str:
    """
    Run the ContentRefinerAgent on a single section in isolation.
    This avoids the 14k-character truncation of the monolithic refiner pass.
    """
    target = SECTION_REFINE_TARGETS.get(section_name, 800)

    # Normalise Results heading for the refiner
    display_name = "Evaluation / Findings" if section_name == "Results" else section_name

    metrics_block = ""
    if section_name in ("Results", "Evaluation / Findings"):
        metrics_block = f"\nVERBATIM METRICS (report ONLY these numbers with citations):\n{verbatim_metrics[:2000]}\n"

    refine_prompt = (
        f"SECTION TO REFINE: {display_name}\n"
        f"RESEARCH TOPIC: {topic}\n"
        f"ALLOWED SOURCES (inline citations must use these ONLY): {allowed_sources}\n"
        f"{field_ctx}\n"
        f"{metrics_block}\n"
        f"RULES:\n"
        f"- Output ONLY the polished section content. Start with ## {display_name}.\n"
        f"- Remove meta-commentary, placeholders, and instruction echoes.\n"
        f"- Remove any hallucinated metrics (numbers without a [filename.pdf] citation).\n"
        f"- Remove self-attribution phrases (\"we trained\", \"we evaluated\", etc.) without corpus citations.\n"
        f"- Expand thin paragraphs to add depth, examples, analysis, and implications.\n"
        f"- Minimum {target} words of polished academic prose.\n"
        f"- Write in formal IEEE-style language.\n"
        f"- Every factual claim must have an inline [filename.pdf] citation.\n"
        f"- Do NOT output ## References or any bibliography.\n\n"
        f"DRAFT TO REFINE:\n{draft[:6000]}"
    )

    try:
        refined = ContentRefinerAgent.run(refine_prompt, model)
    except Exception as exc:
        logger.warning("Section refiner failed for '%s': %s — using draft", section_name, exc)
        refined = draft

    # Self-correction: if the refiner produced less than 80% of target, expand
    refined = _ensure_section_length(
        section_name=display_name,
        content=refined,
        target_words=target,
        agent_cls=ContentRefinerAgent,
        model=model,
        topic=topic,
        allowed_sources=allowed_sources,
        extra_context=field_ctx,
    )

    return refined


def run_paper_pipeline(
    topic: str,
    model: str,
    field: str = "general",
    on_progress: ProgressCallback | None = None,
    should_abort: AbortCallback | None = None,
    format_template_arxiv: str | None = None,
) -> dict[str, Any]:
    """Run the full 4-agent paper writing pipeline."""

    raw_topic = topic
    parsed = parse_topic_input(topic, format_template_arxiv)
    topic = parsed.title

    def _check_abort() -> None:
        if should_abort and should_abort():
            raise PipelineAbortedError("Generation cancelled by user")

    start = time.time()
    steps: list[dict[str, Any]] = []
    field_ctx = build_field_context(field)

    _check_abort()
    _emit(on_progress, {
        "stage": "started",
        "message": f"Pipeline started (field={field})",
        "progress": 0,
        "field": field,
    })

    # --- Step 1: Outline Agent ---
    _emit(on_progress, {
        "stage": "outline",
        "message": "Outline Agent: creating paper structure...",
        "progress": 5,
    })

    outline_hint = get_field_section_hint(field, "outline")

    _emit(on_progress, {
        "stage": "outline",
        "message": "Loading embeddings & retrieving context (first run may take 1–2 min)…",
        "progress": 3,
    })
    outline_context = format_context(retrieve(f"research outline structure {topic}", k=4))

    _emit(on_progress, {
        "stage": "outline",
        "message": "Outline Agent: calling Ollama (please wait)…",
        "progress": 5,
    })
    template_block = ""
    if parsed.format_template_arxiv:
        template_block = f"""
{FORMAT_TEMPLATE_RULES}

FORMAT TEMPLATE EXCERPTS (arXiv:{parsed.format_template_arxiv}) — structure/style ONLY:
{_format_template_context(parsed.format_template_arxiv)}

Mirror this template's section numbering, heading hierarchy, abstract/keywords layout,
and figure/table presentation. Do NOT copy its sentences or results.
"""

    instructions_block = ""
    if parsed.instructions:
        instructions_block = f"""
Author notes (constraints only — never paste into the outline):
{parsed.instructions[:1200]}
"""

    outline_prompt = f"""Paper title: {topic}

{field_ctx}

Field-specific outline guidance:
{outline_hint}
{template_block}
{instructions_block}

Background from indexed papers (content evidence for YOUR topic):
{outline_context}

Create a complete academic paper OUTLINE for a 15–20 page IEEE-style paper.
TARGET LENGTH: approximately {TARGET_PAPER_WORDS} words of body text (do NOT plan for 30+ pages).
Output markdown with `# Paper Title`, `## Abstract`, numbered sections (`## 1. Introduction`, etc.),
and `###` subsections where appropriate.
Include: Abstract (bullet points), Keywords line, and all major sections with 3–4 bullet points each.
Default section order (adjust to match format template if provided):
Abstract, Introduction, Related Work, Problem Statement, Methodology, Proposed Architecture,
Evaluation/Results, Discussion, Limitations, Future Work, Conclusion, References.
Plan for 5 figures: pipeline flowchart, system architecture, methodology diagram,
results chart, corpus coverage.
Do NOT output task instructions or requirements lists — only the outline."""

    _check_abort()
    t0 = time.time()
    outline = OutlineAgent.run(outline_prompt, model)
    sections_to_write = _extract_section_list(outline)
    plan = _estimate_from_outline(outline, sections_to_write)
    steps.append({
        "agent": "outline",
        "name": "Outline Agent",
        "output_preview": outline[:500],
        "execution_time": round(time.time() - t0, 2),
        **plan,
    })
    _emit(on_progress, {
        "stage": "outline",
        "message": (
            f"Planned: {plan['planned_sections']} sections · "
            f"~{plan['planned_words']:,} words · ~{plan['planned_pages']} pages"
        ),
        "progress": 18,
        "milestone": "outline_plan",
        "execution_time": round(time.time() - t0, 2),
        **plan,
    })
    _emit(on_progress, {
        "stage": "outline",
        "message": "Outline Agent: complete",
        "progress": 20,
        "execution_time": round(time.time() - t0, 2),
    })

    _check_abort()
    # --- Step 2: Literature Review Agent ---
    _emit(on_progress, {
        "stage": "literature_review",
        "message": "Literature Review Agent: retrieving papers via RAG...",
        "progress": 25,
    })

    lit_hint = get_field_section_hint(field, "literature")
    _emit(on_progress, {
        "stage": "literature_review",
        "message": "Literature Review: retrieving & reranking 8–12 chunks…",
        "progress": 28,
    })
    lit_query = f"related work prior research state of the art background studies {topic}"
    lit_passages, lit_summary = retrieve_for_literature(lit_query)
    _emit(on_progress, {
        "stage": "literature_review",
        "message": "Literature Review: calling Ollama…",
        "progress": 32,
    })
    lit_sources = list_indexed_sources() or _unique_sources(lit_passages)
    allowed_sources = ", ".join(lit_sources) if lit_sources else "NONE — no uploads indexed"

    lit_prompt = f"""Research Topic: {topic}

ALLOWED SOURCES (you may ONLY cite these filenames):
{allowed_sources}

{field_ctx}

Field-specific literature review guidance:
{lit_hint}

Paper Outline:
{outline[:2000]}

RETRIEVED & RERANKED EXCERPTS (grouped by uploaded paper — use ONLY this evidence):
{lit_summary}

Write a comprehensive Related Work / Literature Review section (MINIMUM {LITERATURE_WORD_TARGET} words).
Requirements:
- Synthesize themes across the retrieved excerpts in depth (multiple paragraphs per theme)
- You MUST cite AT LEAST 6-8 unique source filenames from ALLOWED SOURCES using inline [filename.pdf] format
- Every major technical claim must have an inline [filename.pdf] citation in the SAME sentence
- NEVER invent references, authors, or papers not in ALLOWED SOURCES
- If a claim lacks excerpt support, write "Insufficient evidence in the uploaded corpus."
- End with a paragraph identifying research gaps this paper addresses
- Reference domain figures only; do not describe software pipelines"""

    _check_abort()
    t0 = time.time()
    literature_review = LiteratureReviewAgent.run(lit_prompt, model)

    # Auto-expand if the literature review is too short
    literature_review = _ensure_section_length(
        section_name="Related Work",
        content=literature_review,
        target_words=LITERATURE_WORD_TARGET,
        agent_cls=LiteratureReviewAgent,
        model=model,
        topic=topic,
        allowed_sources=allowed_sources,
        extra_context=f"ALLOWED SOURCES: {allowed_sources}\n{field_ctx}",
    )

    steps.append({
        "agent": "literature_review",
        "name": "Literature Review Agent",
        "sources_used": lit_sources,
        "output_preview": literature_review[:500],
        "execution_time": round(time.time() - t0, 2),
    })
    citation_count = _count_inline_citations(literature_review)
    _emit(on_progress, {
        "stage": "literature_review",
        "message": (
            f"Found {len(lit_sources)} source(s) · {citation_count} verified citation(s) in draft"
        ),
        "progress": 38,
        "milestone": "literature_citations",
        "citation_count": citation_count,
        "source_count": len(lit_sources),
    })
    _emit(on_progress, {
        "stage": "literature_review",
        "message": f"Literature Review Agent: complete ({_word_count(literature_review)} words)",
        "progress": 40,
        "execution_time": round(time.time() - t0, 2),
    })

    _check_abort()
    # --- Step 3: Section Writer Agent ---
    written_sections: dict[str, str] = {}
    section_progress_start = 40
    section_progress_span = 40

    for idx, section_name in enumerate(sections_to_write):
        _check_abort()
        pct = section_progress_start + int(
            (idx / len(sections_to_write)) * section_progress_span
        )
        _emit(on_progress, {
            "stage": "section_writer",
            "message": f"Section Writer: writing {section_name}...",
            "progress": pct,
            "section": section_name,
            "section_index": idx + 1,
            "section_total": len(sections_to_write),
        })

        field_key = SECTION_FIELD_KEY.get(section_name, "outline")
        section_hint = get_field_section_hint(field, field_key)
        section_passages = retrieve(f"{topic} {section_name}", k=8)
        section_context = format_context(section_passages, max_chars=5000)
        allowed = ", ".join(list_indexed_sources()) or "none"

        metrics_block = ""
        corpus_metrics = ""
        if section_name == "Results":
            metrics_passages = retrieve(
                f"{topic} results accuracy evaluation metrics performance experiments", k=15
            )
            corpus_metrics = extract_verbatim_metrics(metrics_passages)
            metrics_block = f"\n{corpus_metrics}\n"

        results_rules = ""
        if section_name == "Results":
            if corpus_metrics and not corpus_has_metrics(corpus_metrics):
                results_rules = """
RESULTS SECTION (no benchmarks in corpus):
- Synthesize qualitative findings only (minimum 3 substantive paragraphs).
- Structure: (a) Key findings from literature, (b) Comparative observations, (c) Implications.
- Do NOT say "we evaluated our model" or invent metrics.
- Do NOT say results are insufficient — present what IS known from retrieved excerpts.
- Use the sentence: "Quantitative benchmarks were not available in the reviewed corpus; qualitative synthesis is presented instead." once if appropriate.
"""
            else:
                results_rules = """
RESULTS SECTION:
- Report ONLY numbers from VERBATIM METRICS with [filename.pdf] citation in the same sentence.
- Do not invent additional metrics.
"""

        section_prompt = f"""Section to write: {section_name}

ALLOWED SOURCES (cite ONLY these filenames): {allowed}

{field_ctx}

Field-specific guidance:
{section_hint}

Outline excerpt:
{outline[:1200]}

Prior sections (do not repeat):
{chr(10).join(f'### {k}\n{v[:300]}' for k, v in written_sections.items()) or 'None'}

Retrieved evidence:
{section_context}
{metrics_block}
{results_rules}

EVIDENCE GROUNDING (mandatory):
- Use ONLY the retrieved evidence above. NEVER invent facts, datasets, experiments, or metrics.
- Every factual claim must have an inline [filename.pdf] citation in the SAME sentence.
- If evidence is missing: "The reviewed corpus does not provide sufficient evidence."

METHODOLOGY GROUNDING (for Methodology/Architecture sections):
- Describe approaches AS REPORTED in the literature, not as experiments you conducted.
- Do NOT write "we trained" or "we collected" — write "[paper.pdf] reported that..."

Write ONLY ## {section_name} (target {SECTION_WORD_TARGETS.get(section_name, 600)} words; 2–3 concise paragraphs — do not exceed target).
- Cite as [filename.pdf] only. No invented references, metrics, datasets, or experiments.
- Never repeat sentences or ideas from Prior sections.
- No placeholders. No instruction text. No meta-commentary.
- Write in formal IEEE-style academic prose. Every paragraph must add meaningful content.
- Reference figures generically (Figure 1, Figure 2) without describing software tools."""

        t0 = time.time()
        section_text = SectionWriterAgent.run(section_prompt, model)

        # Auto-expansion: if the first draft is too thin, expand it
        target_wc = SECTION_WORD_TARGETS.get(section_name, 900)
        section_text = _ensure_section_length(
            section_name=section_name,
            content=section_text,
            target_words=target_wc,
            agent_cls=SectionWriterAgent,
            model=model,
            topic=topic,
            allowed_sources=allowed,
            extra_context=f"{field_ctx}\n\nRetrieved evidence:\n{section_context[:2000]}",
        )

        written_sections[section_name] = section_text
        steps.append({
            "agent": "section_writer",
            "name": f"Section Writer — {section_name}",
            "word_count": _word_count(section_text),
            "execution_time": round(time.time() - t0, 2),
        })
        _emit(on_progress, {
            "stage": "section_writer",
            "message": f"Section Writer: {section_name} complete ({_word_count(section_text)} words)",
            "progress": pct + int(section_progress_span / len(sections_to_write)),
            "section": section_name,
        })

    _check_abort()
    # --- Step 4: Section-by-Section Content Refinement ---
    _emit(on_progress, {
        "stage": "content_refiner",
        "message": "Content Refiner: polishing sections individually...",
        "progress": 82,
    })

    all_sources = list_indexed_sources() or list(
        dict.fromkeys(lit_sources + _unique_sources(retrieve(topic, k=10)))
    )
    allowed_str = ", ".join(all_sources) or "none"

    metrics_passages = retrieve(
        f"{topic} results accuracy evaluation metrics performance experiments", k=15
    )
    verbatim_metrics = extract_verbatim_metrics(metrics_passages)

    t0_refiner = time.time()  # Track total refiner time across all sections

    # Refine Related Work section
    _emit(on_progress, {
        "stage": "content_refiner",
        "message": "Content Refiner: polishing Related Work...",
        "progress": 83,
        "section": "Related Work",
    })
    refined_lit = _refine_section(
        section_name="Related Work",
        draft=f"## Related Work\n{literature_review}",
        topic=topic,
        model=model,
        allowed_sources=allowed_str,
        verbatim_metrics=verbatim_metrics,
        field_ctx=field_ctx,
    )

    # Refine each written section individually
    refined_sections: dict[str, str] = {}
    refine_progress_start = 84
    refine_progress_span = 12  # spans 84% → 96%

    sections_list = list(written_sections.keys())
    for idx, section_name in enumerate(sections_list):
        _check_abort()
        pct = refine_progress_start + int(
            (idx / len(sections_list)) * refine_progress_span
        )
        _emit(on_progress, {
            "stage": "content_refiner",
            "message": f"Content Refiner: polishing {section_name}...",
            "progress": pct,
            "section": section_name,
        })

        draft = written_sections[section_name]
        if not draft.startswith("##"):
            draft = f"## {section_name}\n{draft}"

        refined_sections[section_name] = _refine_section(
            section_name=section_name,
            draft=draft,
            topic=topic,
            model=model,
            allowed_sources=allowed_str,
            verbatim_metrics=verbatim_metrics,
            field_ctx=field_ctx,
        )

    # --- Step 5: Dedicated Abstract Generation Pass ---
    _emit(on_progress, {
        "stage": "content_refiner",
        "message": "Content Refiner: writing Abstract from refined sections...",
        "progress": 96,
    })

    # Build a compact summary of each section for the abstract pass
    section_summaries = "\n\n".join(
        f"### {name}\n{text[:400]}..." for name, text in refined_sections.items()
    )
    abstract_prompt = (
        f"Research Topic: {topic}\n"
        f"ALLOWED SOURCES: {allowed_str}\n"
        f"{field_ctx}\n\n"
        f"Based ONLY on the following section summaries from the paper, write a concise "
        f"and compelling Abstract (250–300 words). "
        f"Cover: motivation, approach, key findings, and contribution. "
        f"Do NOT invent any facts, metrics, or claims not present in the summaries. "
        f"Output ONLY the abstract paragraph(s). Do NOT include '## Abstract' heading.\n\n"
        f"SECTION SUMMARIES:\n{section_summaries[:4000]}"
    )
    try:
        abstract_text = ContentRefinerAgent.run(abstract_prompt, model)
        # Strip heading if the model added one
        abstract_text = re.sub(r"^#{1,3}\s*Abstract\s*\n", "", abstract_text.strip(), flags=re.I)
    except Exception as exc:
        logger.warning("Abstract generation failed: %s — using placeholder", exc)
        abstract_text = (
            f"This paper presents a comprehensive analysis of {topic}, "
            f"synthesizing insights from the uploaded research corpus."
        )

    # --- Step 6: Assemble Final Paper in IEEE Order ---
    ordered_sections = [
        "Introduction", "Methodology", "Architecture",
        "Results", "Discussion", "Limitations", "Future Work", "Conclusion",
    ]

    paper_parts = [f"# {topic}\n\n## Abstract\n\n{abstract_text}\n"]
    paper_parts.append(refined_lit)
    for sec in ordered_sections:
        if sec in refined_sections:
            paper_parts.append(refined_sections[sec])
        elif sec in written_sections:
            draft = written_sections[sec]
            if not draft.startswith("##"):
                draft = f"## {sec}\n{draft}"
            paper_parts.append(draft)

    refined_paper = "\n\n".join(paper_parts)
    refined_paper = _trim_paper_to_word_limit(refined_paper, MAX_PAPER_WORDS)

    # --- Post-processing: sanitize, edit, renumber citations ---
    refined_paper = sanitize_paper(refined_paper, topic)
    refined_paper = apply_editor_pass(refined_paper, verbatim_metrics)
    refined_paper, references_md = build_numbered_paper_and_references(
        refined_paper, all_sources
    )
    refined_paper = replace_references_section(refined_paper, references_md)
    refined_paper = sanitize_paper(refined_paper, topic)

    thin = short_sections(refined_paper, min_words=150)
    if thin:
        logger.info("Sections under 150 words after edit: %s", thin)

    steps.append({
        "agent": "content_refiner",
        "name": "Content Refiner Agent (section-by-section)",
        "sections_refined": len(refined_sections) + 1,  # +1 for Related Work
        "output_preview": refined_paper[:500],
        "total_words": _word_count(refined_paper),
        "execution_time": round(time.time() - t0_refiner, 2),
    })

    total_time = round(time.time() - start, 2)
    _emit(on_progress, {
        "stage": "complete",
        "message": f"Pipeline complete in {total_time}s",
        "progress": 100,
        "total_execution_time": total_time,
    })

    return {
        "success": True,
        "topic": raw_topic,
        "paper_title": topic,
        "format_template_arxiv": parsed.format_template_arxiv,
        "field": field,
        "model": model,
        "outline": outline,
        "literature_review": literature_review,
        "sections": written_sections,
        "final_paper": refined_paper,
        "references": references_md,
        "sources": all_sources,
        "steps": steps,
        "total_execution_time": total_time,
        "pipeline_complete": True,
    }


def _cli_progress(event: dict[str, Any]) -> None:
    pct = event.get("progress", "")
    msg = event.get("message", "")
    section = event.get("section", "")
    suffix = f" [{section}]" if section else ""
    print(f"  [{pct}%] {msg}{suffix}")


def main() -> int:
    """Headless CLI entry point."""
    import argparse
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent.parent
    sys.path.insert(0, str(root))

    from app.config import DEFAULT_LLM_MODEL, ensure_dirs
    from app.field_config import get_available_fields
    from app.pdf.generator import generate_paper_pdf
    from app.rag.indexer import build_index, get_index_stats

    parser = argparse.ArgumentParser(
        description="Offline research paper writer — headless CLI",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python -m app.pipeline.paper_pipeline --topic "Federated learning for healthcare"
  python -m app.pipeline.paper_pipeline --topic "Transformer efficiency" --field cs --model llama3:8b
  python -m app.pipeline.paper_pipeline --build-index --topic "Protein folding" --field biology
        """,
    )
    parser.add_argument("--topic", default=None, help="Research topic (min 5 chars)")
    parser.add_argument("--model", default=DEFAULT_LLM_MODEL, help="Ollama model name")
    parser.add_argument(
        "--field",
        default="general",
        choices=["general", "cs", "biology", "physics"],
        help="Research field for prompt tuning",
    )
    parser.add_argument("--build-index", action="store_true", help="Rebuild index before running")
    parser.add_argument("--no-pdf", action="store_true", help="Skip PDF generation")
    parser.add_argument("--output", default=None, help="Output markdown file path")
    parser.add_argument("--list-fields", action="store_true", help="List available fields and exit")
    args = parser.parse_args()

    if args.list_fields:
        for f in get_available_fields():
            print(f"  {f['id']:12} {f['name']}")
            if f.get("description"):
                print(f"               {f['description']}")
        return 0

    if len(args.topic) < 25:
        print("Error: --topic must be at least 25 characters")
        return 1

    ensure_dirs()

    if args.build_index:
        print("Building index from data/docs/...")
        result = build_index()
        print(f"  {result}")

    stats = get_index_stats()
    if stats["chunk_count"] == 0:
        print("Error: No documents indexed. Add PDFs to data/docs/ or use --build-index")
        return 1

    print(f"\nPaperForge CLI")
    print(f"  Topic:  {args.topic}")
    print(f"  Field:  {args.field}")
    print(f"  Model:  {args.model}")
    print(f"  Chunks: {stats['chunk_count']}")
    print()

    result = run_paper_pipeline(
        args.topic,
        args.model,
        field=args.field,
        on_progress=_cli_progress,
    )

    if not result.get("success"):
        print("Pipeline failed.")
        return 1

    print(f"\n[OK] Pipeline complete in {result['total_execution_time']}s")
    print(f"     Sources: {', '.join(result.get('sources', []))}")

    if args.output:
        out_path = Path(args.output)
        out_path.write_text(result["final_paper"], encoding="utf-8")
        print(f"     Markdown: {out_path}")

    if not args.no_pdf:
        pdf_path = generate_paper_pdf(
            result["final_paper"],
            args.topic,
            field=args.field,
            sources=result.get("sources"),
        )
        from pypdf import PdfReader
        print(f"     PDF pages: {len(PdfReader(str(pdf_path)).pages)}")
        print(f"     PDF: {pdf_path}")

    print(f"\n--- Paper preview (first 800 chars) ---\n")
    print(result["final_paper"][:800])
    print("\n...")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

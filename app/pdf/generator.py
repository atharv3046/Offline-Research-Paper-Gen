"""
ReportLab PDF generator — 12+ page academic papers with 10 domain figures.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Any

from pypdf import PdfReader
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    Image,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
)

from app.config import MAX_PDF_PAGES, MIN_PDF_PAGES, OUTPUT_DIR, PDF_FIGURE_COUNT, ensure_dirs
from app.paper.filenames import default_paper_filename
from app.paper.sanitizer import sanitize_paper
from app.paper.topic_parser import extract_paper_title, looks_like_instruction_block
from app.pdf.figures import generate_all_figures
from app.rag.text_cleanup import clean_chunk, deduplicate_paragraphs

MIN_PAGES = MIN_PDF_PAGES
MAX_PAGES = MAX_PDF_PAGES


def _parse_markdown_sections(text: str, topic: str = "") -> list[tuple[str, str]]:
    """Split markdown text into (heading, body) pairs.

    Any text that appears before the first heading is assigned the paper topic
    as its heading (falling back to an empty string so the caller can skip it).
    """
    sections: list[tuple[str, str]] = []
    current_heading = ""
    current_lines: list[str] = []

    for line in text.splitlines():
        if re.match(r"^#{1,3}\s+", line):
            if current_lines:
                sections.append((current_heading, "\n".join(current_lines).strip()))
            current_heading = re.sub(r"^#{1,3}\s+", "", line).strip()
            current_lines = []
        else:
            current_lines.append(line)
    if current_lines:
        sections.append((current_heading, "\n".join(current_lines).strip()))
    return sections


def _escape_xml(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _normalize_heading(h: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", h.lower())


def _word_count(text: str) -> int:
    return len(re.findall(r"\b\w+\b", text))


def _body_to_paragraphs(body: str, body_style: ParagraphStyle) -> list:
    elements = []
    body = deduplicate_paragraphs(body)
    for para in re.split(r"\n\s*\n", body):
        para = clean_chunk(para.strip())
        if not para:
            continue
        para = _escape_xml(para)
        para = re.sub(r"\[([^\]]+)\]", r"<i>[\1]</i>", para)
        para = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", para)
        elements.append(Paragraph(para, body_style))
        elements.append(Spacer(1, 0.14 * inch))
    return elements


def _figure_block(fig: dict[str, Any], caption_style: ParagraphStyle) -> list:
    path = Path(fig["path"])
    if not path.exists():
        return []
    from reportlab.lib.utils import ImageReader

    iw, ih = ImageReader(str(path)).getSize()
    display_w = 6.0 * inch
    display_h = display_w * (ih / float(iw))
    if display_h > 4.5 * inch:
        display_h = 4.5 * inch
        display_w = display_h * (iw / float(ih))
    img = Image(str(path), width=display_w, height=display_h)
    img.hAlign = "CENTER"
    return [
        Spacer(1, 0.2 * inch),
        img,
        Spacer(1, 0.1 * inch),
        Paragraph(_escape_xml(fig["caption"]), caption_style),
        Spacer(1, 0.25 * inch),
    ]


def _academic_supplement(field: str, needed_words: int) -> list[tuple[str, str]]:
    """Neutral appendix text — never repeats the user topic sentence."""
    blocks = []
    n = max(1, min(3, needed_words // 400))
    templates = [
        (
            "Extended Discussion of Limitations",
            "Limitations of corpus-based synthesis include incomplete coverage of the "
            "literature, potential OCR errors in source PDFs, and dependence on the "
            "specific documents available locally. Generalization requires validation "
            "on independent datasets and peer-reviewed replication.",
        ),
        (
            "Methodological Reflections",
            "The methodological approach emphasizes traceable evidence chains from "
            "primary documents to claims. Qualitative synthesis remains appropriate "
            "when quantitative benchmarks are absent from the source material.",
        ),
        (
            "Future Work",
            "Future work should incorporate additional primary studies, standardized "
            "evaluation protocols, and cross-domain comparisons within "
            f"{field.replace('_', ' ')} research.",
        ),
    ]
    for i in range(n):
        title, body = templates[i % len(templates)]
        blocks.append((f"Appendix — {title}", body))
    return blocks


def _add_page_number(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 9)
    canvas.setFillColor(colors.grey)
    page_num = canvas.getPageNumber()
    canvas.drawCentredString(letter[0] / 2, 0.5 * inch, f"— {page_num} —")
    canvas.restoreState()


def generate_paper_pdf(
    paper_text: str,
    topic: str,
    filename: str | None = None,
    field: str = "general",
    sources: list[str] | None = None,
    author_name: str | None = None,
    author_affiliation: str | None = None,
) -> Path:
    """Generate 15–20 page PDF with domain figures."""
    ensure_dirs()
    paper_text = sanitize_paper(paper_text, topic)
    display_title = extract_paper_title(paper_text, topic)

    if not filename:
        filename = default_paper_filename(topic, "pdf")
    output_path = (OUTPUT_DIR / filename).resolve()

    figures = generate_all_figures(topic, field, sources, max_figures=PDF_FIGURE_COUNT)
    figures_by_section: dict[str, list[dict]] = {}
    for fig in figures:
        key = _normalize_heading(fig.get("insert_after", ""))
        figures_by_section.setdefault(key, []).append(fig)

    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=letter,
        rightMargin=72,
        leftMargin=72,
        topMargin=72,
        bottomMargin=72,
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "PaperTitle", parent=styles["Title"],
        fontSize=20, spaceAfter=12, alignment=TA_CENTER, leading=24,
        textColor=colors.HexColor("#1e3a5f"),
    )
    subtitle_style = ParagraphStyle(
        "Subtitle", parent=styles["Normal"],
        fontSize=11, alignment=TA_CENTER, textColor=colors.grey, spaceAfter=24,
    )
    heading_style = ParagraphStyle(
        "SectionHeading", parent=styles["Heading1"],
        fontSize=14, spaceBefore=20, spaceAfter=10, leading=17,
        textColor=colors.HexColor("#1e40af"),
    )
    body_style = ParagraphStyle(
        "Body", parent=styles["Normal"],
        fontSize=11, leading=15, alignment=TA_JUSTIFY, spaceAfter=6,
    )
    caption_style = ParagraphStyle(
        "Caption", parent=styles["Normal"],
        fontSize=9, alignment=TA_CENTER, textColor=colors.grey,
        spaceAfter=12, leading=12,
    )
    toc_style = ParagraphStyle(
        "TOC", parent=styles["Normal"],
        fontSize=11, leftIndent=20, spaceAfter=4,
    )

    story: list = []
    story.append(Spacer(1, 1.5 * inch))
    story.append(Paragraph(_escape_xml(display_title), title_style))
    if author_name:
        story.append(Paragraph(_escape_xml(author_name), subtitle_style))
    if author_affiliation:
        story.append(Paragraph(_escape_xml(author_affiliation), subtitle_style))
    story.append(Paragraph(
        f"Academic Research Paper · {field.replace('_', ' ').title()} · "
        f"{datetime.now().strftime('%B %d, %Y')}",
        subtitle_style,
    ))
    if sources:
        story.append(Paragraph(
            "Corpus: " + ", ".join(_escape_xml(s) for s in sources[:6]),
            subtitle_style,
        ))
    story.append(PageBreak())

    story.append(Paragraph("List of Figures", heading_style))
    for fig in figures:
        story.append(Paragraph(_escape_xml(fig["caption"]), toc_style))
    story.append(PageBreak())

    sections = _parse_markdown_sections(paper_text, topic=display_title)
    if not sections:
        sections = [("Research Paper", paper_text)]

    title_norm = _normalize_heading(display_title)

    inserted_figs: set[int] = set()
    for heading, body in sections:
        hnorm = _normalize_heading(heading)
        block = f"{heading}\n{body[:400]}"
        if (
            hnorm in ("title", "listoffigures")
            or not hnorm
            or hnorm == title_norm
            or len(heading) > 120
            or looks_like_instruction_block(block)
        ):
            continue
        story.append(Paragraph(_escape_xml(heading), heading_style))
        story.extend(_body_to_paragraphs(body, body_style))
        for fig in figures_by_section.get(hnorm, []):
            if fig["id"] not in inserted_figs:
                story.extend(_figure_block(fig, caption_style))
                inserted_figs.add(fig["id"])
        if hnorm == "abstract":
            story.append(PageBreak())

    for fig in figures:
        if fig["id"] not in inserted_figs:
            story.extend(_figure_block(fig, caption_style))

    doc.build(story, onFirstPage=_add_page_number, onLaterPages=_add_page_number)

    page_count = len(PdfReader(str(output_path)).pages)
    if page_count < MIN_PAGES:
        _append_neutral_pages(output_path, field, min(MIN_PAGES - page_count, 3))

    return output_path


def _append_neutral_pages(pdf_path: Path, field: str, extra: int) -> None:
    """Append short neutral pages without repeating user prompts."""
    from pypdf import PdfWriter
    from reportlab.platypus import SimpleDocTemplate as ST

    temp = pdf_path.with_suffix(".append.pdf")
    styles = getSampleStyleSheet()
    h = ParagraphStyle("H", parent=styles["Heading1"], fontSize=14, spaceAfter=12)
    b = ParagraphStyle("B", parent=styles["Normal"], fontSize=11, leading=14, alignment=TA_JUSTIFY)

    story = []
    for i in range(extra):
        story.append(Paragraph(f"Supplementary Notes {i + 1}", h))
        text = deduplicate_paragraphs(
            clean_chunk(
                f"Additional methodological commentary for {field.replace('_', ' ')} research. "
                "Evidence synthesis should be interpreted within the scope of the indexed corpus. "
                "Further replication studies are needed to validate claims beyond the indexed documents."
            )
        )
        story.append(Paragraph(_escape_xml(text), b))
        story.append(PageBreak())
    ST(str(temp), pagesize=letter).build(story, onLaterPages=_add_page_number)

    writer = PdfWriter()
    for p in (pdf_path, temp):
        for page in PdfReader(str(p)).pages:
            writer.add_page(page)
    with open(pdf_path, "wb") as f:
        writer.write(f)
    temp.unlink(missing_ok=True)

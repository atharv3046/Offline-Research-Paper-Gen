"""
Word Document (DOCX) generator — converts paper markdown to a styled .docx file.
Uses python-docx; no external tools required.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Optional

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
from docx.shared import Inches, Pt, RGBColor

from app.config import OUTPUT_DIR, ensure_dirs


# ── helpers ────────────────────────────────────────────────────────────────


def _set_font(run, name: str = "Calibri", size_pt: int = 11,
              bold: bool = False, italic: bool = False,
              color: Optional[tuple] = None) -> None:
    run.font.name = name
    run.font.size = Pt(size_pt)
    run.font.bold = bold
    run.font.italic = italic
    if color:
        run.font.color.rgb = RGBColor(*color)


def _add_heading(doc: Document, text: str, level: int) -> None:
    """Add a styled heading paragraph."""
    p = doc.add_heading(text, level=level)
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    for run in p.runs:
        run.font.name = "Calibri"
        if level == 1:
            run.font.size = Pt(18)
            run.font.color.rgb = RGBColor(0x1e, 0x3a, 0x5f)
        elif level == 2:
            run.font.size = Pt(14)
            run.font.color.rgb = RGBColor(0x1e, 0x40, 0xaf)
        else:
            run.font.size = Pt(12)
            run.font.color.rgb = RGBColor(0x1e, 0x40, 0xaf)


def _add_body_paragraph(doc: Document, text: str) -> None:
    """Add a justified body text paragraph with inline bold/italic."""
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    p.paragraph_format.space_after = Pt(6)

    # Inline markdown: **bold**, *italic*, [citation]
    tokens = re.split(r"(\*\*[^*]+\*\*|\*[^*]+\*|\[[^\]]+\])", text)
    for tok in tokens:
        if tok.startswith("**") and tok.endswith("**"):
            run = p.add_run(tok[2:-2])
            _set_font(run, bold=True)
        elif tok.startswith("*") and tok.endswith("*"):
            run = p.add_run(tok[1:-1])
            _set_font(run, italic=True)
        elif tok.startswith("[") and tok.endswith("]"):
            run = p.add_run(tok)
            _set_font(run, italic=True, color=(0x1e, 0x40, 0xaf))
        else:
            run = p.add_run(tok)
            _set_font(run)


def _add_page_number(doc: Document) -> None:
    """Insert page numbers in the footer of every page."""
    section = doc.sections[0]
    footer = section.footer
    para = footer.paragraphs[0] if footer.paragraphs else footer.add_paragraph()
    para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = para.add_run()
    run.font.size = Pt(9)
    run.font.color.rgb = RGBColor(0x88, 0x88, 0x88)

    fldChar1 = OxmlElement("w:fldChar")
    fldChar1.set(qn("w:fldCharType"), "begin")
    instrText = OxmlElement("w:instrText")
    instrText.text = "PAGE"
    fldChar2 = OxmlElement("w:fldChar")
    fldChar2.set(qn("w:fldCharType"), "end")

    run._r.append(fldChar1)
    run._r.append(instrText)
    run._r.append(fldChar2)


def _parse_markdown_to_blocks(text: str) -> list[dict]:
    """Parse markdown into a list of {type, level, content} blocks."""
    blocks: list[dict] = []
    for line in text.splitlines():
        m = re.match(r"^(#{1,3})\s+(.*)", line)
        if m:
            blocks.append({"type": "heading", "level": len(m.group(1)), "content": m.group(2).strip()})
        elif line.strip():
            # Accumulate body text — merge consecutive non-heading lines
            if blocks and blocks[-1]["type"] == "body_line":
                blocks[-1]["content"] += " " + line.strip()
            else:
                blocks.append({"type": "body_line", "content": line.strip()})
        else:
            # Blank line = paragraph break
            blocks.append({"type": "break"})
    return blocks


# ── main export function ─────────────────────────────────────────────────


def generate_paper_docx(
    paper_text: str,
    topic: str,
    filename: str | None = None,
    field: str = "general",
    sources: list[str] | None = None,
) -> Path:
    """Convert markdown paper text to a styled Word document."""
    ensure_dirs()

    safe_topic = re.sub(r"[^\w\s-]", "", topic)[:60].strip().replace(" ", "_")
    if not filename:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"paper_{safe_topic}_{timestamp}.docx"
    output_path = OUTPUT_DIR / filename

    doc = Document()

    # ── Page setup ──────────────────────────────────────────────────────
    section = doc.sections[0]
    section.page_width = Inches(8.5)
    section.page_height = Inches(11)
    section.left_margin = Inches(1)
    section.right_margin = Inches(1)
    section.top_margin = Inches(1)
    section.bottom_margin = Inches(1)

    # Default paragraph style
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(11)

    # ── Cover page ──────────────────────────────────────────────────────
    doc.add_paragraph()  # top spacer
    doc.add_paragraph()

    title_para = doc.add_paragraph()
    title_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title_run = title_para.add_run(topic)
    _set_font(title_run, size_pt=22, bold=True, color=(0x1e, 0x3a, 0x5f))

    sub_para = doc.add_paragraph()
    sub_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sub_run = sub_para.add_run(
        f"Academic Research Paper  ·  {field.replace('_', ' ').title()}  ·  "
        f"{datetime.now().strftime('%B %d, %Y')}"
    )
    _set_font(sub_run, size_pt=11, color=(0x66, 0x66, 0x66))

    if sources:
        src_para = doc.add_paragraph()
        src_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        src_run = src_para.add_run("Corpus: " + ", ".join(sources[:6]))
        _set_font(src_run, size_pt=10, italic=True, color=(0x88, 0x88, 0x88))

    doc.add_page_break()

    # ── Body from markdown ───────────────────────────────────────────────
    blocks = _parse_markdown_to_blocks(paper_text)
    pending_lines: list[str] = []

    def flush_pending():
        if pending_lines:
            combined = " ".join(pending_lines).strip()
            if combined:
                _add_body_paragraph(doc, combined)
            pending_lines.clear()

    for block in blocks:
        if block["type"] == "heading":
            flush_pending()
            lvl = block["level"]
            _add_heading(doc, block["content"], level=min(lvl, 3))
        elif block["type"] == "body_line":
            pending_lines.append(block["content"])
        elif block["type"] == "break":
            flush_pending()

    flush_pending()

    # ── Footer with page numbers ─────────────────────────────────────────
    _add_page_number(doc)

    doc.save(str(output_path))
    return output_path

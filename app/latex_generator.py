"""
LaTeX Generator — converts paper markdown to a styled IEEEtran LaTeX document.
Includes synthetic figures and compiled bibliography.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Any

from app.config import OUTPUT_DIR, ensure_dirs
from app.pdf.figures import generate_all_figures


def _normalize_heading(h: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", h.lower())


def escape_latex(text: str) -> str:
    """Escape special LaTeX characters in plain text."""
    if not text:
        return ""
    
    # Order matters: backslash must be first
    replacements = [
        ('\\', '\\textbackslash{}'),
        ('&', '\\&'),
        ('%', '\\%'),
        ('$', '\\$'),
        ('#', '\\#'),
        ('_', '\\_'),
        ('{', '\\{'),
        ('}', '\\}'),
        ('~', '\\textasciitilde{}'),
        ('^', '\\textasciicircum{}'),
    ]
    
    for orig, rep in replacements:
        text = text.replace(orig, rep)
        
    return text


def convert_inline_markdown(text: str) -> str:
    """Convert inline markdown (*italic*, **bold**, `code`, [citations]) to LaTeX."""
    if not text:
        return ""
        
    # Replace double quotes with LaTeX open/close quotes
    text = re.sub(r'"([^"]+)"', r"``\1''", text)
    
    # Match inline bold, italic, code, and citation patterns
    # Format: [N] where N is numeric
    pattern = re.compile(r'(\*\*[^*]+\*\*|\*[^*]+\*|`[^`]+`|\[\d+(?:\s*,\s*\d+)*\])')
    tokens = pattern.split(text)
    
    result = []
    for token in tokens:
        if token.startswith('**') and token.endswith('**'):
            inner = token[2:-2]
            result.append(f"\\textbf{{{escape_latex(inner)}}}")
        elif token.startswith('*') and token.endswith('*'):
            inner = token[1:-1]
            result.append(f"\\textit{{{escape_latex(inner)}}}")
        elif token.startswith('`') and token.endswith('`'):
            inner = token[1:-1]
            result.append(f"\\texttt{{{escape_latex(inner)}}}")
        elif token.startswith('[') and token.endswith(']'):
            inner = token[1:-1]
            if re.match(r'^\d+(?:\s*,\s*\d+)*$', inner):
                result.append(f"\\cite{{{inner}}}")
            else:
                result.append(f"[{escape_latex(inner)}]")
        else:
            result.append(escape_latex(token))
            
    return "".join(result)


def convert_body_paragraph_to_latex(para: str) -> str:
    """Convert a paragraph block (including lists/blockquotes/code) to LaTeX."""
    lines = para.splitlines()
    if not lines:
        return ""
        
    # 1. Code block check
    if para.startswith("```") and para.endswith("```"):
        code_lines = lines[1:-1]
        code_content = "\n".join(code_lines)
        return f"\\begin{{verbatim}}\n{code_content}\n\\end{{verbatim}}"
        
    # 2. Bulleted list check
    if any(line.strip().startswith(('-', '*')) for line in lines if line.strip()):
        latex_lines = ["\\begin{itemize}"]
        for line in lines:
            line_str = line.strip()
            if not line_str:
                continue
            if line_str.startswith(('-', '*')):
                item_text = re.sub(r'^[-*]\s*', '', line_str)
                latex_lines.append(f"  \\item {convert_inline_markdown(item_text)}")
            else:
                latex_lines.append(f"    {convert_inline_markdown(line_str)}")
        latex_lines.append("\\end{itemize}")
        return "\n".join(latex_lines)
        
    # 3. Numbered list check
    if any(re.match(r'^\d+\.\s+', line.strip()) for line in lines if line.strip()):
        latex_lines = ["\\begin{enumerate}"]
        for line in lines:
            line_str = line.strip()
            if not line_str:
                continue
            m = re.match(r'^\d+\.\s+(.*)', line_str)
            if m:
                item_text = m.group(1)
                latex_lines.append(f"  \\item {convert_inline_markdown(item_text)}")
            else:
                latex_lines.append(f"    {convert_inline_markdown(line_str)}")
        latex_lines.append("\\end{enumerate}")
        return "\n".join(latex_lines)
        
    # 4. Blockquote check
    if any(line.strip().startswith('>') for line in lines if line.strip()):
        latex_lines = ["\\begin{quote}"]
        for line in lines:
            line_str = line.strip()
            if not line_str:
                continue
            quote_text = re.sub(r'^>\s*', '', line_str)
            latex_lines.append(convert_inline_markdown(quote_text))
        latex_lines.append("\\end{quote}")
        return "\n".join(latex_lines)
        
    # 5. Regular paragraph
    return convert_inline_markdown(para)


def parse_markdown_to_latex_blocks(markdown_text: str) -> list[dict[str, Any]]:
    """Parse markdown into heading, code, and paragraph blocks."""
    blocks = []
    lines = markdown_text.splitlines()
    
    in_code_block = False
    code_block_lines = []
    
    current_paragraph_lines = []
    
    for line in lines:
        stripped = line.strip()
        
        # Code block toggle
        if stripped.startswith("```"):
            if in_code_block:
                blocks.append({
                    "type": "code",
                    "content": "\n".join(code_block_lines)
                })
                code_block_lines = []
                in_code_block = False
            else:
                if current_paragraph_lines:
                    blocks.append({
                        "type": "paragraph",
                        "content": "\n".join(current_paragraph_lines)
                    })
                    current_paragraph_lines = []
                in_code_block = True
            continue
            
        if in_code_block:
            code_block_lines.append(line)
            continue
            
        # Heading match
        m = re.match(r'^(#{1,5})\s+(.*)', line)
        if m:
            if current_paragraph_lines:
                blocks.append({
                    "type": "paragraph",
                    "content": "\n".join(current_paragraph_lines)
                })
                current_paragraph_lines = []
            
            blocks.append({
                "type": "heading",
                "level": len(m.group(1)),
                "content": m.group(2).strip()
            })
            continue
            
        # Empty line = paragraph boundary
        if not stripped:
            if current_paragraph_lines:
                blocks.append({
                    "type": "paragraph",
                    "content": "\n".join(current_paragraph_lines)
                })
                current_paragraph_lines = []
            continue
            
        current_paragraph_lines.append(line)
        
    if current_paragraph_lines:
        blocks.append({
            "type": "paragraph",
            "content": "\n".join(current_paragraph_lines)
        })
        
    return blocks


def parse_references_to_bibitem(body_blocks: list[dict[str, Any]]) -> str:
    """Parse bibliography entries from References section into \\bibitem format."""
    bib_items = []
    ref_lines = []
    for block in body_blocks:
        if block["type"] == "paragraph":
            ref_lines.extend(block["content"].splitlines())
            
    for line in ref_lines:
        line_str = line.strip()
        if not line_str:
            continue
        # Check if starts with [N]
        m = re.match(r'^\[(\d+)\]\s+(.*)', line_str)
        if m:
            ref_num = m.group(1)
            ref_text = m.group(2)
            # Escape text and replace double quotes with LaTeX double quotes
            escaped_text = escape_latex(ref_text)
            escaped_text = re.sub(r'"([^"]+)"', r"``\1''", escaped_text)
            bib_items.append(f"\\bibitem{{{ref_num}}} {escaped_text}")
        else:
            bib_items.append(f"% {escape_latex(line_str)}")
            
    if not bib_items:
        return ""
        
    latex_bib = ["\\begin{thebibliography}{99}"]
    latex_bib.extend(bib_items)
    latex_bib.append("\\end{thebibliography}")
    return "\n".join(latex_bib)


def generate_paper_latex(
    paper_text: str,
    topic: str,
    filename: str | None = None,
    field: str = "general",
    sources: list[str] | None = None,
) -> Path:
    """Generate professional IEEEtran LaTeX document representing the paper."""
    ensure_dirs()
    
    safe_topic = re.sub(r"[^\w\s-]", "", topic)[:60].strip().replace(" ", "_")
    if not filename:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"paper_{safe_topic}_{timestamp}.tex"
    output_path = OUTPUT_DIR / filename
    
    # Generate all synthetic figures
    figures = generate_all_figures(topic, field, sources)
    figures_by_section: dict[str, list[dict]] = {}
    for fig in figures:
        key = _normalize_heading(fig.get("insert_after", ""))
        figures_by_section.setdefault(key, []).append(fig)
        
    # Standard IEEEtran keywords
    field_keywords = {
        "cs": "Deep Learning, Neural Networks, Computational Intelligence, Systems Architecture",
        "biology": "Genomics, Gene Therapy, Molecular Biology, Computational Biology, Bioinformatics",
        "physics": "Quantum Mechanics, Condensed Matter, Astrophysics, Particle Physics, Statistical Mechanics",
        "general": "RAG, Information Retrieval, Large Language Models, Knowledge Synthesis"
    }
    keywords = field_keywords.get(field, field_keywords["general"])
    
    # Title and authors
    escaped_title = escape_latex(topic)
    
    latex_doc = [
        "\\documentclass[conference]{IEEEtran}",
        "\\usepackage{cite}",
        "\\usepackage{amsmath,amssymb,amsfonts}",
        "\\usepackage{algorithmic}",
        "\\usepackage{graphicx}",
        "\\usepackage{textcomp}",
        "\\usepackage{xcolor}",
        "\\usepackage{booktabs}",
        "\\usepackage{hyperref}",
        "",
        "\\begin{document}",
        "",
        f"\\title{{{escaped_title}}}",
        "",
        "\\author{\\IEEEauthorblockN{Anonymous Author(s)}",
        "\\IEEEauthorblockA{\\textit{Affiliation/Institution} \\\\",
        "City, Country \\\\",
        "Email/Contact}}",
        "",
        "\\maketitle",
        ""
    ]
    
    # Parse blocks from markdown
    blocks = parse_markdown_to_latex_blocks(paper_text)
    
    # Group blocks into sections
    sections = []
    current_section = {"heading": None, "body": []}
    for block in blocks:
        if block["type"] == "heading":
            if current_section["heading"] or current_section["body"]:
                sections.append(current_section)
            current_section = {"heading": block, "body": []}
        else:
            current_section["body"].append(block)
    if current_section["heading"] or current_section["body"]:
        sections.append(current_section)
        
    inserted_figs = set()
    has_abstract = False
    
    # Process sections
    for sec in sections:
        heading_block = sec["heading"]
        body_blocks = sec["body"]
        
        if not heading_block:
            # Paragraphs before first heading, write as body
            for b in body_blocks:
                latex_doc.append(convert_body_paragraph_to_latex(b["content"]))
                latex_doc.append("")
            continue
            
        heading_text = heading_block["content"]
        hnorm = _normalize_heading(heading_text)
        
        # 1. Abstract handling
        if hnorm == "abstract":
            has_abstract = True
            latex_doc.append("\\begin{abstract}")
            for b in body_blocks:
                latex_doc.append(convert_body_paragraph_to_latex(b["content"]))
            latex_doc.append("\\end{abstract}")
            latex_doc.append("")
            
            # Keywords right after abstract
            latex_doc.append("\\begin{IEEEkeywords}")
            latex_doc.append(keywords)
            latex_doc.append("\\end{IEEEkeywords}")
            latex_doc.append("")
            continue
            
        # 2. References handling
        if hnorm == "references":
            bib_latex = parse_references_to_bibitem(body_blocks)
            if bib_latex:
                # Add any leftover figures before the bibliography
                for fig in figures:
                    if fig["id"] not in inserted_figs:
                        is_wide = fig["id"] in (1, 2, 10)
                        fig_env = "figure*" if is_wide else "figure"
                        fig_width = "0.95\\linewidth" if is_wide else "0.9\\linewidth"
                        
                        # Relative path from output dir
                        rel_path = f"figures/{fig['path'].name}"
                        
                        latex_doc.append(f"\\begin{{{fig_env}}}[htbp]")
                        latex_doc.append(f"\\centering")
                        latex_doc.append(f"\\includegraphics[width={fig_width}]{{{rel_path}}}")
                        latex_doc.append(f"\\caption{{{escape_latex(fig['caption'])}}}")
                        latex_doc.append(f"\\label{{fig:fig{fig['id']}}}")
                        latex_doc.append(f"\\end{{{fig_env}}}")
                        latex_doc.append("")
                        inserted_figs.add(fig["id"])
                
                latex_doc.append(bib_latex)
            continue
            
        # 3. Standard Heading
        heading_level = heading_block["level"]
        if heading_level == 1:
            latex_doc.append(f"\\section{{{escape_latex(heading_text)}}}")
        elif heading_level == 2:
            latex_doc.append(f"\\subsection{{{escape_latex(heading_text)}}}")
        else:
            latex_doc.append(f"\\subsubsection{{{escape_latex(heading_text)}}}")
        latex_doc.append("")
        
        # 4. Write section body blocks
        for b in body_blocks:
            if b["type"] == "code":
                latex_doc.append(f"\\begin{{verbatim}}\n{b['content']}\n\\end{{verbatim}}")
            else:
                latex_doc.append(convert_body_paragraph_to_latex(b["content"]))
            latex_doc.append("")
            
        # 5. Insert section figures
        for fig in figures_by_section.get(hnorm, []):
            if fig["id"] not in inserted_figs:
                is_wide = fig["id"] in (1, 2, 10)
                fig_env = "figure*" if is_wide else "figure"
                fig_width = "0.95\\linewidth" if is_wide else "0.9\\linewidth"
                
                # Relative path from output dir
                rel_path = f"figures/{fig['path'].name}"
                
                latex_doc.append(f"\\begin{{{fig_env}}}[htbp]")
                latex_doc.append(f"\\centering")
                latex_doc.append(f"\\includegraphics[width={fig_width}]{{{rel_path}}}")
                latex_doc.append(f"\\caption{{{escape_latex(fig['caption'])}}}")
                latex_doc.append(f"\\label{{fig:fig{fig['id']}}}")
                latex_doc.append(f"\\end{{{fig_env}}}")
                latex_doc.append("")
                inserted_figs.add(fig["id"])
                
    # Close document
    latex_doc.append("\\end{document}")
    
    # Save the file
    content = "\n".join(latex_doc)
    output_path.write_text(content, encoding="utf-8")
    
    return output_path

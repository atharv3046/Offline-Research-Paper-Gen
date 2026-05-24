"""
ChromaDB + Sentence Transformers RAG indexer.
Full-document extraction + recursive text splitting for dense chunking.
"""

from __future__ import annotations

import hashlib
import logging
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

import chromadb
from chromadb.config import Settings
from pypdf import PdfReader
from sentence_transformers import SentenceTransformer

from app.config import (
    ALLOWED_EXTENSIONS,
    CHROMA_COLLECTION,
    CHROMA_DIR,
    CHUNK_OVERLAP,
    CHUNK_SIZE,
    DOCS_DIR,
    EMBEDDING_MODEL,
    LITERATURE_RERANK_K,
    LITERATURE_RETRIEVE_K,
    RETRIEVAL_TOP_K,
    ensure_dirs,
)
from app.rag.text_cleanup import clean_chunk
from app.rag.text_splitter import RecursiveCharacterTextSplitter

logger = logging.getLogger(__name__)

_embedding_model: SentenceTransformer | None = None
_chroma_client: chromadb.PersistentClient | None = None
_splitter = RecursiveCharacterTextSplitter(
    chunk_size=CHUNK_SIZE,
    chunk_overlap=CHUNK_OVERLAP,
)


def _get_embedding_model() -> SentenceTransformer:
    global _embedding_model
    if _embedding_model is None:
        logger.info("Loading embedding model: %s", EMBEDDING_MODEL)
        _embedding_model = SentenceTransformer(EMBEDDING_MODEL)
    return _embedding_model


def _get_chroma_client() -> chromadb.PersistentClient:
    global _chroma_client
    ensure_dirs()
    if _chroma_client is None:
        _chroma_client = chromadb.PersistentClient(
            path=str(CHROMA_DIR),
            settings=Settings(anonymized_telemetry=False),
        )
    return _chroma_client


def _get_collection():
    client = _get_chroma_client()
    return client.get_or_create_collection(
        name=CHROMA_COLLECTION,
        metadata={"hnsw:space": "cosine"},
    )


def _page_for_offset(page_offsets: list[tuple[int, int]], char_pos: int) -> int:
    """Map character offset in full document to PDF page number."""
    for page_num, start in page_offsets:
        if char_pos >= start:
            page = page_num
        else:
            break
    return page


def _make_chunks_from_text(
    text: str,
    source: str,
    page_offsets: list[tuple[int, int]] | None = None,
) -> list[dict[str, Any]]:
    """Split full document text into chunks with metadata."""
    text = text.strip()
    if not text:
        return []

    page_offsets = page_offsets or [(1, 0)]
    split_texts = _splitter.split_text(text)
    chunks: list[dict[str, Any]] = []

    search_from = 0
    for idx, chunk_text in enumerate(split_texts):
        chunk_text = clean_chunk(chunk_text)
        if not chunk_text or len(chunk_text) < 40:
            continue
        pos = text.find(chunk_text, search_from)
        if pos < 0:
            pos = text.find(chunk_text[: min(80, len(chunk_text))])
        if pos < 0:
            pos = idx * CHUNK_SIZE
        search_from = max(0, pos + 1)
        page = _page_for_offset(page_offsets, pos)

        chunk_id = hashlib.md5(
            f"{source}:{page}:{idx}:{chunk_text[:60]}".encode()
        ).hexdigest()
        chunks.append(
            {
                "id": chunk_id,
                "text": chunk_text,
                "metadata": {
                    "source": source,
                    "page": page,
                    "chunk_index": idx,
                },
            }
        )
    return chunks


def _extract_pdf(path: Path) -> list[dict[str, Any]]:
    """Extract all pages and chunk the full document (not one chunk per page)."""
    reader = PdfReader(str(path))
    page_parts: list[str] = []
    page_offsets: list[tuple[int, int]] = []
    offset = 0

    for page_num, page in enumerate(reader.pages, start=1):
        page_text = clean_chunk(page.extract_text() or "")
        if not page_text:
            continue
        page_offsets.append((page_num, offset))
        marker = f"\n\n[PAGE {page_num}]\n"
        page_parts.append(marker + page_text)
        offset += len(marker) + len(page_text)

    if not page_parts:
        logger.warning("No extractable text in PDF: %s", path.name)
        return []

    full_text = "".join(page_parts)
    chunks = _make_chunks_from_text(full_text, path.name, page_offsets)
    logger.info(
        "PDF %s: %d pages with text -> %d chunks (size=%d overlap=%d)",
        path.name,
        len(page_offsets),
        len(chunks),
        CHUNK_SIZE,
        CHUNK_OVERLAP,
    )
    return chunks


def _extract_text_file(path: Path) -> list[dict[str, Any]]:
    text = path.read_text(encoding="utf-8", errors="ignore")
    return _make_chunks_from_text(text, path.name, [(1, 0)])


def _extract_docx(path: Path) -> list[dict[str, Any]]:
    from docx import Document
    doc = Document(str(path))
    text_parts: list[str] = []
    for para in doc.paragraphs:
        if para.text.strip():
            text_parts.append(para.text.strip())
    for table in doc.tables:
        for row in table.rows:
            row_text = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if row_text:
                unique_row_text = []
                for val in row_text:
                    if not unique_row_text or unique_row_text[-1] != val:
                        unique_row_text.append(val)
                text_parts.append(" | ".join(unique_row_text))
    full_text = "\n\n".join(text_parts)
    return _make_chunks_from_text(full_text, path.name, [(1, 0)])


def _load_document_chunks(path: Path) -> list[dict[str, Any]]:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return _extract_pdf(path)
    if suffix in {".txt", ".md"}:
        return _extract_text_file(path)
    if suffix == ".docx":
        return _extract_docx(path)
    return []


def _embed_texts(texts: list[str]) -> list[list[float]]:
    model = _get_embedding_model()
    return model.encode(texts, show_progress_bar=False).tolist()


def build_index(
    docs_dir: Path | None = None,
    specific_files: list[str] | None = None,
) -> dict[str, Any]:
    """Index all or specific documents into ChromaDB."""
    ensure_dirs()
    target_dir = Path(docs_dir or DOCS_DIR)
    collection = _get_collection()

    if specific_files:
        files = [target_dir / name for name in specific_files]
    else:
        files = [
            f
            for f in target_dir.iterdir()
            if f.is_file() and f.suffix.lower() in ALLOWED_EXTENSIONS
        ]

    if not files:
        return {"success": False, "message": "No documents found to index", "chunks": 0}

    total_chunks = 0
    indexed_files: list[str] = []
    per_file_counts: dict[str, int] = {}

    for file_path in files:
        if not file_path.exists():
            logger.warning("File not found: %s", file_path)
            continue

        _remove_source_from_collection(collection, file_path.name)
        chunks = _load_document_chunks(file_path)
        if not chunks:
            logger.warning("No text extracted from %s", file_path.name)
            continue

        batch_size = 100
        for i in range(0, len(chunks), batch_size):
            batch = chunks[i : i + batch_size]
            texts = [c["text"] for c in batch]
            embeddings = _embed_texts(texts)
            collection.add(
                ids=[c["id"] for c in batch],
                documents=texts,
                embeddings=embeddings,
                metadatas=[c["metadata"] for c in batch],
            )

        total_chunks += len(chunks)
        per_file_counts[file_path.name] = len(chunks)
        indexed_files.append(file_path.name)
        logger.info("Indexed %s (%d chunks)", file_path.name, len(chunks))

    return {
        "success": True,
        "message": f"Indexed {len(indexed_files)} file(s)",
        "files": indexed_files,
        "chunks": total_chunks,
        "chunks_per_file": per_file_counts,
    }


def _remove_source_from_collection(collection, source: str) -> None:
    try:
        existing = collection.get(where={"source": source})
        if existing and existing.get("ids"):
            collection.delete(ids=existing["ids"])
    except Exception as exc:
        logger.warning("Could not remove existing chunks for %s: %s", source, exc)


def remove_document_from_index(filename: str) -> bool:
    collection = _get_collection()
    _remove_source_from_collection(collection, filename)
    return True


def rebuild_index() -> dict[str, Any]:
    try:
        client = _get_chroma_client()
        client.delete_collection(CHROMA_COLLECTION)
    except Exception:
        pass
    global _chroma_client
    _chroma_client = None
    return build_index()


def retrieve(query: str, k: int | None = None) -> list[dict[str, Any]]:
    """Retrieve top-k relevant chunks (cosine distance, lower = better)."""
    k = k or RETRIEVAL_TOP_K
    collection = _get_collection()
    count = collection.count()
    if count == 0:
        return []

    query_embedding = _embed_texts([query])[0]
    n_fetch = min(max(k * 3, k), count)
    results = collection.query(
        query_embeddings=[query_embedding],
        n_results=n_fetch,
        include=["documents", "metadatas", "distances"],
    )

    passages: list[dict[str, Any]] = []
    docs = results.get("documents", [[]])[0]
    metas = results.get("metadatas", [[]])[0]
    distances = results.get("distances", [[]])[0]

    seen: set[str] = set()
    for text, meta, distance in zip(docs, metas, distances):
        key = text[:120]
        if key in seen:
            continue
        seen.add(key)
        passages.append(
            {
                "text": text,
                "metadata": meta or {},
                "distance": distance,
                "score": 1.0 - distance if distance is not None else 0.0,
            }
        )
        if len(passages) >= k:
            break
    return passages


def _dedupe_passages(passages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for p in passages:
        key = p["text"][:100]
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out


def summarize_passages(passages: list[dict[str, Any]], max_chars: int = 14000) -> str:
    """Group retrieved chunks by source for literature-review grounding."""
    if not passages:
        return "No excerpts retrieved from uploaded papers."

    by_source: dict[str, list[dict]] = defaultdict(list)
    for p in passages:
        src = p.get("metadata", {}).get("source", "Unknown")
        by_source[src].append(p)

    parts: list[str] = []
    total = 0
    for source in sorted(by_source.keys()):
        header = f"=== UPLOADED PAPER: {source} ===\n"
        if total + len(header) > max_chars:
            break
        parts.append(header)
        total += len(header)

        chunks = sorted(by_source[source], key=lambda x: x.get("distance", 999))
        for i, p in enumerate(chunks, 1):
            page = p.get("metadata", {}).get("page", -1)
            page_lbl = f" (page {page})" if page and int(page) > 0 else ""
            block = f"[Excerpt {i}{page_lbl}]\n{p['text']}\n\n"
            if total + len(block) > max_chars:
                break
            parts.append(block)
            total += len(block)

    return "".join(parts)


def retrieve_for_literature(
    query: str,
    k: int | None = None,
) -> tuple[list[dict[str, Any]], str]:
    """
    Literature review retrieval: fetch many candidates, rerank, return top 8-12 + summary.
    """
    k = k or LITERATURE_RERANK_K
    collection = _get_collection()
    count = collection.count()
    if count == 0:
        return [], "No documents in knowledge base."

    fetch_k = min(LITERATURE_RETRIEVE_K, count)
    query_embedding = _embed_texts([query])[0]
    results = collection.query(
        query_embeddings=[query_embedding],
        n_results=fetch_k,
        include=["documents", "metadatas", "distances"],
    )

    candidates: list[dict[str, Any]] = []
    docs = results.get("documents", [[]])[0]
    metas = results.get("metadatas", [[]])[0]
    distances = results.get("distances", [[]])[0]

    for text, meta, distance in zip(docs, metas, distances):
        candidates.append(
            {
                "text": text,
                "metadata": meta or {},
                "distance": distance,
                "score": 1.0 - (distance or 1.0),
            }
        )

    # Rerank by similarity score (higher = better)
    candidates.sort(key=lambda x: x.get("score", 0), reverse=True)
    reranked = _dedupe_passages(candidates)[:k]
    summary = summarize_passages(reranked)
    return reranked, summary


def format_context(passages: list[dict[str, Any]], max_chars: int = 6000) -> str:
    """Format retrieved passages as numbered context for LLM prompts."""
    if not passages:
        return "No relevant context retrieved from the knowledge base."

    parts: list[str] = []
    total = 0
    for i, passage in enumerate(passages, 1):
        source = passage["metadata"].get("source", "Unknown")
        page = passage["metadata"].get("page", -1)
        page_label = f", p.{page}" if page and int(page) > 0 else ""
        block = f"[{i}] Source: {source}{page_label}\n{passage['text']}\n"
        if total + len(block) > max_chars:
            break
        parts.append(block)
        total += len(block)
    return "\n".join(parts)


def get_index_stats() -> dict[str, Any]:
    collection = _get_collection()
    return {
        "collection": CHROMA_COLLECTION,
        "chunk_count": collection.count(),
        "chroma_dir": str(CHROMA_DIR),
        "docs_dir": str(DOCS_DIR),
        "chunk_size": CHUNK_SIZE,
        "chunk_overlap": CHUNK_OVERLAP,
    }


def get_chunks_per_source() -> dict[str, int]:
    """Count indexed chunks per source file (real data for figures)."""
    collection = _get_collection()
    count = collection.count()
    if count == 0:
        return {}
    try:
        data = collection.get(limit=count, include=["metadatas"])
        totals: dict[str, int] = {}
        for meta in data.get("metadatas") or []:
            if meta and meta.get("source"):
                src = meta["source"]
                totals[src] = totals.get(src, 0) + 1
        return totals
    except Exception:
        return {}


def list_indexed_sources() -> list[str]:
    """Return unique source filenames in the index."""
    collection = _get_collection()
    count = collection.count()
    if count == 0:
        return []
    try:
        data = collection.get(limit=count, include=["metadatas"])
        sources = set()
        for meta in data.get("metadatas") or []:
            if meta and meta.get("source"):
                sources.add(meta["source"])
        return sorted(sources)
    except Exception:
        return []

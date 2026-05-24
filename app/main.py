"""
FastAPI backend for the offline research paper writing system.
Served at http://localhost:8000
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import threading
from datetime import datetime
from pathlib import Path
from queue import Empty, Queue
from typing import List

import requests
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.config import DEFAULT_LLM_MODEL, DOCS_DIR, OLLAMA_URL, OUTPUT_DIR, ensure_dirs
from app.field_config import get_available_fields
from app.pdf.generator import generate_paper_pdf
from app.docx_generator import generate_paper_docx
from app.pipeline.paper_pipeline import run_paper_pipeline
from app.progress_jobs import (
    complete_job,
    create_job,
    fail_job,
    get_job,
    record_progress,
)
from app.rag.indexer import (
    build_index,
    get_index_stats,
    rebuild_index,
    remove_document_from_index,
)

import sys

if sys.platform == "win32":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

ensure_dirs()

app = FastAPI(
    title="Offline Research Paper Writer",
    description="100% local RAG + multi-agent paper generation",
    version="1.0.0",
)


@app.on_event("startup")
def warmup_rag_models():
    """Preload embedding model so first generate does not stall progress UI."""

    def _warmup():
        try:
            from app.rag.indexer import get_index_stats

            get_index_stats()
            logger.info("RAG embedding model warmup started")
        except Exception as exc:
            logger.warning("RAG warmup failed: %s", exc)

    threading.Thread(target=_warmup, daemon=True).start()

ROOT = Path(__file__).resolve().parent.parent
frontend_dir = ROOT / "frontend"
docs_dir = DOCS_DIR

app.mount("/static/docs", StaticFiles(directory=str(docs_dir)), name="docs")
app.mount("/static", StaticFiles(directory=str(frontend_dir)), name="static")
app.mount("/output", StaticFiles(directory=str(OUTPUT_DIR)), name="output")


@app.get("/favicon.ico")
def favicon():
    """Avoid 404 in browser console; returns minimal 1x1 icon."""
    from fastapi.responses import Response
    # Minimal valid ICO (transparent)
    ico = (
        b"\x00\x00\x01\x00\x01\x00\x10\x10\x00\x00\x01\x00\x20\x00"
        b"\x68\x04\x00\x00\x16\x00\x00\x00"
    )
    return Response(content=ico, media_type="image/x-icon")


@app.get("/")
def read_index():
    return FileResponse(
        frontend_dir / "index.html",
        headers={"Cache-Control": "no-cache"},
    )

@app.get("/chatbot")
def read_chatbot():
    return FileResponse(os.path.join(frontend_dir, "chatbot.html"))


class PaperRequest(BaseModel):
    topic: str = Field(..., min_length=5, max_length=500)
    model: str = DEFAULT_LLM_MODEL
    field: str = "general"
    generate_pdf: bool = True
    generate_docx: bool = True
    generate_latex: bool = True


@app.get("/api/fields")
async def list_fields():
    return {"success": True, "fields": get_available_fields()}


class FileInfo(BaseModel):
    name: str
    size: int
    modified: float
    type: str


@app.get("/api/health")
async def health_check():
    ollama_ok = False
    ollama_models: list[str] = []
    try:
        resp = requests.get(f"{OLLAMA_URL}/api/tags", timeout=5)
        if resp.ok:
            ollama_ok = True
            ollama_models = [m["name"] for m in resp.json().get("models", [])]
    except Exception as exc:
        logger.warning("Ollama health check failed: %s", exc)

    index_stats = get_index_stats()
    file_count = len(list(docs_dir.glob("*"))) if docs_dir.exists() else 0

    return {
        "status": "healthy" if ollama_ok else "degraded",
        "ollama": {"url": OLLAMA_URL, "reachable": ollama_ok, "models": ollama_models},
        "index": index_stats,
        "docs": {"path": str(docs_dir), "file_count": file_count},
        "output_dir": str(OUTPUT_DIR),
    }


@app.get("/api/files")
async def list_files():
    files: List[FileInfo] = []
    for file_path in docs_dir.iterdir():
        if file_path.is_file():
            stat = file_path.stat()
            files.append(
                FileInfo(
                    name=file_path.name,
                    size=stat.st_size,
                    modified=stat.st_mtime,
                    type=file_path.suffix.lower(),
                )
            )
    files.sort(key=lambda x: x.modified, reverse=True)
    return {
        "success": True,
        "files": [f.model_dump() for f in files],
        "total_count": len(files),
        "total_size": sum(f.size for f in files),
    }


@app.post("/api/upload")
async def upload_file(file: UploadFile = File(...)):
    allowed = {".pdf", ".txt", ".md"}
    suffix = Path(file.filename).suffix.lower()
    if suffix not in allowed:
        raise HTTPException(
            status_code=400,
            detail=f"File type {suffix} not allowed. Allowed: {', '.join(allowed)}",
        )

    dest = docs_dir / file.filename
    with open(dest, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    try:
        result = build_index(specific_files=[file.filename])
        return {
            "success": True,
            "message": f"Uploaded and indexed {file.filename}",
            "filename": file.filename,
            "size": dest.stat().st_size,
            "index_result": result,
        }
    except Exception as exc:
        logger.error("Indexing failed: %s", exc)
        return {
            "success": True,
            "message": f"Uploaded {file.filename} but indexing failed",
            "filename": file.filename,
            "processed": False,
            "error": str(exc),
        }


@app.delete("/api/files/{filename}")
async def delete_file(filename: str):
    file_path = docs_dir / filename
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="File not found")

    remove_document_from_index(filename)
    file_path.unlink()
    return {"success": True, "message": f"Deleted {filename}"}


@app.post("/api/rebuild")
async def rebuild_knowledge_base():
    try:
        result = rebuild_index()
        return {"success": True, "message": "Knowledge base rebuilt", "result": result}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


def _finalize_paper_result(
    result: dict,
    topic: str,
    generate_pdf: bool,
    generate_docx: bool = True,
    generate_latex: bool = True,
) -> dict:
    """Attach PDF/DOCX/LaTeX path and timestamp to pipeline result."""
    clean_paper = result.get("final_paper", "")
    if clean_paper:
        from app.paper.sanitizer import sanitize_paper
        clean_paper = sanitize_paper(clean_paper, topic)
        result["final_paper"] = clean_paper

    if generate_pdf and clean_paper:
        try:
            pdf_path = generate_paper_pdf(
                clean_paper,
                topic,
                field=result.get("field", "general"),
                sources=result.get("sources"),
            )
            from pypdf import PdfReader
            page_count = len(PdfReader(str(pdf_path)).pages)
            result["pdf_filename"] = pdf_path.name
            result["pdf_url"] = f"/output/{pdf_path.name}"
            result["pdf_pages"] = page_count
            result["figures_count"] = 10
        except Exception as exc:
            logger.error("PDF generation failed: %s", exc)
            result["pdf_error"] = str(exc)

    if generate_docx and clean_paper:
        try:
            docx_path = generate_paper_docx(
                clean_paper,
                topic,
                field=result.get("field", "general"),
                sources=result.get("sources"),
            )
            result["docx_filename"] = docx_path.name
            result["docx_url"] = f"/output/{docx_path.name}"
        except Exception as docx_exc:
            logger.error("DOCX generation failed: %s", docx_exc)
            result["docx_error"] = str(docx_exc)

    if generate_latex and clean_paper:
        try:
            from app.latex_generator import generate_paper_latex
            latex_path = generate_paper_latex(
                clean_paper,
                topic,
                field=result.get("field", "general"),
                sources=result.get("sources"),
            )
            result["latex_filename"] = latex_path.name
            result["latex_url"] = f"/output/{latex_path.name}"
        except Exception as latex_exc:
            logger.error("LaTeX generation failed: %s", latex_exc)
            result["latex_error"] = str(latex_exc)

    result["generated_at"] = datetime.now().isoformat()
    return result


@app.post("/api/paper/generate/start")
async def generate_paper_start(req: PaperRequest):
    """Start pipeline in background; poll /api/paper/job/{job_id} for progress."""
    stats = get_index_stats()
    if stats["chunk_count"] == 0:
        raise HTTPException(
            status_code=400,
            detail="No documents indexed. Upload PDF papers first.",
        )

    job_id = create_job()

    def on_progress(event: dict):
        record_progress(job_id, event)

    def run_pipeline():
        try:
            record_progress(
                job_id,
                {
                    "stage": "started",
                    "message": "Pipeline started",
                    "progress": 1,
                },
            )
            result = run_paper_pipeline(
                req.topic, req.model, field=req.field, on_progress=on_progress
            )
            result = _finalize_paper_result(
                result,
                req.topic,
                req.generate_pdf,
                req.generate_docx,
                req.generate_latex,
            )
            complete_job(job_id, result)
        except Exception as exc:
            logger.exception("Pipeline job %s failed", job_id)
            fail_job(job_id, str(exc))

    threading.Thread(target=run_pipeline, daemon=True).start()
    return {"success": True, "job_id": job_id}


@app.get("/api/paper/job/{job_id}")
async def get_paper_job(job_id: str):
    """Poll pipeline progress (updates every ~1s from the UI)."""
    job = get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@app.post("/api/paper/generate")
async def generate_paper(req: PaperRequest):
    """Run the 4-agent pipeline and optionally export PDF."""
    stats = get_index_stats()
    if stats["chunk_count"] == 0:
        raise HTTPException(
            status_code=400,
            detail="No documents indexed. Upload PDF papers first.",
        )

    try:
        result = run_paper_pipeline(req.topic, req.model, field=req.field)
    except Exception as exc:
        logger.exception("Paper pipeline failed")
        raise HTTPException(status_code=500, detail=f"Pipeline failed: {exc}")

    return _finalize_paper_result(
        result,
        req.topic,
        req.generate_pdf,
        req.generate_docx,
        req.generate_latex,
    )


@app.post("/api/paper/generate/stream")
async def generate_paper_stream(req: PaperRequest):
    """SSE stream of pipeline progress events, then final result."""
    stats = get_index_stats()
    if stats["chunk_count"] == 0:
        raise HTTPException(
            status_code=400,
            detail="No documents indexed. Upload PDF papers first.",
        )

    event_queue: Queue = Queue()
    last_progress: list[int] = [0]

    def on_progress(event: dict):
        if event.get("progress") is not None:
            last_progress[0] = int(event["progress"])
        event_queue.put({"type": "progress", **event})

    def run_pipeline():
        try:
            on_progress({
                "stage": "started",
                "message": "Pipeline thread started",
                "progress": 1,
            })
            result = run_paper_pipeline(
                req.topic, req.model, field=req.field, on_progress=on_progress
            )
            result = _finalize_paper_result(
                result,
                req.topic,
                req.generate_pdf,
                req.generate_docx,
                req.generate_latex,
            )
            event_queue.put({"type": "result", "data": result})
        except Exception as exc:
            logger.exception("Streaming pipeline failed")
            event_queue.put({"type": "error", "message": str(exc)})

    thread = threading.Thread(target=run_pipeline, daemon=True)
    thread.start()

    async def event_generator():
        loop = asyncio.get_event_loop()

        def _queue_get():
            return event_queue.get(timeout=2.0)

        # Immediate flush so browser updates before heavy work
        connected = {
            "type": "progress",
            "stage": "connected",
            "message": "Connected — starting pipeline…",
            "progress": 0,
        }
        yield f": {' ' * 2048}\n\n"
        yield f"data: {json.dumps(connected)}\n\n"

        while thread.is_alive() or not event_queue.empty():
            try:
                event = await loop.run_in_executor(None, _queue_get)
            except Empty:
                heartbeat = {
                    "type": "heartbeat",
                    "stage": "working",
                    "message": (
                        "Still working… (loading models or waiting for Ollama — "
                        "first step can take 5–15 min)"
                    ),
                    "progress": last_progress[0],
                }
                yield f": {' ' * 512}\n\n"
                yield f"data: {json.dumps(heartbeat)}\n\n"
                continue

            yield f": {' ' * 512}\n\n"
            yield f"data: {json.dumps(event)}\n\n"
            if event.get("type") in ("result", "error"):
                return

        if not event_queue.empty():
            try:
                while True:
                    event = event_queue.get_nowait()
                    yield f"data: {json.dumps(event)}\n\n"
                    if event.get("type") in ("result", "error"):
                        return
            except Empty:
                pass

        yield f"data: {json.dumps({'type': 'error', 'message': 'Pipeline stopped unexpectedly'})}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
            "Content-Type": "text/event-stream; charset=utf-8",
        },
    )


@app.get("/api/paper/download/{filename}")
async def download_paper(filename: str):
    path = OUTPUT_DIR / filename
    if not path.exists():
        raise HTTPException(status_code=404, detail="Paper not found")
    suffix = path.suffix.lower()
    media_map = {
        ".pdf": "application/pdf",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".md": "text/markdown",
        ".tex": "application/x-latex",
    }
    media_type = media_map.get(suffix, "application/octet-stream")
    return FileResponse(path, media_type=media_type, filename=filename)


@app.get("/api/ollama/models")
async def list_ollama_models():
    try:
        resp = requests.get(f"{OLLAMA_URL}/api/tags", timeout=10)
        resp.raise_for_status()
        models = [m["name"] for m in resp.json().get("models", [])]
        return {"success": True, "models": models}
    except Exception as exc:
        return {"success": False, "models": [], "error": str(exc)}


class RagQueryRequest(BaseModel):
    query: str
    model: str = DEFAULT_LLM_MODEL
    top_k: int = 5


@app.post("/api/rag/query")
async def rag_query(req: RagQueryRequest):
    """Quick RAG chat — retrieve context then answer with Ollama."""
    from app.rag.indexer import retrieve
    from app.ollama_client import generate

    try:
        passages = retrieve(req.query, k=req.top_k)
        if not passages:
            context = "No relevant documents found in the knowledge base."
            sources: list[str] = []
        else:
            context = "\n\n".join(
                f"[Source: {p.get('metadata', {}).get('source', 'unknown')}]\n{p.get('text', '')}"
                for p in passages
            )
            sources = list({p.get('metadata', {}).get("source", "unknown") for p in passages})

        system = (
            "You are a helpful offline research assistant. "
            "Answer the user's question using ONLY the provided context. "
            "If the context does not contain enough information, say so clearly. "
            "Be concise and accurate."
        )
        prompt = f"Context:\n{context}\n\nQuestion: {req.query}\n\nAnswer:"

        answer = generate(prompt, system, model=req.model, num_predict=800, timeout=120)
        return {"success": True, "answer": answer, "sources": sources}

    except Exception as exc:
        logger.exception("RAG query failed")
        return {"success": False, "answer": f"Error: {exc}", "sources": []}

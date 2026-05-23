"""Application paths and settings for the offline paper writer."""

import os
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent

DOCS_DIR = Path(os.getenv("DOCS_DIR", ROOT_DIR / "data" / "docs"))
CHROMA_DIR = Path(os.getenv("CHROMA_DIR", ROOT_DIR / "data" / "chroma"))
OUTPUT_DIR = Path(os.getenv("OUTPUT_DIR", ROOT_DIR / "data" / "output"))

EMBEDDING_MODEL = os.getenv(
    "EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2"
)
CHROMA_COLLECTION = os.getenv("CHROMA_COLLECTION", "research_papers")

DEFAULT_LLM_MODEL = os.getenv("DEFAULT_LLM_MODEL", "qwen3:14b")
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")

CHUNK_SIZE = int(os.getenv("CHUNK_SIZE", "800"))
CHUNK_OVERLAP = int(os.getenv("CHUNK_OVERLAP", "150"))
RETRIEVAL_TOP_K = int(os.getenv("RETRIEVAL_TOP_K", "6"))
LITERATURE_RETRIEVE_K = int(os.getenv("LITERATURE_RETRIEVE_K", "20"))
LITERATURE_RERANK_K = int(os.getenv("LITERATURE_RERANK_K", "10"))

ALLOWED_EXTENSIONS = {".pdf", ".txt", ".md"}


def ensure_dirs() -> None:
    for path in (DOCS_DIR, CHROMA_DIR, OUTPUT_DIR):
        path.mkdir(parents=True, exist_ok=True)

# PaperForge — Offline Research Paper Writer

Automated AI research paper writing system that runs **100% offline** on localhost — powered by local LLMs via Ollama, local vector indexing via ChromaDB, and a multi-agent sequential pipeline. No cloud APIs, no API keys, and no internet required after setup.

---

## System Architecture

```
PDF/TXT/MD Papers (data/docs/)
        │
        ▼
┌─────────────────────────────────────┐
│  RAG Indexer (ChromaDB + ST)        │
│  • PDF/text extraction & cleaning   │
│  • sentence-transformers embeddings │
│  • Local ChromaDB vector database   │
└─────────────────────────────────────┘
        │
        ▼
┌─────────────────────────────────────┐
│  4-Agent Sequential Pipeline        │
│  1. Outline Agent                   │
│  2. Literature Review Agent (RAG)   │
│  3. Section Writer Agent            │
│  4. Content Refiner Agent           │
└─────────────────────────────────────┘
        │
        ▼
┌─────────────────────────────────────┐
│  Multi-Format Document Exporter     │
│  • ReportLab PDF with diagrams      │
│  • python-docx Microsoft Word (.docx)│
│  • IEEE-styled raw LaTeX (.tex)     │
└─────────────────────────────────────┘
        │
        ▼
   FastAPI @ localhost:8000
```

---

## Project Structure

```
Local-RAG-LLM-main/
├── app/
│   ├── main.py              # FastAPI server (served at localhost:8000)
│   ├── config.py            # Path settings & default configurations
│   ├── ollama_client.py     # Local Ollama LLM client
│   ├── config_loader.py     # YAML agent config loader
│   ├── field_config.py      # Field-specific prompts mapping
│   ├── progress_jobs.py     # Background job tracking
│   ├── docx_generator.py    # Word document (.docx) generator
│   ├── latex_generator.py   # LaTeX document (.tex) generator
│   ├── rag/
│   │   ├── indexer.py       # ChromaDB + Sentence Transformers RAG indexer
│   │   ├── text_cleanup.py  # Text cleanup & deduplication
│   │   └── text_splitter.py # Recursive character-based text splitter
│   ├── agents/
│   │   ├── base.py          # Base LLM agent
│   │   ├── outline.py       # Title & layout generation
│   │   ├── literature_review.py # Citations & state of the art
│   │   ├── section_writer.py    # Detailed section drafting
│   │   └── content_refiner.py   # Academic polishing & metric validation
│   ├── pipeline/
│   │   └── paper_pipeline.py # 4-stage paper writer runner
│   └── pdf/
│       └── generator.py     # ReportLab PDF export
├── config/
│   ├── agents.yaml          # Agent parameters & prompts
│   └── fields.yaml          # Domain-specific outline guidelines
├── frontend/
│   ├── index.html           # PaperForge Dashboard UI
│   ├── app.js               # Frontend business logic & event handling
│   └── style.css            # Custom interface styling & animations
├── data/
│   ├── docs/                # Uploaded research papers (PDF, TXT, MD)
│   ├── chroma/              # Persistent ChromaDB collections
│   └── output/              # Output files (.pdf, .docx, .tex, .md)
└── requirements.txt         # Working python dependencies
```

---

## Working Dependencies

All required Python libraries are defined in [requirements.txt](file:///c:/Users/athar/OneDrive/Desktop/Local-RAG-LLM-main/requirements.txt):
* **Web Server:** `fastapi`, `uvicorn[standard]`, `python-multipart`
* **Vector DB & RAG:** `chromadb`, `sentence-transformers`, `torch`, `pypdf`
* **Document Export:** `reportlab`, `matplotlib`, `python-docx`

---

## Prerequisites (One-time Setup)

1. **Python 3.10+** (Windows, macOS, or Linux)
2. **Ollama** — Download and install from [ollama.com](https://ollama.com)
3. **Pull models** (e.g. `llama3:8b` or `deepseek-r1:14b`):
   ```bash
   ollama pull llama3:8b
   ollama pull deepseek-r1:14b
   ```

---

## Installation & Setup

```bash
cd Local-RAG-LLM-main
python -m venv .venv

# Activate Virtual Environment:
# Windows (PowerShell)
.venv\Scripts\Activate.ps1
# Windows (CMD)
.venv\Scripts\activate.bat
# macOS/Linux
source .venv/bin/activate

# Install all working dependencies
pip install -r requirements.txt
```

---

## Running the Application

1. **Start Ollama Serve:**
   ```bash
   ollama serve
   ```

2. **Start the FastAPI Backend:**
   ```bash
   python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
   ```

3. **Open the Web UI:**
   Navigate to **[http://localhost:8000](http://localhost:8000)** in your browser.

---

## Usage Guide

1. **Upload PDFs:** Drop or select research papers in the sidebar to populate the RAG database.
2. **Rebuild Index:** Ensure the knowledge base is compiled after uploading new documents.
3. **Select Model:** Choose an installed model from the dropdown (e.g. `llama3:8b` or `deepseek-r1:14b`).
4. **Enter Research Topic:** Specify your paper topic.
5. **Generate Paper:** Click **Generate Research Paper**. The 4-agent sequential workflow runs offline in the background.
6. **Download Outputs:** Once complete, download the generated paper as **PDF**, Microsoft Word **DOCX**, or raw **LaTeX**.

---

## Headless CLI Usage

You can also run the generation pipeline directly from the command line:

```bash
# List available research domains
python -m app.pipeline.paper_pipeline --list-fields

# Generate paper using a specific model and topic
python -m app.pipeline.paper_pipeline --topic "Federated learning on medical imaging" --field cs --model llama3:8b
```

---

## API Documentation

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/` | Serves the web-based PaperForge dashboard |
| GET | `/api/health` | System health check (Ollama reachable + collection stats) |
| GET | `/api/fields` | Retrieves list of prompt-tuned research fields |
| GET | `/api/files` | Lists all documents indexed in the library |
| POST | `/api/upload` | Uploads and indexes a new document |
| DELETE | `/api/files/{name}` | Deletes a document from the index and disk |
| POST | `/api/rebuild` | Triggers a rebuild of the ChromaDB index |
| POST | `/api/rag/query` | Quick Search chat (answers questions based on context) |
| POST | `/api/paper/generate` | Generates a research paper asynchronously |
| POST | `/api/paper/generate/stream` | Stream generation progress events in real-time |
| GET | `/api/paper/download/{file}` | Downloads generated PDF, DOCX, or LaTeX files |
| GET | `/api/ollama/models` | Queries local Ollama installation for pulled models |

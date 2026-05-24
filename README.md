# PaperForge — Offline Research Paper Writer

**PaperForge** is a local, privacy-first research paper generator. It runs entirely on your machine using **Ollama** (LLMs), **ChromaDB** (vector search), and a **4-agent writing pipeline**. No cloud APIs, API keys, or internet are required after setup.

Repository: [https://github.com/atharv3046/Offline-Research-Paper-Gen](https://github.com/atharv3046/Offline-Research-Paper-Gen)

---

## Tech stack

| Layer | Technology | Purpose |
|--------|------------|---------|
| **Backend** | [FastAPI](https://fastapi.tiangolo.com/) + [Uvicorn](https://www.uvicorn.org/) | REST API and web server |
| **LLM** | [Ollama](https://ollama.com/) | Local model inference (`llama3:8b`, `deepseek-r1:14b`, etc.) |
| **RAG** | [ChromaDB](https://www.trychroma.com/) + [sentence-transformers](https://www.sbert.net/) | Embed and retrieve uploaded papers |
| **PDF parsing** | [pypdf](https://pypi.org/project/pypdf/) | Extract text from uploaded PDFs |
| **Agents** | Custom 4-agent pipeline | Outline → Literature → Sections → Refine |
| **PDF export** | [ReportLab](https://www.reportlab.com/) + [matplotlib](https://matplotlib.org/) | Academic PDF with diagrams |
| **Word export** | [python-docx](https://python-docx.readthedocs.io/) | `.docx` download |
| **LaTeX export** | Custom `IEEEtran` generator | Conference-style `.tex` |
| **Frontend** | HTML / CSS / JavaScript | Dashboard at `http://localhost:8000` |
| **Config** | YAML (`config/agents.yaml`, `config/fields.yaml`) | Agent prompts and field tuning |

---

## Features

- Upload PDFs / TXT / MD into a local knowledge base
- RAG-grounded writing (citations from your corpus only)
- Multi-agent pipeline with live progress and cancel support
- Outputs: **PDF**, **DOCX**, **LaTeX**, raw markdown
- Research fields: CS, Biology, IT, General (tuned prompts)
- Optional **format template** (arXiv ID) — mirror structure of an uploaded reference paper without copying its text
- Anti-hallucination rules: no invented metrics; qualitative synthesis when benchmarks are missing
- Target length: **15–20 pages** (~5,500–6,200 words)

---

## System requirements

| Requirement | Minimum | Recommended |
|-------------|---------|-------------|
| **OS** | Windows 10+, macOS 12+, Ubuntu 22.04+ | Same |
| **Python** | 3.10+ | 3.11 or 3.12 |
| **RAM** | 16 GB | 32 GB (for 14B models) |
| **Disk** | 10 GB free | 20 GB+ (models + embeddings) |
| **GPU** | Optional | NVIDIA GPU helps Ollama speed |

---

## Prerequisites (install once per machine)

### 1. Python 3.10+

- **Windows:** [python.org/downloads](https://www.python.org/downloads/) — check “Add Python to PATH”
- **macOS:** `brew install python@3.12`
- **Linux:** `sudo apt install python3 python3-venv python3-pip`

### 2. Ollama

1. Install from [https://ollama.com](https://ollama.com)
2. Pull at least one model:

```bash
ollama pull llama3:8b
# optional, larger / slower:
ollama pull deepseek-r1:14b
```

3. Verify:

```bash
ollama list
curl http://localhost:11434/api/tags
```

### 3. Git (to clone this repo)

- **Windows:** [git-scm.com](https://git-scm.com/)
- **macOS:** `xcode-select --install` or `brew install git`
- **Linux:** `sudo apt install git`

---

## Clone and install

```bash
git clone https://github.com/atharv3046/Offline-Research-Paper-Gen.git
cd Offline-Research-Paper-Gen

python -m venv .venv
```

**Activate the virtual environment:**

```powershell
# Windows PowerShell
.venv\Scripts\Activate.ps1
```

```cmd
# Windows CMD
.venv\Scripts\activate.bat
```

```bash
# macOS / Linux
source .venv/bin/activate
```

**Install Python dependencies:**

```bash
pip install --upgrade pip
pip install -r requirements.txt
```

First run downloads the embedding model (`all-MiniLM-L6-v2`, ~90 MB) automatically.

---

## Run the application

**Terminal 1 — Ollama** (if not already running as a service):

```bash
ollama serve
```

**Terminal 2 — PaperForge API + UI:**

```bash
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Open **[http://localhost:8000](http://localhost:8000)** in your browser.

---

## Usage workflow

1. **Upload papers** — Sidebar → upload 3–5+ PDFs related to your topic.
2. **Rebuild index** — After new uploads, click rebuild so ChromaDB is up to date.
3. **Select model** — Dropdown lists models from your local Ollama install.
4. **Research topic** — Enter a **short paper title only** (not a long prompt).  
   Example: `Transformer-based privacy-preserving healthcare prediction using federated learning`
5. **Format template (optional)** — Enter an arXiv ID (e.g. `2604.05018`) and **upload that PDF** to the knowledge base. PaperForge copies **structure only** (sections, headings), not content.
6. **Output formats** — Enable PDF / DOCX / LaTeX as needed.
7. **Generate** — Wait for the pipeline (~20–35 min depending on model and hardware).
8. **Download** — Use PDF / DOCX / LaTeX buttons. If export failed, click **Build downloads** to retry without regenerating text.

### LaTeX (IEEE-style layout)

For layout closest to a conference paper:

1. Enable **LaTeX** in the UI.
2. Download the `.tex` file from `data/output/` or the download button.
3. Compile locally:

```bash
pdflatex paper_your_topic_YYYYMMDD_HHMMSS.tex
```

---

## Environment variables (optional)

Create a `.env` file in the project root (not committed to git):

```env
OLLAMA_URL=http://localhost:11434
DEFAULT_LLM_MODEL=llama3:8b
EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2
TARGET_PAPER_WORDS=5800
MAX_PAPER_WORDS=6200
MIN_TOPIC_LENGTH=25
MAX_TOPIC_LENGTH=1500
```

| Variable | Default | Description |
|----------|---------|-------------|
| `OLLAMA_URL` | `http://localhost:11434` | Ollama API base URL |
| `DEFAULT_LLM_MODEL` | `llama3:8b` | Fallback model if UI choice missing |
| `DOCS_DIR` | `data/docs` | Uploaded source papers |
| `CHROMA_DIR` | `data/chroma` | Vector database files |
| `OUTPUT_DIR` | `data/output` | Generated PDF/DOCX/LaTeX |
| `TARGET_PAPER_WORDS` | `5800` | Pipeline word target |
| `MAX_TOPIC_LENGTH` | `1500` | Max characters in topic field |

---

## Project structure

```
Offline-Research-Paper-Gen/
├── app/
│   ├── main.py                 # FastAPI entry point
│   ├── config.py               # Paths and limits
│   ├── ollama_utils.py         # Model discovery / fallback
│   ├── progress_jobs.py        # Background jobs + polling
│   ├── docx_generator.py       # Word export
│   ├── latex_generator.py      # IEEEtran LaTeX export
│   ├── agents/                 # Outline, literature, writer, refiner
│   ├── pipeline/paper_pipeline.py
│   ├── paper/                  # Sanitizer, citations, topic parser, filenames
│   ├── rag/                    # ChromaDB indexer + retrieval
│   └── pdf/                    # ReportLab PDF + figures
├── config/
│   ├── agents.yaml             # Agent system prompts
│   └── fields.yaml             # Domain-specific hints
├── frontend/
│   ├── index.html
│   ├── app.js
│   ├── style.css
│   └── premium-ui.css
├── data/
│   ├── docs/                   # Your uploaded PDFs (gitignored)
│   ├── chroma/                 # Vector DB (gitignored)
│   └── output/                 # Generated files (gitignored)
├── scripts/                    # CLI / E2E helpers
└── requirements.txt
```

---

## API reference

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/` | Web dashboard |
| GET | `/api/health` | Ollama + index health |
| GET | `/api/ollama/models` | List local Ollama models |
| GET | `/api/fields` | Research field list |
| GET | `/api/files` | Indexed documents |
| POST | `/api/upload` | Upload and index a file |
| POST | `/api/rebuild` | Rebuild ChromaDB index |
| POST | `/api/rag/query` | RAG chat over corpus |
| POST | `/api/paper/generate/start` | Start async paper job |
| GET | `/api/paper/job/{id}` | Poll job progress / result |
| POST | `/api/paper/job/{id}/cancel` | Cancel running job |
| POST | `/api/paper/export` | Build PDF/DOCX/LaTeX from existing markdown |
| GET | `/output/{filename}` | Download generated file |

---

## CLI (headless)

```bash
python -m app.pipeline.paper_pipeline --list-fields

python -m app.pipeline.paper_pipeline \
  --topic "Federated learning for medical imaging" \
  --field cs \
  --model llama3:8b
```

---

## Troubleshooting

| Problem | Fix |
|---------|-----|
| `404` on model name | Run `ollama pull llama3:8b` or pick a model shown in `ollama list` |
| Progress stuck at 0% | Hard-refresh browser (`Ctrl+F5`); ensure `/api/paper/job/{id}` polling works |
| No PDF/DOCX/LaTeX buttons | Click **Build downloads**; check `data/output/` for files |
| `[Errno 22] Invalid argument` on Windows | Update to latest code (filename sanitizer); avoid newlines in topic — use title only |
| PDF shows your prompt, not sections | Put **title only** in Research Topic; use format template field for arXiv ID |
| Format template not applied | Upload the arXiv PDF to the knowledge base and rebuild index |
| Out of memory | Use `llama3:8b` instead of 14B+ models; close other GPU apps |
| Slow first run | Embedding model + ChromaDB build on first index; normal |

---

## Development

```bash
# Run with auto-reload
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload

# Frontend is served from /frontend via /static
# Bump ?v= in index.html after app.js changes to bust cache
```

---

## License

See repository license file. Use generated papers responsibly; verify citations and claims against your source PDFs.

---

## Contributing

1. Fork the repo  
2. Create a feature branch  
3. Commit changes  
4. Open a pull request on GitHub  

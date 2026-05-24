const API = "";
const HISTORY_KEY = "paperforge_history";
const USER_PROFILE_KEY = "paperforge_author";
const MAX_HISTORY = 8;
const MIN_TOPIC_CHARS = 25;
const MAX_TOPIC_CHARS = 1500;

let activeJobId = null;
let pollTimer = null;

const AGENT_STEPS = [
  { key: "outline", label: "Outline Agent", desc: "Creates paper structure & headings", icon: "1" },
  { key: "literature_review", label: "Literature Review", desc: "RAG retrieval + citations", icon: "2" },
  { key: "section_writer", label: "Section Writer", desc: "Intro → Architecture → Results → Future Work", icon: "3" },
  { key: "content_refiner", label: "Content Refiner", desc: "Dedup, reorder, citations, metric guard", icon: "4" },
];

let fieldsData = [];
let elapsedInterval = null;
let lastPaperData = null;

/* ── Toasts ── */
function showToast(message, type = "info") {
  const container = document.getElementById("toast-container");
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = message;
  container.appendChild(el);
  setTimeout(() => {
    el.classList.add("leaving");
    setTimeout(() => el.remove(), 300);
  }, 4000);
}

/* ── API ── */
async function fetchHealth() {
  const res = await fetch(`${API}/api/health`);
  return res.json();
}

async function fetchFiles() {
  const res = await fetch(`${API}/api/files`);
  return res.json();
}

async function loadFields() {
  try {
    const res = await fetch(`${API}/api/fields`);
    const data = await res.json();
    const select = document.getElementById("field-select");
    if (data.success && data.fields?.length) {
      fieldsData = data.fields;
      select.innerHTML = "";
      data.fields.forEach((f) => {
        const opt = document.createElement("option");
        opt.value = f.id;
        opt.textContent = f.name;
        select.appendChild(opt);
      });
      updateFieldHint();
    }
  } catch {
    /* defaults in HTML */
  }
}

function updateFieldHint() {
  const id = document.getElementById("field-select").value;
  const field = fieldsData.find((f) => f.id === id);
  const hint = document.getElementById("field-hint");
  hint.textContent = field?.description || "Select a field to tune agent prompts.";
}

async function loadOllamaModels() {
  const select = document.getElementById("model-select");
  const status = document.getElementById("ollama-status");
  const pill = document.getElementById("pill-ollama");
  try {
    const res = await fetch(`${API}/api/ollama/models`);
    const data = await res.json();
    if (data.success && data.models.length) {
      const preferred =
        localStorage.getItem("paperforge_model") || data.default_model || data.models[0];
      select.innerHTML = "";
      data.models.forEach((m) => {
        const opt = document.createElement("option");
        opt.value = m;
        opt.textContent = m;
        select.appendChild(opt);
      });
      const match = [...select.options].find(
        (o) => o.value === preferred || o.value.startsWith(String(preferred).split(":")[0] + ":")
      );
      if (match) {
        select.value = match.value;
      } else {
        select.value = data.default_model || data.models[0];
      }
      localStorage.setItem("paperforge_model", select.value);
      status.textContent = `Connected — ${data.models.length} model(s) ready`;
      status.className = "gen-note ok";
      pill.className = "spill ok";
    } else {
      status.textContent = "No models — run: ollama pull llama3:8b";
      status.className = "gen-note err";
      pill.className = "spill err";
    }
  } catch {
    status.textContent = "Offline — start: ollama serve";
    status.className = "gen-note err";
    pill.className = "spill err";
  }
}

function bumpStat(id) {
  const el = document.getElementById(id);
  el.classList.remove("bump");
  void el.offsetWidth;
  el.classList.add("bump");
}

async function refreshUI() {
  const [health, files] = await Promise.all([fetchHealth(), fetchFiles()]);
  const fileCount = files.total_count || 0;
  const chunkCount = health.index?.chunk_count ?? 0;

  document.getElementById("file-count").textContent = fileCount;
  bumpStat("file-count");
  // chunk-count displayed as KB size below

  const pillIndex = document.getElementById("pill-index");
  pillIndex.className = chunkCount > 0 ? "spill ok" : "spill warn";

  // Update KB size display
  const totalSizeMB = (files.files || []).reduce((a, f) => a + (f.size || 0), 0) / (1024 * 1024);
  const sizeEl = document.getElementById("kb-size");
  if (sizeEl) sizeEl.textContent = totalSizeMB.toFixed(1) + " MB";

  updateTopicValidation(chunkCount);
  updateWmHints(chunkCount);

  const list = document.getElementById("file-list");
  list.innerHTML = "";
  if (!(files.files || []).length) {
    list.innerHTML = '<li class="history-empty">No files yet — upload PDFs above.</li>';
    return;
  }
  (files.files || []).forEach((f, i) => {
    const li = document.createElement("li");
    li.style.animationDelay = `${i * 0.05}s`;
    li.innerHTML = `<span class="file-name" title="${f.name}">${f.name}</span><button type="button" aria-label="Delete">×</button>`;
    li.querySelector("button").onclick = () => deleteFile(f.name);
    list.appendChild(li);
  });
}

async function uploadFile(file) {
  const form = new FormData();
  form.append("file", file);
  const res = await fetch(`${API}/api/upload`, { method: "POST", body: form });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "Upload failed");
  showToast(`Indexed: ${file.name}`, "success");
  await refreshUI();
  return data;
}

async function deleteFile(name) {
  if (!confirm(`Delete ${name} from knowledge base?`)) return;
  await fetch(`${API}/api/files/${encodeURIComponent(name)}`, { method: "DELETE" });
  showToast(`Removed ${name}`, "info");
  await refreshUI();
}

async function rebuildIndex() {
  const btn = document.getElementById("rebuild-btn");
  const spinner = document.getElementById("rebuild-spinner");
  btn.disabled = true;
  spinner.classList.remove("hidden");
  try {
    await fetch(`${API}/api/rebuild`, { method: "POST" });
    showToast("Knowledge base rebuilt", "success");
    await refreshUI();
  } catch (e) {
    showToast(e.message, "error");
  } finally {
    btn.disabled = false;
    spinner.classList.add("hidden");
  }
}

/* ── Drag & drop ── */
function setupDropZone() {
  const overlay = document.getElementById("drop-overlay");
  const input = document.getElementById("file-input");

  // Show overlay on body drag
  document.body.addEventListener("dragover", (e) => {
    e.preventDefault();
    overlay.classList.remove("hidden");
  });
  document.body.addEventListener("dragleave", (e) => {
    if (!e.relatedTarget || e.relatedTarget === document.documentElement) {
      overlay.classList.add("hidden");
    }
  });
  overlay.addEventListener("drop", async (e) => {
    e.preventDefault();
    overlay.classList.add("hidden");
    const files = [...e.dataTransfer.files].filter((f) =>
      /\.(pdf|txt|md)$/i.test(f.name)
    );
    for (const f of files) {
      try {
        await uploadFile(f);
      } catch (err) {
        showToast(err.message, "error");
      }
    }
  });
  overlay.addEventListener("dragover", (e) => e.preventDefault());

  input.addEventListener("change", async (e) => {
    for (const f of e.target.files) {
      try {
        await uploadFile(f);
      } catch (err) {
        showToast(err.message, "error");
      }
    }
    e.target.value = "";
  });
}

/* ── Guide toggle ── */
function setupGuide() {
  const section = document.getElementById("guide-steps");
  const btn = document.getElementById("toggle-guide");
  const stored = localStorage.getItem("paperforge_guide") !== "hidden";
  if (!stored) section.classList.add("hidden");
  btn.textContent = section.classList.contains("hidden") ? "Show steps" : "Hide steps";
  btn.addEventListener("click", () => {
    section.classList.toggle("hidden");
    const isHidden = section.classList.contains("hidden");
    localStorage.setItem("paperforge_guide", isHidden ? "hidden" : "visible");
    btn.textContent = isHidden ? "Show steps" : "Hide steps";
  });
}

function getAuthorProfile() {
  const nameEl = document.getElementById("user-name-input");
  const roleEl = document.getElementById("user-role-input");
  return {
    author_name: (nameEl?.value || "Research User").trim() || "Research User",
    author_affiliation: (roleEl?.value || "Ph.D. Student").trim() || "Ph.D. Student",
  };
}

function saveAuthorProfile() {
  localStorage.setItem(USER_PROFILE_KEY, JSON.stringify(getAuthorProfile()));
}

function loadAuthorProfile() {
  try {
    const raw = localStorage.getItem(USER_PROFILE_KEY);
    if (!raw) return;
    const data = JSON.parse(raw);
    const nameEl = document.getElementById("user-name-input");
    const roleEl = document.getElementById("user-role-input");
    if (nameEl && data.author_name) nameEl.value = data.author_name;
    if (roleEl && data.author_affiliation) roleEl.value = data.author_affiliation;
  } catch {
    /* ignore */
  }
}

function setupAuthorProfile() {
  loadAuthorProfile();
  const nameEl = document.getElementById("user-name-input");
  const roleEl = document.getElementById("user-role-input");
  const persist = () => saveAuthorProfile();
  nameEl?.addEventListener("change", persist);
  roleEl?.addEventListener("change", persist);
  nameEl?.addEventListener("blur", persist);
  roleEl?.addEventListener("blur", persist);
}

function updateTopicValidation(chunkCount) {
  const input = document.getElementById("topic-input");
  const topic = (input?.value || "").trim();
  const counter = document.getElementById("topic-count");
  const hint = document.getElementById("generate-hint");
  const btn = document.getElementById("generate-btn");

  if (counter) {
    counter.textContent = `${topic.length} / ${MAX_TOPIC_CHARS}`;
    counter.classList.toggle("topic-short", topic.length > 0 && topic.length < MIN_TOPIC_CHARS);
    counter.classList.toggle("topic-ok", topic.length >= MIN_TOPIC_CHARS);
  }

  if (!hint || !btn || chunkCount === undefined) return;

  if (chunkCount <= 0) {
    hint.textContent = "Upload PDFs and rebuild index to enable generation.";
    hint.classList.remove("ready");
    btn.disabled = true;
  } else if (topic.length < MIN_TOPIC_CHARS) {
    hint.textContent = `Enter a detailed topic (at least ${MIN_TOPIC_CHARS} characters).`;
    hint.classList.remove("ready");
    btn.disabled = true;
  } else {
    hint.textContent =
      "Ready — outputs 15–20 page PDF (~5 figures, ~20–30 min generation).";
    hint.classList.add("ready");
    btn.disabled = false;
  }
}

function updateWmHints(chunkCount) {
  document.querySelectorAll(".wm-hint").forEach((el) => {
    const disabled = chunkCount <= 0;
    el.classList.toggle("disabled", disabled);
    if (disabled) {
      el.setAttribute("aria-disabled", "true");
      el.title = "Upload PDFs and rebuild the index first";
    } else {
      el.removeAttribute("aria-disabled");
      el.title = "";
    }
  });
}

/* ── Topic input ── */
function setupTopicInput() {
  const input = document.getElementById("topic-input");
  const counter = document.getElementById("topic-count");
  input.addEventListener("input", () => {
    fetchHealth().then((h) => updateTopicValidation(h.index?.chunk_count ?? 0));
  });

  document.querySelectorAll(".chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      input.value = chip.dataset.topic;
      input.dispatchEvent(new Event("input"));
      input.focus();
      showToast("Example topic applied", "info");
    });
  });
}

/* ── Agent pipeline preview highlight ── */
function resetPipelineLiveLabels() {
  const w = document.getElementById("writer-live-label");
  const r = document.getElementById("refiner-live-label");
  const o = document.querySelector('[data-agent="outline"] small');
  const l = document.querySelector('[data-agent="literature_review"] small');
  if (w) w.textContent = "8 sections";
  if (r) r.textContent = "Polish";
  if (o) o.textContent = "Structure";
  if (l) l.textContent = "RAG + cites";
}

function updatePipelineLiveStatus(event) {
  if (!event) return;
  const writerSmall = document.getElementById("writer-live-label");
  const refinerSmall = document.getElementById("refiner-live-label");
  const outlineSmall = document.querySelector('[data-agent="outline"] small');
  const litSmall = document.querySelector('[data-agent="literature_review"] small');
  const planPreview = document.getElementById("outline-plan-preview");

  if (event.milestone === "outline_plan" && event.message) {
    const text = event.message.replace(/^Planned:\s*/i, "");
    if (outlineSmall) outlineSmall.textContent = text;
    if (planPreview) {
      planPreview.textContent = `📋 ${event.message}`;
      planPreview.classList.remove("hidden");
    }
  }
  if (event.milestone === "literature_citations" && event.message && litSmall) {
    litSmall.textContent = event.message;
  }
  if (event.stage === "section_writer") {
    if (writerSmall) {
      writerSmall.textContent = event.section
        ? `Writing: ${event.section}…`
        : "Writing sections…";
    }
  }
  if (event.stage === "content_refiner") {
    if (refinerSmall) {
      refinerSmall.textContent = event.section
        ? `Refining: ${event.section}…`
        : "Refining…";
    }
  }
}

function highlightPipelineAgent(stage) {
  const map = {
    started: "outline",
    outline: "outline",
    literature_review: "literature_review",
    section_writer: "section_writer",
    content_refiner: "content_refiner",
    complete: "content_refiner",
    cancelled: "content_refiner",
  };
  const active = map[stage];
  document.querySelectorAll(".pipeline-row .pipe-agent").forEach((card) => {
    const a = card.dataset.agent;
    card.classList.remove("active", "done");
    const order = ["outline", "literature_review", "section_writer", "content_refiner"];
    const ai = order.indexOf(a);
    const acti = order.indexOf(active);
    if (ai < acti) card.classList.add("done");
    else if (a === active) card.classList.add("active");
  });
}

/* ── Progress UI ── */
function initProgress() {
  const section = document.getElementById("pipeline-progress");
  const container = document.getElementById("agent-steps");
  const bar = document.getElementById("progress-bar");
  const pct = document.getElementById("progress-pct");

  section.classList.remove("hidden");
  section.classList.add("progress-reveal");
  bar.style.width = "0%";
  bar.classList.add("running");
  pct.textContent = "0%";
  document.getElementById("progress-message").innerHTML =
    '<span class="pulse-dot"></span> Starting pipeline…';

  container.innerHTML = "";
  AGENT_STEPS.forEach((step, i) => {
    const div = document.createElement("div");
    div.className = `agent-step-item${i === 0 ? " active" : ""}`;
    div.id = `step-${step.key}`;
    div.style.animationDelay = `${i * 0.1}s`;
    div.innerHTML = `
      <span class="agent-step-icon">${step.icon}</span>
      <div>
        <strong>${step.label}</strong>
        <small style="display:block;color:var(--muted);font-size:0.75rem">${step.desc}</small>
      </div>`;
    container.appendChild(div);
  });

  startElapsedTimer();
  highlightPipelineAgent("started");
  showCancelButtons(true);
}

function showCancelButtons(show) {
  ["cancel-generate-btn", "cancel-generate-btn-progress"].forEach((id) => {
    const el = document.getElementById(id);
    if (!el) return;
    el.classList.toggle("hidden", !show);
    if (show) {
      el.disabled = false;
      el.textContent = id.includes("progress") ? "Stop" : "Stop generation";
    }
  });
}

function startElapsedTimer() {
  const el = document.getElementById("elapsed-timer");
  const start = Date.now();
  clearInterval(elapsedInterval);
  elapsedInterval = setInterval(() => {
    const s = Math.floor((Date.now() - start) / 1000);
    const m = Math.floor(s / 60);
    el.textContent = `${m}:${String(s % 60).padStart(2, "0")}`;
  }, 1000);
}

function stopElapsedTimer() {
  clearInterval(elapsedInterval);
}

function updateProgressBar(pct, message) {
  const bar = document.getElementById("progress-bar");
  const pctEl = document.getElementById("progress-pct");
  const msg = document.getElementById("progress-message");
  if (pct != null) {
    const v = Math.min(100, Math.round(pct));
    bar.style.width = `${v}%`;
    pctEl.textContent = `${v}%`;
  }
  if (message) {
    msg.innerHTML = `<span class="pulse-dot"></span> ${message}`;
  }
}

function setActiveStep(stage) {
  const stageToStep = {
    started: "outline",
    outline: "outline",
    literature_review: "literature_review",
    section_writer: "section_writer",
    content_refiner: "content_refiner",
    complete: "content_refiner",
  };
  const activeKey = stageToStep[stage];
  if (!activeKey) return;

  highlightPipelineAgent(stage);

  AGENT_STEPS.forEach((s) => {
    const el = document.getElementById(`step-${s.key}`);
    if (!el) return;
    const idx = AGENT_STEPS.findIndex((x) => x.key === s.key);
    const activeIdx = AGENT_STEPS.findIndex((x) => x.key === activeKey);
    el.className = "agent-step-item";
    if (idx < activeIdx) el.classList.add("done");
    else if (s.key === activeKey) el.classList.add("active");
  });
}

function markAllStepsDone() {
  AGENT_STEPS.forEach((s) => {
    const el = document.getElementById(`step-${s.key}`);
    if (el) el.className = "agent-step-item done";
  });
  document.getElementById("progress-bar").classList.remove("running");
  highlightPipelineAgent("complete");
  document.querySelectorAll(".pipeline-row .pipe-agent").forEach((c) => {
    c.classList.add("done");
    c.classList.remove("active");
  });
}

/* ── Markdown preview ── */
function renderMarkdown(text) {
  if (!text) return "<p>No content</p>";
  let html = text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
  html = html.replace(/^### (.+)$/gm, "<h3>$1</h3>");
  html = html.replace(/^## (.+)$/gm, "<h2>$1</h2>");
  html = html.replace(/^# (.+)$/gm, "<h1>$1</h1>");
  html = html.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  html = html.replace(/\*([^*]+)\*/g, "<em>$1</em>");
  html = html.replace(/\[([^\]]+)\]/g, "<em>[$1]</em>");
  html = html.replace(/\n\n/g, "</p><p>");
  return `<p>${html}</p>`;
}

/* ── Tabs ── */
function setupTabs() {
  const panels = {
    preview: document.getElementById("tab-preview"),
    raw: document.getElementById("tab-raw"),
    sources: document.getElementById("tab-sources"),
  };
  document.querySelectorAll(".tab-bar .tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      document.querySelectorAll(".tab-bar .tab").forEach((t) => t.classList.remove("active"));
      tab.classList.add("active");
      Object.values(panels).forEach((p) => {
        p.classList.remove("active");
        p.classList.add("hidden");
      });
      const panel = panels[tab.dataset.tab];
      panel.classList.remove("hidden");
      panel.classList.add("active");
    });
  });
}

async function retryExportFormats() {
  if (!lastPaperData?.final_paper) {
    showToast("No paper content to export", "error");
    return;
  }
  const btn = document.getElementById("retry-export-btn");
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Building files…";
  }
  const author = getAuthorProfile();
  try {
    const res = await fetch(`${API}/api/paper/export`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        final_paper: lastPaperData.final_paper,
        topic: lastPaperData.topic || document.getElementById("topic-input").value.trim(),
        field: lastPaperData.field || document.getElementById("field-select").value,
        sources: lastPaperData.sources || [],
        generate_pdf: document.getElementById("gen-pdf")?.checked ?? true,
        generate_docx: document.getElementById("gen-docx")?.checked ?? true,
        generate_latex: document.getElementById("gen-latex")?.checked ?? true,
        author_name: author.author_name,
        author_affiliation: author.author_affiliation,
      }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || "Export failed");
    }
    const exported = await res.json();
    showPaperResult({ ...lastPaperData, ...exported });
    showToast("Download files ready", "success");
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = "Build downloads";
    }
  }
}

function updateExportUI(data) {
  const pdfLink = document.getElementById("pdf-download");
  const docxLink = document.getElementById("docx-download");
  const latexLink = document.getElementById("latex-download");
  const retryBtn = document.getElementById("retry-export-btn");
  const statusEl = document.getElementById("export-status");

  const wantPdf = document.getElementById("gen-pdf")?.checked ?? true;
  const wantDocx = document.getElementById("gen-docx")?.checked ?? true;
  const wantLatex = document.getElementById("gen-latex")?.checked ?? true;

  const lines = [];
  let anyMissing = false;

  if (wantPdf) {
    if (data.pdf_url) {
      pdfLink.href = data.pdf_url;
      pdfLink.classList.remove("hidden");
    } else {
      pdfLink.classList.add("hidden");
      anyMissing = true;
      lines.push(`PDF: ${data.pdf_error || "not generated"}`);
    }
  } else {
    pdfLink.classList.add("hidden");
  }

  if (wantDocx) {
    if (data.docx_url) {
      docxLink.href = data.docx_url;
      docxLink.download = data.docx_filename || "paper.docx";
      docxLink.classList.remove("hidden");
    } else {
      docxLink.classList.add("hidden");
      anyMissing = true;
      lines.push(`DOCX: ${data.docx_error || "not generated"}`);
    }
  } else {
    docxLink.classList.add("hidden");
  }

  if (wantLatex) {
    if (data.latex_url) {
      latexLink.href = data.latex_url;
      latexLink.download = data.latex_filename || "paper.tex";
      latexLink.classList.remove("hidden");
    } else {
      latexLink.classList.add("hidden");
      anyMissing = true;
      lines.push(`LaTeX: ${data.latex_error || "not generated"}`);
    }
  } else {
    latexLink.classList.add("hidden");
  }

  if (statusEl) {
    if (anyMissing) {
      statusEl.textContent = lines.join(" · ");
      statusEl.classList.remove("hidden");
      statusEl.classList.add("err");
    } else if (data.pdf_url || data.docx_url || data.latex_url) {
      statusEl.textContent = "Downloads ready — use the buttons above.";
      statusEl.classList.remove("hidden", "err");
    } else {
      statusEl.classList.add("hidden");
    }
  }

  if (retryBtn) {
    retryBtn.classList.toggle("hidden", !anyMissing);
  }
}

function showPaperResult(data) {
  lastPaperData = data;
  const section = document.getElementById("output-section");
  const preview = document.getElementById("tab-preview");
  const raw = document.getElementById("tab-raw");
  const sources = document.getElementById("tab-sources");
  const meta = document.getElementById("output-meta");

  const text = data.final_paper || "No paper text returned.";
  preview.innerHTML = renderMarkdown(text);
  raw.textContent = text;

  sources.innerHTML = "";
  (data.sources || []).forEach((s, i) => {
    const li = document.createElement("li");
    li.style.animationDelay = `${i * 0.05}s`;
    li.textContent = s;
    sources.appendChild(li);
  });
  if (!data.sources?.length) {
    sources.innerHTML = "<li>No sources cited.</li>";
  }

  const wordCount = text.split(/\s+/).filter(Boolean).length;
  const pages = data.pdf_pages ? `${data.pdf_pages} pages` : "";
  const figs = data.figures_count ? ` · ${data.figures_count} figures` : "";
  const pageNote =
    data.pdf_pages && (data.pdf_pages < 15 || data.pdf_pages > 20)
      ? " · ⚠ outside 15–20 page target"
      : "";
  meta.textContent = `${data.field || "general"} · ${data.model || "?"} · ${data.total_execution_time || "?"}s · ${wordCount} words${pages ? ` · ${pages}` : ""}${pageNote}${figs}`;

  section.classList.remove("hidden");
  section.classList.add("success-pop");
  setTimeout(() => section.classList.remove("success-pop"), 600);

  updateExportUI(data);

  if (data.pdf_error) showToast(`PDF export failed: ${data.pdf_error}`, "error");
  if (data.docx_error) showToast(`DOCX export failed: ${data.docx_error}`, "error");
  if (data.latex_error) showToast(`LaTeX export failed: ${data.latex_error}`, "error");

  saveHistory(data);
  section.scrollIntoView({ behavior: "smooth", block: "start" });
}

/* ── History ── */
function saveHistory(data) {
  let hist = JSON.parse(localStorage.getItem(HISTORY_KEY) || "[]");
  // Avoid duplicating the same topic
  hist = hist.filter((h) => h.topic !== data.topic);
  hist.unshift({
    topic: data.topic,
    field: data.field,
    model: data.model,
    time: data.total_execution_time,
    at: new Date().toISOString(),
    final_paper: data.final_paper,
    pdf_url: data.pdf_url,
    pdf_filename: data.pdf_filename,
    pdf_pages: data.pdf_pages,
    figures_count: data.figures_count,
    docx_url: data.docx_url,
    docx_filename: data.docx_filename,
    latex_url: data.latex_url,
    latex_filename: data.latex_filename,
    sources: data.sources,
  });
  hist = hist.slice(0, MAX_HISTORY);
  localStorage.setItem(HISTORY_KEY, JSON.stringify(hist));
  renderHistory();
}

function renderHistory() {
  const list = document.getElementById("history-list");
  const hist = JSON.parse(localStorage.getItem(HISTORY_KEY) || "[]");
  if (!hist.length) {
    list.innerHTML = '<li class="history-empty">No papers generated yet.</li>';
    return;
  }
  list.innerHTML = "";
  hist.forEach((h) => {
    const li = document.createElement("li");
    li.className = "history-item";
    li.innerHTML = `<span class="hist-topic">${h.topic}</span><span class="hist-meta">${h.field} · ${h.time || "?"}s</span>`;
    li.onclick = () => {
      document.getElementById("topic-input").value = h.topic;
      document.getElementById("field-select").value = h.field || "general";
      updateFieldHint();
      
      if (h.final_paper) {
        showPaperResult({
          topic: h.topic,
          field: h.field,
          model: h.model,
          total_execution_time: h.time,
          final_paper: h.final_paper,
          pdf_url: h.pdf_url,
          pdf_filename: h.pdf_filename,
          pdf_pages: h.pdf_pages,
          figures_count: h.figures_count,
          docx_url: h.docx_url,
          docx_filename: h.docx_filename,
          latex_url: h.latex_url,
          latex_filename: h.latex_filename,
          sources: h.sources,
        });
        showToast("Loaded paper from history", "success");
      } else {
        showToast("Loaded topic from history", "info");
      }
    };
    list.appendChild(li);
  });
}

/* ── Copy ── */
function setupCopy() {
  document.getElementById("copy-btn").addEventListener("click", async () => {
    const text = lastPaperData?.final_paper || document.getElementById("tab-raw").textContent;
    try {
      await navigator.clipboard.writeText(text);
      showToast("Copied to clipboard", "success");
    } catch {
      showToast("Copy failed", "error");
    }
  });
}

let lastProgressAt = 0;

/* ── SSE stream ── */
function handleStreamEvent(event) {
  if (!event || !event.type) return;

  if (event.type === "progress" || event.type === "heartbeat") {
    updateProgressBar(
      event.progress != null ? event.progress : undefined,
      event.message
    );
    if (event.stage && event.stage !== "working") {
      setActiveStep(event.stage === "connected" ? "started" : event.stage);
      highlightPipelineAgent(event.stage);
      updatePipelineLiveStatus(event);
    }
    if (event.section) {
      updateProgressBar(
        event.progress,
        `${event.message} — ${event.section} (${event.section_index}/${event.section_total})`
      );
    }
    lastProgressAt = Date.now();
    return;
  }
  if (event.type === "result") return event.data;
  if (event.type === "error") throw new Error(event.message || "Pipeline failed");
  return null;
}

function stopPolling() {
  if (pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
  activeJobId = null;
}

async function cancelGeneration() {
  if (!activeJobId) return;
  showCancelButtons(true);
  document.querySelectorAll(".btn-cancel").forEach((b) => {
    b.disabled = true;
    b.textContent = b.id.includes("progress") ? "Stopping…" : "Stopping generation…";
  });
  try {
    await fetch(`${API}/api/paper/job/${activeJobId}/cancel`, { method: "POST" });
    updateProgressBar(null, "Cancellation requested — finishing current step…");
    showToast("Stopping generation…", "info");
  } catch {
    showToast("Could not send cancel request", "error");
  }
}

function pollPaperJob(jobId) {
  activeJobId = jobId;
  return new Promise((resolve, reject) => {
    let polls = 0;
    const maxPolls = 7200;
    stopPolling();
    pollTimer = setInterval(async () => {
      polls += 1;
      if (polls > maxPolls) {
        stopPolling();
        reject(new Error("Pipeline timed out after 2 hours"));
        return;
      }
      try {
        const res = await fetch(`${API}/api/paper/job/${jobId}`);
        if (!res.ok) {
          stopPolling();
          reject(new Error("Lost connection to pipeline job"));
          return;
        }
        const status = await res.json();
        if (status.latest) {
          handleStreamEvent(status.latest);
        } else if (!status.done) {
          updateProgressBar(null, "Pipeline running…");
        }
        if (status.done) {
          stopPolling();
          if (status.cancelled || (status.error && /cancel/i.test(status.error))) {
            reject(new Error(status.error || "Generation cancelled"));
          } else if (status.error) {
            reject(new Error(status.error));
          } else {
            resolve(status.result);
          }
        }
      } catch (err) {
        stopPolling();
        reject(err);
      }
    }, 1000);
  });
}

async function consumeSSEStream(response) {
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let finalResult = null;
  lastProgressAt = Date.now();

  const stallInterval = setInterval(() => {
    if (Date.now() - lastProgressAt > 90000) {
      updateProgressBar(
        null,
        "No updates for 90s — likely waiting on Ollama or loading models. Keep this tab open."
      );
    }
  }, 15000);

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const parts = buffer.split("\n\n");
      buffer = parts.pop() || "";

      for (const part of parts) {
        const line = part.split("\n").find((l) => l.startsWith("data: "));
        if (!line) continue;
        try {
          const event = JSON.parse(line.slice(6));
          if (event.type === "result") {
            finalResult = event.data;
          } else {
            handleStreamEvent(event);
          }
        } catch {
          /* partial or invalid JSON */
        }
      }
    }

    if (buffer.trim()) {
      const line = buffer.split("\n").find((l) => l.startsWith("data: "));
      if (line) {
        try {
          const event = JSON.parse(line.slice(6));
          if (event.type === "result") finalResult = event.data;
          else handleStreamEvent(event);
        } catch {
          /* ignore */
        }
      }
    }
  } finally {
    clearInterval(stallInterval);
  }

  return finalResult;
}

async function generatePaper() {
  const topic = document.getElementById("topic-input").value.trim();
  const model = document.getElementById("model-select").value;
  const field = document.getElementById("field-select").value;

  if (!model) {
    showToast("No Ollama model available. Run: ollama pull llama3:8b", "error");
    await loadOllamaModels();
    return;
  }
  
  const generate_pdf = document.getElementById("gen-pdf").checked;
  const generate_docx = document.getElementById("gen-docx").checked;
  const generate_latex = document.getElementById("gen-latex").checked;

  const btn = document.getElementById("generate-btn");
  const spinner = document.getElementById("gen-spinner");
  const btnText = btn.querySelector(".btn-generate-text");

  if (!topic || topic.length < MIN_TOPIC_CHARS) {
    showToast(`Enter a research topic (at least ${MIN_TOPIC_CHARS} characters)`, "error");
    return;
  }

  saveAuthorProfile();
  const author = getAuthorProfile();

  if (!generate_pdf && !generate_docx && !generate_latex) {
    showToast("Please select at least one format to generate", "error");
    return;
  }

  btn.disabled = true;
  btnText.textContent = "Generating…";
  spinner.classList.remove("hidden");
  document.getElementById("output-section").classList.add("hidden");
  document.getElementById("pdf-download").classList.add("hidden");
  document.getElementById("docx-download").classList.add("hidden");
  document.getElementById("latex-download").classList.add("hidden");

  initProgress();
  updateProgressBar(1, "Submitting job…");

  try {
    const startRes = await fetch(`${API}/api/paper/generate/start`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        topic,
        model,
        field,
        format_template_arxiv: document.getElementById("format-template-arxiv")?.value.trim() || "",
        generate_pdf,
        generate_docx,
        generate_latex,
        author_name: author.author_name,
        author_affiliation: author.author_affiliation,
      }),
    });

    if (!startRes.ok) {
      let detail = "Generation failed";
      try {
        const err = await startRes.json();
        detail = err.detail || detail;
      } catch { /* ignore */ }
      throw new Error(detail);
    }

    const { job_id: jobId } = await startRes.json();
    if (!jobId) throw new Error("Server did not return a job id");

    const data = await pollPaperJob(jobId);
    if (!data) throw new Error("No result received from pipeline");

    markAllStepsDone();
    stopElapsedTimer();
    updateProgressBar(100, `Complete in ${data.total_execution_time || "?"}s`);
    showPaperResult(data);
    showToast("Research paper generated successfully!", "success");
  } catch (err) {
    stopElapsedTimer();
    stopPolling();
    document.getElementById("progress-bar").classList.remove("running");
    const cancelled = /cancel/i.test(err.message);
    showToast(err.message, cancelled ? "info" : "error");
    updateProgressBar(null, cancelled ? err.message : `Failed: ${err.message}`);
  } finally {
    showCancelButtons(false);
    resetPipelineLiveLabels();
    btn.disabled = false;
    btnText.textContent = "Generate Research Paper";
    spinner.classList.add("hidden");
    refreshUI();
  }
}

/* ═══════════════════════════════════════════
   NEW UI — View switching + Chat
   ═══════════════════════════════════════════ */

/* ── Topbar Tab Switching ── */
function animateView(viewEl) {
  if (!viewEl) return;
  viewEl.classList.remove("view-enter");
  void viewEl.offsetWidth;
  viewEl.classList.add("view-enter");
}

function setupViewTabs() {
  const tabQuick  = document.getElementById("tab-chat");
  const tabMulti  = document.getElementById("tab-generate");
  const viewChat  = document.getElementById("view-chat");
  const viewGen   = document.getElementById("view-generate");

  tabQuick.addEventListener("click", () => {
    tabQuick.classList.add("active");
    tabMulti.classList.remove("active");
    viewChat.classList.remove("hidden");
    viewGen.classList.add("hidden");
    animateView(viewChat);
  });

  tabMulti.addEventListener("click", () => {
    tabMulti.classList.add("active");
    tabQuick.classList.remove("active");
    viewGen.classList.remove("hidden");
    viewChat.classList.add("hidden");
    animateView(viewGen);
    document.querySelectorAll("#view-generate .card").forEach((card, i) => {
      card.classList.add("stagger-in");
      card.style.animationDelay = `${i * 0.07}s`;
    });
  });
}

function setupPageAnimations() {
  document.querySelector(".sidebar-brand")?.classList.add("stagger-in");
  document.querySelectorAll(".sidebar-group, .kb-stat-card").forEach((el, i) => {
    el.classList.add("stagger-in");
    el.style.animationDelay = `${0.05 + i * 0.04}s`;
  });
  document.querySelectorAll("#view-generate .card").forEach((card, i) => {
    card.classList.add("stagger-in");
    card.style.animationDelay = `${0.15 + i * 0.06}s`;
  });
}

/* ── Chat Input ── */
function setupChat() {
  const textarea = document.getElementById("chat-input");
  const sendBtn  = document.getElementById("chat-send");
  const counter  = document.getElementById("chat-char");
  const messages = document.getElementById("chat-messages");

  function autoResize() {
    textarea.style.height = "auto";
    textarea.style.height = Math.min(textarea.scrollHeight, 160) + "px";
  }

  function addMessage(text, role = "user") {
    const wrap = document.createElement("div");
    wrap.className = `chat-message ${role === "user" ? "user-message" : "bot-message"}`;

    const avatar = document.createElement("div");
    if (role === "user") {
      avatar.className = "chat-avatar user-avatar-chat";
      avatar.innerHTML = `<svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor"><path d="M12 12c2.7 0 4.8-2.1 4.8-4.8S14.7 2.4 12 2.4 7.2 4.5 7.2 7.2 9.3 12 12 12zm0 2.4c-3.2 0-9.6 1.6-9.6 4.8v2.4h19.2v-2.4c0-3.2-6.4-4.8-9.6-4.8z"/></svg>`;
    } else {
      avatar.className = "chat-avatar bot-avatar";
      avatar.innerHTML = `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>`;
    }

    const bubble = document.createElement("div");
    bubble.className = "chat-bubble";
    bubble.textContent = text;

    wrap.appendChild(avatar);
    wrap.appendChild(bubble);
    messages.appendChild(wrap);
    messages.scrollTop = messages.scrollHeight;
    return bubble;
  }

  function addTypingIndicator() {
    const wrap = document.createElement("div");
    wrap.className = "chat-message bot-message";
    wrap.id = "typing-indicator";

    const avatar = document.createElement("div");
    avatar.className = "chat-avatar bot-avatar";
    avatar.innerHTML = `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>`;

    const bubble = document.createElement("div");
    bubble.className = "chat-bubble typing";
    bubble.innerHTML = `<span class="typing-dot"></span><span class="typing-dot"></span><span class="typing-dot"></span>`;

    wrap.appendChild(avatar);
    wrap.appendChild(bubble);
    messages.appendChild(wrap);
    messages.scrollTop = messages.scrollHeight;
  }

  function removeTypingIndicator() {
    const el = document.getElementById("typing-indicator");
    if (el) el.remove();
  }

  async function sendMessage() {
    const query = textarea.value.trim();
    if (!query) return;

    const health = await fetchHealth();
    if ((health.index?.chunk_count ?? 0) <= 0) {
      showToast("Upload PDFs and rebuild the index before chatting", "error");
      return;
    }

    addMessage(query, "user");
    textarea.value = "";
    counter.textContent = "0";
    autoResize();
    sendBtn.disabled = true;
    addTypingIndicator();

    try {
      const model = document.getElementById("model-select").value;
      const res = await fetch(`${API}/api/rag/query`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query, model, top_k: 5 }),
      });
      const data = await res.json();
      removeTypingIndicator();
      if (data.success) {
        addMessage(data.answer || data.response || "No answer returned.", "bot");
      } else {
        addMessage(data.detail || "Sorry, I couldn\'t process that request.", "bot");
      }
    } catch (err) {
      removeTypingIndicator();
      addMessage("I\'m having trouble connecting to the backend. Make sure the server is running.", "bot");
    } finally {
      sendBtn.disabled = !textarea.value.trim();
    }
  }

  textarea.addEventListener("input", () => {
    autoResize();
    counter.textContent = `${textarea.value.length} / 2000`;
    sendBtn.disabled = !textarea.value.trim();
  });

  textarea.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  });

  sendBtn.addEventListener("click", sendMessage);
}

/* ── Conversation Date ── */
function setupConvDate() {
  const el = document.getElementById("conv-time-1");
  if (!el) return;
  const now = new Date();
  el.textContent = now.toLocaleString("en-US", {
    month: "numeric", day: "numeric", year: "numeric",
    hour: "numeric", minute: "2-digit", hour12: true
  });
}

/* ── New Research Button ── */
let convCounter = 1;

function createNewConversation() {
  convCounter++;
  const list = document.getElementById("conv-list");

  // Deactivate all existing items
  list.querySelectorAll(".conv-item").forEach(i => i.classList.remove("active"));

  // Add new conversation to history
  const li = document.createElement("li");
  li.className = "conv-item active";
  li.dataset.id = convCounter;
  const now = new Date().toLocaleString("en-US", {
    month: "numeric", day: "numeric", year: "numeric",
    hour: "numeric", minute: "2-digit", hour12: true
  });
  li.innerHTML = `
    <div class="conv-name">Conversation ${convCounter}</div>
    <div class="conv-time">${now}</div>
  `;
  li.addEventListener("click", () => {
    list.querySelectorAll(".conv-item").forEach(i => i.classList.remove("active"));
    li.classList.add("active");
  });
  list.appendChild(li);

  // Clear chat messages but keep welcome message
  const messages = document.getElementById("chat-messages");
  messages.innerHTML = `
    <div class="welcome-message">
      <div class="wm-icon">
        <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>
      </div>
      <div class="wm-text">
        <h2>New Research Session</h2>
        <p>Start a new conversation. Your previous chats are saved in the sidebar.</p>
        <div class="wm-hints">
          <span class="wm-hint" data-q="Summarize the key findings in my documents">Summarize key findings</span>
          <span class="wm-hint" data-q="What are the main research gaps discussed?">Research gaps</span>
          <span class="wm-hint" data-q="What methodologies are described?">Methodologies used</span>
        </div>
      </div>
    </div>`;

  // Re-wire hint chips
  messages.querySelectorAll(".wm-hint").forEach(hint => {
    hint.addEventListener("click", () => {
      const ta = document.getElementById("chat-input");
      if (ta && hint.dataset.q) {
        ta.value = hint.dataset.q;
        ta.dispatchEvent(new Event("input"));
        ta.focus();
      }
    });
  });

  // Switch to Quick Search tab
  document.getElementById("tab-chat").click();
  document.getElementById("chat-input")?.focus();
  showToast("New research session started", "info");
}

function setupNewResearch() {
  document.getElementById("btn-new-research")?.addEventListener("click", createNewConversation);
  document.getElementById("btn-open-chat")?.addEventListener("click", () => {
    document.getElementById("tab-chat").click();
    document.getElementById("chat-input")?.focus();
  });
}

/* ── Init ── */
document.getElementById("rebuild-btn").addEventListener("click", rebuildIndex);
document.getElementById("generate-btn").addEventListener("click", generatePaper);

// Wire up the upload button to trigger the file input
document.getElementById("btn-upload")?.addEventListener("click", () => {
  document.getElementById("file-input").click();
});

// Wire up instructions modal
document.getElementById("btn-how-to")?.addEventListener("click", () => {
  document.getElementById("instructions-modal")?.classList.remove("hidden");
});
document.getElementById("close-instructions")?.addEventListener("click", () => {
  document.getElementById("instructions-modal")?.classList.add("hidden");
});
document.getElementById("close-instructions-btn")?.addEventListener("click", () => {
  document.getElementById("instructions-modal")?.classList.add("hidden");
});

// Wire wm-hint chips to chat
  document.querySelectorAll(".wm-hint").forEach((hint) => {
    hint.addEventListener("click", () => {
      if (hint.classList.contains("disabled")) {
        showToast("Upload PDFs and rebuild the index first", "info");
        return;
      }
      const q = hint.dataset.q;
      const ta = document.getElementById("chat-input");
      if (ta && q) {
        ta.value = q;
        ta.dispatchEvent(new Event("input"));
        ta.focus();
      }
    });
  });
document.getElementById("field-select").addEventListener("change", updateFieldHint);
document.getElementById("model-select").addEventListener("change", (e) => {
  localStorage.setItem("paperforge_model", e.target.value);
});

setupDropZone();
setupGuide();
setupTopicInput();
setupTabs();
setupCopy();
setupViewTabs();
setupPageAnimations();
setupAuthorProfile();
setupChat();
document.getElementById("cancel-generate-btn")?.addEventListener("click", cancelGeneration);
document.getElementById("cancel-generate-btn-progress")?.addEventListener("click", cancelGeneration);
document.getElementById("retry-export-btn")?.addEventListener("click", retryExportFormats);
setupConvDate();
setupNewResearch();
renderHistory();
refreshUI();
loadFields();
loadOllamaModels();

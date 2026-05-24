/* =========================================================
   PaperForge — Chatbot JS
   ========================================================= */

const HISTORY_GROUPS = [
  { id:"g1", title:"Design Thinking",         active:true  },
  { id:"g2", title:"E-Commerce Website Code", active:false },
  { id:"g3", title:"Climate Change Research", active:false },
  { id:"g4", title:"Neural Network Basics",   active:false },
];

const AI_RESPONSES = [
  `Based on your uploaded PDFs, here's what I found:\n\nThe **Double Diamond model** consists of four phases:\n\n1. **Discover** — broad exploration via user research\n2. **Define** — synthesise findings into a problem statement\n3. **Develop** — ideate and prototype solutions\n4. **Deliver** — test, refine, and ship\n\nDeveloped by the British Design Council in 2005, it's the most cited framework in human-centred design.`,
  `I've analysed your reference documents via the local RAG pipeline. Key finding:\n\nThe transformer architecture (Vaswani et al., 2017) replaced recurrent networks with self-attention:\n\n\`\`\`\nAttention(Q, K, V) = softmax(QKᵀ / √d_k) · V\n\`\`\`\n\nThis enables full parallelism during training, dramatically outperforming LSTMs on long sequences.`,
  `Running the **7-agent PaperOrchestra pipeline** on your topic. Estimated time: ~2 minutes.\n\nAgents queued:\n- **Outline Agent** → Structure planning\n- **Literature Review** → RAG + citations\n- **Section Writer** → 5 sections\n- **Content Refiner** → Polish & coherence\n- **Autorater** → Quality scoring\n\nAll running locally via Ollama. No data leaves your machine.`,
  `Found **3 relevant passages** across your uploaded PDFs via ChromaDB vector search.\n\nTop match (similarity 0.91):\n> *"The proposed multi-agent framework demonstrates a 23% improvement in factual accuracy over single-agent baselines across five benchmark datasets."*\n\nShall I auto-generate the BibTeX citation for this passage?`,
];

let aiIdx = 0;
let isStreaming = false;
let activeGroupId = "g1";
let uploadedFiles = [];

const $ = id => document.getElementById(id);

const messagesContainer = $("messagesContainer");
const messageInput      = $("messageInput");
const sendBtn           = $("sendBtn");
const historyList       = $("historyList");
const searchInput       = $("searchInput");
const uploadBtn         = $("uploadBtn");
const fileInput         = $("fileInput");
const uploadStatus      = $("uploadStatus");
const chatTitle         = $("chatTitle");
const charCount         = $("charCount");

// ── History ──────────────────────────────────────────────
function renderHistory(filter = "") {
  const items = HISTORY_GROUPS.filter(g =>
    g.title.toLowerCase().includes(filter.toLowerCase())
  );
  historyList.innerHTML = "";
  items.forEach(g => {
    const li = document.createElement("li");
    li.className = "history-item" + (g.id === activeGroupId ? " history-item--active" : "");
    li.innerHTML = `
      <div class="history-item__dot"></div>
      <span class="history-item__title">${escHtml(g.title)}</span>
    `;
    li.addEventListener("click", () => selectGroup(g.id, g.title));
    historyList.appendChild(li);
  });
}

function selectGroup(id, title) {
  activeGroupId = id;
  chatTitle.textContent = title;
  renderHistory(searchInput.value);
  messagesContainer.innerHTML = `<div class="messages-date-divider"><span>Today</span></div>`;
  appendAI(`You opened **${title}**. How can I help with this research topic? Upload PDFs to use as reference material.`);
}

// ── Message helpers ───────────────────────────────────────
function escHtml(s) {
  return s.replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;");
}

function renderMd(text) {
  return text
    .replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;")
    .replace(/```([\s\S]*?)```/g,"<pre><code>$1</code></pre>")
    .replace(/`([^`]+)`/g,"<code>$1</code>")
    .replace(/\*\*(.+?)\*\*/g,"<strong>$1</strong>")
    .replace(/\*(.+?)\*/g,"<em>$1</em>")
    .replace(/\n/g,"<br/>");
}

function makeGroup(role, label) {
  const g = document.createElement("div");
  g.className = `message-group message-group--${role}`;
  const s = document.createElement("div");
  s.className = "message-sender";
  s.textContent = label;
  g.appendChild(s);
  return g;
}

function makeActions(labels) {
  const wrap = document.createElement("div");
  wrap.className = "message-actions";
  const icons = {
    "Copy": `<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>`,
    "Regenerate": `<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/></svg>`,
    "Share": `<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><line x1="8.59" y1="13.51" x2="15.42" y2="17.49"/><line x1="15.41" y1="6.51" x2="8.59" y2="10.49"/></svg>`,
  };
  labels.forEach(label => {
    const btn = document.createElement("button");
    btn.className = "msg-action-btn";
    btn.innerHTML = (icons[label]||"") + " " + label;
    btn.addEventListener("click", e => { e.stopPropagation(); onAction(label, btn); });
    wrap.appendChild(btn);
  });
  return wrap;
}

function onAction(label, btn) {
  if (label === "Copy") {
    const bubble = btn.closest(".message-group").querySelector(".message-bubble");
    navigator.clipboard.writeText(bubble.innerText).then(() => {
      const orig = btn.innerHTML;
      btn.innerHTML = "✓ Copied";
      setTimeout(() => btn.innerHTML = orig, 1500);
    }).catch(()=>{});
  }
  if (label === "Regenerate") {
    btn.closest(".message-group").remove();
    streamAI(AI_RESPONSES[aiIdx++ % AI_RESPONSES.length]);
  }
}

function appendUser(text) {
  const g = makeGroup("user", "You");
  const b = document.createElement("div");
  b.className = "message-bubble";
  b.innerHTML = renderMd(text);
  g.appendChild(b);
  g.appendChild(makeActions(["Copy","Share"]));
  messagesContainer.appendChild(g);
  scrollBottom();
}

function appendAI(text) {
  const g = makeGroup("ai", "⚡ PaperForge");
  const b = document.createElement("div");
  b.className = "message-bubble";
  b.innerHTML = renderMd(text);
  g.appendChild(b);
  g.appendChild(makeActions(["Copy","Regenerate","Share"]));
  messagesContainer.appendChild(g);
  scrollBottom();
}

// ── Streaming ─────────────────────────────────────────────
async function streamAI(fullText) {
  isStreaming = true;
  sendBtn.disabled = true;

  // Typing indicator
  const tg = makeGroup("ai", "⚡ PaperForge");
  const ti = document.createElement("div");
  ti.className = "typing-indicator";
  for (let i=0;i<3;i++) { const d=document.createElement("div"); d.className="typing-dot"; ti.appendChild(d); }
  tg.appendChild(ti);
  messagesContainer.appendChild(tg);
  scrollBottom();

  await delay(700 + Math.random()*400);
  tg.remove();

  const g = makeGroup("ai", "⚡ PaperForge");
  const b = document.createElement("div");
  b.className = "message-bubble";
  g.appendChild(b);
  messagesContainer.appendChild(g);
  scrollBottom();

  let displayed = "";
  for (const ch of [...fullText]) {
    displayed += ch;
    b.innerHTML = renderMd(displayed) + `<span class="streaming-cursor"></span>`;
    scrollBottom();
    let ms = 7 + Math.random()*10;
    if (".,!?".includes(ch)) ms = 100 + Math.random()*70;
    else if (ch==="\n") ms = 50;
    await delay(ms);
  }

  b.innerHTML = renderMd(fullText);
  g.appendChild(makeActions(["Copy","Regenerate","Share"]));
  isStreaming = false;
  sendBtn.disabled = false;
  scrollBottom();
}

function sendMessage() {
  const text = messageInput.value.trim();
  if (!text || isStreaming) return;
  appendUser(text);
  messageInput.value = "";
  charCount.textContent = "0 / 2000";
  autoResize(messageInput);
  sendBtn.disabled = true;
  streamAI(AI_RESPONSES[aiIdx++ % AI_RESPONSES.length]);
}

// ── Utils ─────────────────────────────────────────────────
const delay = ms => new Promise(r => setTimeout(r, ms));
const scrollBottom = () => messagesContainer.scrollTop = messagesContainer.scrollHeight;
function autoResize(ta) {
  ta.style.height = "auto";
  ta.style.height = Math.min(ta.scrollHeight, 130) + "px";
}

// ── Events ────────────────────────────────────────────────
sendBtn.addEventListener("click", sendMessage);

messageInput.addEventListener("keydown", e => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendMessage(); }
});

messageInput.addEventListener("input", () => {
  autoResize(messageInput);
  const len = messageInput.value.length;
  charCount.textContent = `${len} / 2000`;
  sendBtn.disabled = len === 0 || isStreaming;
});

searchInput.addEventListener("input", () => renderHistory(searchInput.value));

$("addGroupBtn").addEventListener("click", () => {
  const name = prompt("New group name:");
  if (name?.trim()) {
    const id = "g" + Date.now();
    HISTORY_GROUPS.unshift({ id, title: name.trim(), active:false });
    renderHistory(searchInput.value);
    selectGroup(id, name.trim());
  }
});

uploadBtn.addEventListener("click", () => fileInput.click());

fileInput.addEventListener("change", e => {
  const files = Array.from(e.target.files);
  if (!files.length) return;
  uploadedFiles = [...uploadedFiles, ...files];
  uploadStatus.textContent = `📎 ${uploadedFiles.length} file${uploadedFiles.length>1?"s":""} attached`;
  appendAI(`Received **${files.length}** PDF${files.length>1?"s":""}: *${files.map(f=>f.name).join(", ")}*.\n\nProcessing through ChromaDB for RAG queries — running entirely offline on your machine.`);
  fileInput.value = "";
});

// ── Init ──────────────────────────────────────────────────
renderHistory();
appendAI(`Hello! I'm your **PaperForge Chatbot** powered by deepseek-r1:14b via Ollama.\n\nI can help you:\n- 🔍 **Search** your uploaded PDFs via RAG\n- 📝 **Generate** full research papers with the 7-agent pipeline\n- 📄 **Export** IEEE-style PDFs via ReportLab\n\nUpload your reference PDFs using the toolbar below, then ask me anything.`);
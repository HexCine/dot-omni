"""Self-contained zero-CDN Local Control Dashboard for dot-omni (127.0.0.1 only).
Features bilingual RU/EN UI, visual 4-step setup checklist with live public-tunnel
self-test, multi-turn thread playground (Ctrl+V screenshots & files), and
one-click artifact downloads.
"""
from __future__ import annotations

import html
import json
import sys
from pathlib import Path


def render_dashboard(
    nonce: str,
    version: str,
    dot_only_mode: bool,
    port: int,
    dot_secret_path: str,
    *,
    public_url: str = "",
    tunnel_mode: str = "",
    workspace_roots: list[str] | None = None,
) -> str:
    boot_data = {
        "nonce": nonce,
        "version": version,
        "dotOnly": dot_only_mode,
        "port": port,
        "secretPath": dot_secret_path,
        "publicUrl": public_url,
        "tunnelMode": tunnel_mode,
        "workspaceRoots": workspace_roots or [],
        "pythonBin": sys.executable or ("python" if sys.platform.startswith("win") else "python3"),
        "repoRoot": str(Path(__file__).resolve().parent.parent),
    }
    safe_ver = html.escape(version, quote=True)
    mode_badge = (
        '<span class="pill ok">DOT-ONLY · pure_reasoning · $0 API</span>'
        if dot_only_mode
        else '<span class="pill warn">STANDARD · Cloud tools allowed</span>'
    )
    boot_json = json.dumps(boot_data, ensure_ascii=False).replace("</", "<\\/")
    return (
        _TEMPLATE.replace("__VERSION__", safe_ver)
        .replace("__MODE_BADGE__", mode_badge)
        .replace("__BOOT_JSON__", boot_json)
    )


_TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>dot-omni · ChatGPT Dot MCP Gateway</title>
<style>
:root{--bg:#0c0f14;--panel:#141922;--panel2:#0f131a;--line:#242c38;--ink:#f2efe9;--muted:#95a0b3;--acc:#e05a36;--acc2:#e6b44c;--ok:#3fb97a;--warn:#e5a93c;--err:#e5534b}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.5 system-ui,-apple-system,Segoe UI,sans-serif}
main{max-width:1220px;margin:0 auto;padding:22px 18px 64px}
header{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:12px;margin-bottom:18px;padding-bottom:14px;border-bottom:1px solid var(--line)}
h1{margin:0;font-size:23px;letter-spacing:-.02em}
.sub{color:var(--muted);font-size:12.5px}
.row{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.steps{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-bottom:16px}
.step{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:11px 12px}
.step-top{display:flex;justify-content:space-between;align-items:center;gap:6px;margin-bottom:4px;font-size:12px;font-weight:700}
.step-body{font-size:12px;color:var(--muted);word-break:break-word}
.grid{display:grid;grid-template-columns:1.18fr 1fr;gap:16px;margin:14px 0}
.card{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:16px}
.card h2{margin:0 0 10px;font-size:12px;text-transform:uppercase;letter-spacing:.08em;color:var(--acc2)}
pre{background:var(--panel2);border:1px solid var(--line);border-radius:8px;padding:10px 11px;overflow:auto;white-space:pre-wrap;word-break:break-word;font:12px/1.45 ui-monospace,Consolas,monospace;margin:8px 0}
.pill{display:inline-flex;align-items:center;gap:5px;padding:2px 9px;border-radius:999px;font-size:11.5px;font-weight:700}
.ok{background:rgba(63,185,122,.16);color:var(--ok)}.warn{background:rgba(229,169,60,.18);color:var(--warn)}.err{background:rgba(229,83,75,.18);color:var(--err)}.info{background:rgba(150,160,178,.15);color:var(--muted)}
input[type="text"],select,textarea{background:var(--panel2);color:var(--ink);border:1px solid var(--line);border-radius:8px;padding:8px 10px;font:inherit}
textarea{width:100%;min-height:92px;resize:vertical}
input:focus,select:focus,textarea:focus{outline:1px solid var(--acc)}
.dropzone{border:1px dashed var(--line);border-radius:8px;padding:10px 12px;margin:8px 0;background:var(--panel2);color:var(--muted);font-size:12.5px;cursor:pointer;transition:border-color .15s}
.dropzone.over{border-color:var(--acc);color:var(--ink)}
button{background:var(--acc);color:#fff;border:0;border-radius:8px;padding:7px 13px;font:inherit;font-size:13px;font-weight:600;cursor:pointer}
button.ghost{background:#1d2330;color:var(--ink);border:1px solid var(--line)}
button.sm{padding:4px 9px;font-size:12px;border-radius:6px}
button:disabled{opacity:.5;cursor:not-allowed}
.tabs{display:flex;gap:6px;margin-bottom:8px;flex-wrap:wrap}
.tab{background:var(--panel2);color:var(--muted);border:1px solid var(--line);padding:4px 9px;border-radius:7px;font-size:12px;cursor:pointer}
.tab.active{background:#232b38;color:var(--ink);border-color:var(--acc2)}
.task{border:1px solid var(--line);border-radius:9px;padding:11px 12px;background:var(--panel2);margin-bottom:10px}
.task-head{display:flex;justify-content:space-between;flex-wrap:wrap;gap:8px;align-items:center;font-size:12px;color:var(--muted)}
.task-prompt{margin:6px 0;color:var(--ink);white-space:pre-wrap}
.task-reply{margin-top:8px;padding-top:8px;border-top:1px solid var(--line);color:#d7f3e3;white-space:pre-wrap}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0}
.chip{background:#202735;border:1px solid var(--line);border-radius:6px;padding:2px 8px;font-size:12px;display:inline-flex;align-items:center;gap:5px}
.toast{position:fixed;right:18px;bottom:18px;background:#1d2633;border:1px solid var(--ok);color:var(--ink);padding:8px 13px;border-radius:8px;font-size:12.5px;display:none;z-index:20}
@media(max-width:960px){.steps{grid-template-columns:1fr 1fr}.grid{grid-template-columns:1fr}}
@media(max-width:560px){.steps{grid-template-columns:1fr}}
</style>
</head>
<body>
<main>
  <header>
    <div>
      <h1>dot-omni <span class="sub">v__VERSION__</span></h1>
      <div class="sub" id="subtitle"></div>
    </div>
    <div class="row">
      __MODE_BADGE__
      <span id="sub-pill" class="pill info">...</span>
      <button class="ghost sm" id="lang-btn" onclick="toggleLang()">RU / EN</button>
    </div>
  </header>

  <section class="steps">
    <div class="step">
      <div class="step-top"><span id="s1-title">1. Local Gateway</span><span class="pill ok">UP</span></div>
      <div class="step-body" id="s1-body"></div>
    </div>
    <div class="step">
      <div class="step-top"><span id="s2-title">2. HTTPS Tunnel</span><span id="s2-pill" class="pill info">...</span></div>
      <div class="step-body">
        <div id="s2-body"></div>
        <div class="row" style="margin-top:6px">
          <button class="ghost sm" id="probe-btn" onclick="runSelfTest()">Test URL</button>
          <button class="ghost sm" id="copy-url-btn" onclick="copyPublicUrl()">Copy URL</button>
        </div>
      </div>
    </div>
    <div class="step">
      <div class="step-top"><span id="s3-title">3. ChatGPT Dot</span><span id="s3-pill" class="pill warn">...</span></div>
      <div class="step-body">
        <div id="s3-body"></div>
        <div class="row" style="margin-top:6px">
          <button class="ghost sm" id="copy-boot-btn" onclick="copyBootPrompt()">Copy Boot Prompt</button>
        </div>
      </div>
    </div>
    <div class="step">
      <div class="step-top"><span id="s4-title">4. Workspace &amp; DB</span><span id="s4-pill" class="pill info">...</span></div>
      <div class="step-body">
        <div id="s4-body"></div>
        <div id="ws-chips" class="chips" style="margin-top:4px"></div>
        <div class="row" style="margin-top:6px">
          <input id="ws-input" type="text" placeholder="Add RO folder path..." style="flex:1;min-width:110px;padding:4px 7px;font-size:11.5px">
          <button class="ghost sm" id="ws-add-btn" onclick="addWorkspaceRoot()">+ Add</button>
        </div>
      </div>
    </div>
  </section>

  <div class="grid">
    <div class="card">
      <div class="row" style="justify-content:space-between;margin-bottom:8px">
        <h2 style="margin:0" id="pg-title">Multi-Turn Playground</h2>
        <div class="row">
          <button class="tab" onclick="applyPreset('review')" id="pr-review">Code Review</button>
          <button class="tab" onclick="applyPreset('ui')" id="pr-ui">UI Critique</button>
          <button class="tab" onclick="applyPreset('brainstorm')" id="pr-brain">Brainstorm</button>
        </div>
      </div>
      <div class="row" style="margin-bottom:8px">
        <select id="thread-select" style="flex:1;min-width:150px" onchange="onThreadPick()">
          <option value="">One-shot (no thread)</option>
        </select>
        <input id="thread-input" type="text" placeholder="thread_id (optional)" style="flex:1;min-width:140px">
      </div>
      <textarea id="prompt"></textarea>
      <div id="dropzone" class="dropzone" onclick="document.getElementById('file-input').click()">
        <span id="dz-label"></span>
        <input id="file-input" type="file" multiple hidden>
      </div>
      <div id="file-chips" class="chips"></div>
      <div class="row" style="justify-content:space-between;margin-top:8px">
        <span id="send-status" class="sub"></span>
        <div class="row">
          <button class="ghost sm" id="cancel-btn" style="display:none" onclick="cancelActive()">Cancel</button>
          <button class="ghost sm" id="clear-btn" onclick="clearFiles()">Clear files</button>
          <button id="send-btn" onclick="sendTest()">Send to Dot</button>
        </div>
      </div>
      <pre id="live-reply" style="display:none"></pre>
      <div id="live-files" class="chips"></div>
    </div>

    <div class="card">
      <h2 id="setup-title">Quick Connect &amp; Copy Hub</h2>
      <div id="health"></div>
      <div class="tabs" style="margin-top:10px">
        <button class="tab active" onclick="showTab('boot', this)">Dot Prompt</button>
        <button class="tab" onclick="showTab('mcp', this)">Claude / Cursor</button>
        <button class="tab" onclick="showTab('claudecode', this)">Claude Code</button>
        <button class="tab" onclick="showTab('codex', this)">Codex / HTTP</button>
        <button class="tab" onclick="showTab('sdk', this)">OpenAI SDK</button>
        <button class="tab" onclick="showTab('urls', this)">URLs</button>
      </div>
      <pre id="snippet"></pre>
      <div class="row">
        <button class="ghost sm" id="copy-snip-btn" onclick="copySnippet()">Copy snippet</button>
        <span class="sub" id="connect-hint"></span>
      </div>
    </div>
  </div>

  <div class="card">
    <div class="row" style="justify-content:space-between;margin-bottom:10px">
      <h2 style="margin:0" id="recent-title">Recent Tasks &amp; Artifacts</h2>
      <div class="row">
        <input id="filter-input" type="text" placeholder="Filter tasks..." style="padding:5px 9px;font-size:12.5px" oninput="renderTasks()">
        <span class="sub" id="task-count"></span>
      </div>
    </div>
    <div id="tasks">...</div>
  </div>
</main>
<div id="toast" class="toast"></div>
<script>
const BOOT = __BOOT_JSON__;
const NONCE = BOOT.nonce;
let LANG = (navigator.language || "en").toLowerCase().startsWith("ru") ? "ru" : "en";
let curTab = "boot";
let pendingFiles = [];
let activeRequestId = "";
let lastTasks = [];

const I18N = {
  ru: {
    subtitle: "Локальный мультимодальный MCP & OpenAI-шлюз для ChatGPT Dots (~2 МБ ОЗУ, только 127.0.0.1)",
    s1: "1. Локальный шлюз", s2: "2. HTTPS-туннель", s3: "3. Подписка Dot", s4: "4. База и Workspace",
    probe: "Проверить URL", copyUrl: "Скопировать URL", copyBoot: "Промпт подписки",
    pgTitle: "Мультидиалог (текст + скрины + файлы)",
    prReview: "Код-ревью", prUi: "Разбор UI", prBrain: "Брейншторм",
    oneShot: "Разовый запрос (без ветки)",
    threadPh: "Имя ветки (thread_id) для памяти...",
    promptPh: "Спросите ChatGPT Dot о чём угодно... Вставьте скриншот через Ctrl+V или перетащите PNG/PDF/DOCX/XLSX ниже.",
    dz: "Перетащите файлы, кликните или нажмите Ctrl+V для вставки скриншота (до 5 файлов, 12 МБ)",
    clear: "Очистить", send: "Отправить в Dot", cancel: "Отменить",
    setupTitle: "Быстрое подключение и конфиги", copySnip: "Скопировать",
    connectHint: "Или в терминале: dot-omni connect claude-desktop --write",
    recentTitle: "Последние задачи и файлы от Dot", filterPh: "Поиск по задачам...",
    copied: "Скопировано в буфер обмена",
    noSub: "Ожидает подписки Dot", subHint: "Добавьте MCP-сервер в ChatGPT (Auth: None) и отправьте Dot Prompt.",
    noTasks: "Пока нет задач. Попробуйте Playground выше или команду dot-omni ask.",
  },
  en: {
    subtitle: "Local Multimodal MCP & OpenAI Gateway for ChatGPT Dots (~2 MB RAM, loopback-only)",
    s1: "1. Local Gateway", s2: "2. HTTPS Tunnel", s3: "3. ChatGPT Dot", s4: "4. DB & Workspace",
    probe: "Test URL", copyUrl: "Copy URL", copyBoot: "Copy Boot Prompt",
    pgTitle: "Multi-Turn Playground (Text + Screenshots + Files)",
    prReview: "Code Review", prUi: "UI Critique", prBrain: "Brainstorm",
    oneShot: "One-shot (no thread)",
    threadPh: "Optional thread_id for memory...",
    promptPh: "Ask your ChatGPT Dot anything... Paste a screenshot with Ctrl+V or drop PNG/JPEG/PDF/DOCX/XLSX below.",
    dz: "Drop files here, click to pick, or press Ctrl+V to paste a screenshot (up to 5 files, 12 MB)",
    clear: "Clear files", send: "Send to Dot", cancel: "Cancel",
    setupTitle: "Quick Connect & Copy Hub", copySnip: "Copy snippet",
    connectHint: "Or auto-write via CLI: dot-omni connect claude-desktop --write",
    recentTitle: "Recent Tasks & Returned Artifacts", filterPh: "Filter tasks...",
    copied: "Copied to clipboard",
    noSub: "Waiting for Dot subscription", subHint: "Add Custom MCP Server in ChatGPT (Auth: None) and send the Boot Prompt.",
    noTasks: "No tasks yet. Use the Playground above or run dot-omni ask.",
  },
};

function getSnippets() {
  const pubUrl = BOOT.publicUrl || `https://<your-tunnel-host>/dot/mcp/${BOOT.secretPath}`;
  const bootRu = `Подпишись на события плагина dot-omni (событие dot.task.created, канал bb-dot). Когда приходит событие dot.task.created, отвечай строго в рамках обычного диалога Dot (pure_reasoning) — НЕ запускай ChatGPT Work, Codex, облачный компьютер или другие задачи с общим лимитом. Локальные read-only MCP-инструменты dot-omni (dot_get_task, dot_get_attachment, dot_list_threads, dot_get_thread_history, dot_search_history, dot_workspace_list, dot_workspace_search, dot_workspace_read) НЕ тратят общий лимит — используй их сам, чтобы находить прошлые треды, файлы, скриншоты и документы, прежде чем просить пользователя прислать их вручную. Финальный ответ обязательно возвращай через dot_reply с тем же request_id.`;
  const bootEn = `Subscribe to dot-omni plugin events (event dot.task.created, channel bb-dot). Whenever dot.task.created arrives, answer strictly inside Dot's own conversational dialog (pure_reasoning) — do NOT launch ChatGPT Work, Codex, cloud computer, or any shared-quota tool. Local read-only dot-omni MCP tools (dot_get_task, dot_get_attachment, dot_list_threads, dot_get_thread_history, dot_search_history, dot_workspace_list, dot_workspace_search, dot_workspace_read) do NOT consume shared quota — use them proactively to inspect past threads, files, screenshots, and docs instead of asking the user to paste them manually. Always return the final reply via dot_reply with the exact request_id.`;
  return {
    boot: LANG === "ru" ? bootRu : bootEn,
    mcp: JSON.stringify({
      mcpServers: {
        "chatgpt-dot": {
          command: BOOT.pythonBin || "python3",
          args: ["-m", "dot_omni", "mcp-stdio"],
          env: { PYTHONPATH: BOOT.repoRoot || "", PYTHONUTF8: "1" }
        }
      }
    }, null, 2),
    claudecode: `claude mcp add --transport http chatgpt-dot http://127.0.0.1:${BOOT.port}/mcp`,
    codex: `[mcp_servers.chatgpt-dot]\nurl = "http://127.0.0.1:${BOOT.port}/mcp"`,
    sdk: `from openai import OpenAI\nclient = OpenAI(base_url="http://127.0.0.1:${BOOT.port}/v1", api_key="<api_key_from_config.json>")\nresp = client.chat.completions.create(model="dot-reasoning", messages=[{"role":"user","content":"Review my architecture"}])\nprint(resp.choices[0].message.content)`,
    urls: `ChatGPT MCP URL    : ${pubUrl}\nAuthentication     : None\nClient MCP (HTTP)  : http://127.0.0.1:${BOOT.port}/mcp\nOpenAI API         : http://127.0.0.1:${BOOT.port}/v1/chat/completions\nBB dot-launcher    : http://127.0.0.1:${BOOT.port}/api/messages`,
  };
}

function toast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg; el.style.display = "block";
  clearTimeout(window._t); window._t = setTimeout(() => { el.style.display = "none"; }, 2200);
}

function copyText(txt) {
  navigator.clipboard.writeText(txt).then(() => toast(I18N[LANG].copied));
}

function applyLang() {
  const t = I18N[LANG];
  document.getElementById("subtitle").textContent = t.subtitle;
  document.getElementById("s1-title").textContent = t.s1;
  document.getElementById("s2-title").textContent = t.s2;
  document.getElementById("s3-title").textContent = t.s3;
  document.getElementById("s4-title").textContent = t.s4;
  document.getElementById("s1-body").textContent = `http://127.0.0.1:${BOOT.port} · MCP + OpenAI + BB`;
  document.getElementById("probe-btn").textContent = t.probe;
  document.getElementById("copy-url-btn").textContent = t.copyUrl;
  document.getElementById("copy-boot-btn").textContent = t.copyBoot;
  document.getElementById("pg-title").textContent = t.pgTitle;
  document.getElementById("pr-review").textContent = t.prReview;
  document.getElementById("pr-ui").textContent = t.prUi;
  document.getElementById("pr-brain").textContent = t.prBrain;
  document.getElementById("thread-select").options[0].textContent = t.oneShot;
  document.getElementById("thread-input").placeholder = t.threadPh;
  document.getElementById("prompt").placeholder = t.promptPh;
  document.getElementById("dz-label").textContent = t.dz;
  document.getElementById("clear-btn").textContent = t.clear;
  document.getElementById("send-btn").textContent = t.send;
  document.getElementById("cancel-btn").textContent = t.cancel;
  document.getElementById("setup-title").textContent = t.setupTitle;
  document.getElementById("copy-snip-btn").textContent = t.copySnip;
  document.getElementById("connect-hint").textContent = t.connectHint;
  document.getElementById("recent-title").textContent = t.recentTitle;
  document.getElementById("filter-input").placeholder = t.filterPh;
  document.getElementById("lang-btn").textContent = LANG === "ru" ? "EN" : "RU";
  document.getElementById("snippet").textContent = getSnippets()[curTab];
  updateTunnelStep();
}

function toggleLang() { LANG = LANG === "ru" ? "en" : "ru"; applyLang(); refresh(); }
function showTab(name, btn) {
  curTab = name;
  document.getElementById("snippet").textContent = getSnippets()[name];
  document.querySelectorAll(".card .tabs .tab").forEach(b => b.classList.toggle("active", b === btn));
}
function copySnippet() { copyText(getSnippets()[curTab]); }
function copyPublicUrl() { copyText(BOOT.publicUrl || `https://<your-tunnel-host>/dot/mcp/${BOOT.secretPath}`); }
function copyBootPrompt() { copyText(getSnippets().boot); }

function updateTunnelStep() {
  const pill = document.getElementById("s2-pill");
  const body = document.getElementById("s2-body");
  if (BOOT.publicUrl) {
    pill.className = "pill info"; pill.textContent = BOOT.tunnelMode || "HTTPS";
    body.textContent = BOOT.publicUrl;
  } else {
    pill.className = "pill warn"; pill.textContent = "Not set";
    body.textContent = LANG === "ru" ? "Запустите `dot-omni setup` для настройки туннеля" : "Run `dot-omni setup` to configure your tunnel";
  }
}

async function runSelfTest() {
  const btn = document.getElementById("probe-btn");
  const pill = document.getElementById("s2-pill");
  const body = document.getElementById("s2-body");
  btn.disabled = true;
  pill.className = "pill info"; pill.textContent = "...";
  try {
    const r = await fetch("/dashboard/selftest", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Dot-Omni-Nonce": NONCE },
      body: JSON.stringify({ url: BOOT.publicUrl })
    });
    const d = await r.json();
    if (d.ok) {
      pill.className = "pill ok"; pill.textContent = `OK ${d.latency_ms}ms`;
      body.textContent = d.url;
    } else {
      pill.className = "pill err"; pill.textContent = "FAIL";
      body.textContent = d.error || "Probe failed";
    }
  } catch (e) {
    pill.className = "pill err"; pill.textContent = "ERR";
    body.textContent = e.message;
  } finally {
    btn.disabled = false;
  }
}

function applyPreset(kind) {
  const el = document.getElementById("prompt");
  const presets = {
    review: LANG === "ru"
      ? "Проведи независимое код-ревью: 1) Вердикт, 2) Главные риски/баги, 3) Как упростить.\n\n"
      : "Give an independent code review: 1) Verdict, 2) Top bugs/risks, 3) Simpler design.\n\n",
    ui: LANG === "ru"
      ? "Разбери прикреплённый скриншот интерфейса как арт-директор: что ломает доверие и 3 главные правки.\n"
      : "Critique the attached UI screenshot as an art director: biggest flaws and top 3 concrete fixes.\n",
    brainstorm: LANG === "ru"
      ? "Предложи 3 нестандартных альтернативных подхода и укажи, какое моё допущение скорее всего ошибочно:\n\n"
      : "Propose 3 non-obvious alternative approaches and point out which assumption is most likely wrong:\n\n",
  };
  el.value = presets[kind] || "";
  el.focus();
}

function onThreadPick() {
  const val = document.getElementById("thread-select").value;
  document.getElementById("thread-input").value = val;
}

function renderChips() {
  const el = document.getElementById("file-chips");
  el.innerHTML = pendingFiles.map((f, i) =>
    `<span class="chip">${escapeHtml(f.name)} (${Math.max(1, Math.round(f.size/1024))} KB) <a href="#" style="color:var(--err);text-decoration:none" onclick="removeFile(${i});return false">×</a></span>`
  ).join("");
}
function removeFile(i) { pendingFiles.splice(i, 1); renderChips(); }
function clearFiles() { pendingFiles = []; renderChips(); }

function addFiles(fileList) {
  for (const file of fileList) {
    if (pendingFiles.length >= 5) break;
    const reader = new FileReader();
    reader.onload = () => {
      const res = String(reader.result || "");
      const b64 = res.includes(",") ? res.split(",", 2)[1] : res;
      pendingFiles.push({ name: file.name || "pasted.png", mime_type: file.type || "application/octet-stream", size: file.size, data_base64: b64 });
      renderChips();
    };
    reader.readAsDataURL(file);
  }
}

const dz = document.getElementById("dropzone");
dz.addEventListener("dragover", e => { e.preventDefault(); dz.classList.add("over"); });
dz.addEventListener("dragleave", () => dz.classList.remove("over"));
dz.addEventListener("drop", e => { e.preventDefault(); dz.classList.remove("over"); addFiles(e.dataTransfer.files); });
document.getElementById("file-input").addEventListener("change", e => { addFiles(e.target.files); e.target.value = ""; });
document.addEventListener("paste", e => {
  if (e.clipboardData && e.clipboardData.files && e.clipboardData.files.length) addFiles(e.clipboardData.files);
});

function downloadArtifact(name, content, mime) {
  const blob = new Blob([content], { type: mime || "text/plain;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = name || "artifact.txt";
  a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1500);
}

function renderFileButtons(files, targetEl) {
  targetEl.innerHTML = "";
  (files || []).forEach(f => {
    const b = document.createElement("button");
    b.className = "ghost sm";
    b.textContent = "↓ " + f.name;
    b.onclick = () => downloadArtifact(f.name, f.content || "", f.mime_type);
    targetEl.appendChild(b);
  });
}

async function addWorkspaceRoot() {
  const inp = document.getElementById("ws-input");
  const path = (inp.value || "").trim();
  if (!path) return;
  const hadNone = !document.querySelector("#ws-chips .chip");
  try {
    const r = await fetch("/dashboard/workspace", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Dot-Omni-Nonce": NONCE },
      body: JSON.stringify({ action: "add", path })
    });
    const d = await r.json();
    if (!r.ok) { toast(d.error || "Failed to add folder"); return; }
    inp.value = "";
    if (hadNone) {
      toast(LANG === "ru"
        ? "Первая папка подключена! Нажмите «Обновить инструменты» 1 раз в ChatGPT → Плагины → dot-omni"
        : "First folder mounted! Click 'Refresh tools' once in ChatGPT → Plugins → dot-omni");
    } else {
      toast(LANG === "ru" ? "Папка добавлена на лету (read-only)" : "Read-only folder mounted live");
    }
    refresh();
  } catch (e) { toast(e.message); }
}

async function removeWorkspaceRoot(path) {
  try {
    const r = await fetch("/dashboard/workspace", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Dot-Omni-Nonce": NONCE },
      body: JSON.stringify({ action: "remove", path })
    });
    if (r.ok) {
      toast(LANG === "ru" ? "Папка отключена" : "Folder unmounted");
      refresh();
    }
  } catch (e) { toast(e.message); }
}

async function cancelTask(rid) {
  if (!rid) return;
  await fetch("/dashboard/cancel", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Dot-Omni-Nonce": NONCE },
    body: JSON.stringify({ request_id: rid })
  });
  refresh();
}
function cancelActive() { if (activeRequestId) cancelTask(activeRequestId); }

async function sendTest() {
  const prompt = document.getElementById("prompt").value.trim();
  if (!prompt && !pendingFiles.length) return;
  const threadId = document.getElementById("thread-input").value.trim();
  const btn = document.getElementById("send-btn");
  const cbtn = document.getElementById("cancel-btn");
  const st = document.getElementById("send-status");
  const out = document.getElementById("live-reply");
  const lf = document.getElementById("live-files");
  btn.disabled = true; out.style.display = "none"; lf.innerHTML = "";
  st.textContent = "Dispatching webhook to ChatGPT Dot...";
  try {
    const r = await fetch("/dashboard/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Dot-Omni-Nonce": NONCE },
      body: JSON.stringify({ text: prompt || "Inspect the attached files.", thread_id: threadId, include_history: !!threadId, attachments: pendingFiles })
    });
    const d = await r.json();
    if (!r.ok) throw new Error(d.error || ("HTTP " + r.status));
    activeRequestId = d.request_id;
    cbtn.style.display = "inline-block";
    st.textContent = `Queued ${d.request_id} — waiting for Dot...`;
    pendingFiles = []; renderChips();
    await pollReply(d.request_id, st, out, lf);
  } catch (e) {
    st.textContent = "Error: " + e.message;
  } finally {
    btn.disabled = false; cbtn.style.display = "none"; activeRequestId = "";
    refresh();
  }
}

async function pollReply(rid, st, out, lf) {
  const started = Date.now();
  while (Date.now() - started < 180000) {
    await new Promise(r => setTimeout(r, 1600));
    const r = await fetch("/dashboard/tasks", { headers: { "X-Dot-Omni-Nonce": NONCE } });
    const d = await r.json();
    const task = (d.tasks || []).find(t => t.request_id === rid);
    if (!task) continue;
    const sec = Math.round((Date.now() - started) / 1000);
    if (task.reply_status === "replied") {
      st.textContent = `Replied in ${sec}s`;
      out.style.display = "block";
      out.textContent = task.reply;
      renderFileButtons(task.files || [], lf);
      return;
    }
    if (task.reply_status === "cancelled") {
      st.textContent = "Cancelled";
      return;
    }
    st.textContent = task.progress_text ? `${sec}s · ${task.progress_text}` : `Waiting for Dot (${sec}s)...`;
  }
  st.textContent = "Still pending — check Recent Tasks below.";
}

function escapeHtml(s) {
  return String(s || "").replace(/[&<>"']/g, c => ({ "&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;" }[c]));
}

function renderTasks() {
  const q = (document.getElementById("filter-input").value || "").trim().toLowerCase();
  const filtered = q ? lastTasks.filter(t =>
    (t.prompt || "").toLowerCase().includes(q) ||
    (t.reply || "").toLowerCase().includes(q) ||
    (t.thread_id || "").toLowerCase().includes(q) ||
    (t.request_id || "").toLowerCase().includes(q)
  ) : lastTasks;
  document.getElementById("task-count").textContent = `${filtered.length} / ${lastTasks.length}`;
  const container = document.getElementById("tasks");
  if (!filtered.length) {
    container.innerHTML = `<div class="sub">${escapeHtml(I18N[LANG].noTasks)}</div>`;
    return;
  }
  container.innerHTML = "";
  filtered.slice(0, 18).forEach(t => {
    const cls = t.reply_status === "replied" ? "ok" : (t.reply_status === "cancelled" ? "err" : "warn");
    const dur = t.reply_status === "replied" ? `${Math.max(1, Math.round(t.updated_at - t.created_at))}s` : t.delivery_status;
    const div = document.createElement("div");
    div.className = "task";
    const atts = (t.attachments || []).map(a => `<span class="chip">${escapeHtml(a.name)}</span>`).join("");
    div.innerHTML = `
      <div class="task-head">
        <span><b>${escapeHtml(t.request_id)}</b> · ${escapeHtml(t.source)} · ${escapeHtml(t.environment)}${t.thread_id ? ` · <span class="chip">${escapeHtml(t.thread_id)}</span>` : ""}</span>
        <span class="row">
          <span class="pill ${cls}">${escapeHtml(t.reply_status)} (${escapeHtml(dur)})</span>
          ${t.reply_status === "pending" ? `<button class="ghost sm" onclick="cancelTask('${escapeHtml(t.request_id)}')">×</button>` : ""}
        </span>
      </div>
      ${atts ? `<div class="chips">${atts}</div>` : ""}
      <div class="task-prompt">${escapeHtml(t.prompt).slice(0, 480)}</div>
      ${t.progress_text && t.reply_status === "pending" ? `<div class="sub">Progress: ${escapeHtml(t.progress_text)}</div>` : ""}
      ${t.reply ? `<div class="task-reply">${escapeHtml(t.reply).slice(0, 1500)}</div>` : ""}
    `;
    if (t.files && t.files.length) {
      const fwrap = document.createElement("div");
      fwrap.className = "chips";
      renderFileButtons(t.files, fwrap);
      div.appendChild(fwrap);
    }
    container.appendChild(div);
  });
}

async function refresh() {
  try {
    const r = await fetch("/dashboard/tasks", { headers: { "X-Dot-Omni-Nonce": NONCE } });
    const d = await r.json();
    const subs = d.subscriptions || [];
    const pill = document.getElementById("sub-pill");
    const s3p = document.getElementById("s3-pill");
    const s3b = document.getElementById("s3-body");
    const hel = document.getElementById("health");
    if (!subs.length) {
      pill.className = "pill warn"; pill.textContent = I18N[LANG].noSub;
      s3p.className = "pill warn"; s3p.textContent = "WAITING";
      s3b.textContent = I18N[LANG].subHint;
      hel.innerHTML = `<span class="pill warn">${escapeHtml(I18N[LANG].noSub)}</span>`;
    } else {
      const s = subs[0];
      const warn = s.expiring_soon;
      pill.className = "pill " + (warn ? "warn" : "ok");
      pill.textContent = warn ? `Renew soon (${s.expires_in_hours}h)` : `Connected · ${s.expires_in_hours}h left`;
      s3p.className = "pill " + (warn ? "warn" : "ok");
      s3p.textContent = warn ? `${s.expires_in_hours}h!` : `${s.expires_in_hours}h`;
      s3b.textContent = `${s.channel} · ${s.callback_host} · delivered: ${s.delivered}`;
      hel.innerHTML = `<div class="row"><span class="pill ${warn ? "warn" : "ok"}">${escapeHtml(s.channel)} · ${escapeHtml(s.callback_host)}</span><span class="pill info">Delivered: ${s.delivered}</span></div>`
        + (s.last_error ? `<p style="color:var(--err);font-size:12px">Last error: ${escapeHtml(s.last_error)}</p>` : "");
    }
    const st = d.stats || {};
    const roots = d.workspace_roots || [];
    const entries = d.workspace_entries || roots.map(r => ({ alias: r, path: r }));
    const s4p = document.getElementById("s4-pill");
    s4p.className = roots.length ? "pill ok" : "pill info";
    s4p.textContent = roots.length ? `${roots.length} RO dir` : "RO off";
    document.getElementById("s4-body").textContent = `tasks=${st.tasks_total || 0} · db=${Math.round((st.db_bytes || 0)/1024)} KB`;
    const wsEl = document.getElementById("ws-chips");
    if (wsEl) {
      wsEl.innerHTML = entries.map(e =>
        `<span class="chip" title="${escapeHtml(e.path)}">${escapeHtml(e.alias)} <a href="#" style="color:var(--err);text-decoration:none" onclick="removeWorkspaceRoot(decodeURIComponent('${encodeURIComponent(e.path)}'));return false">×</a></span>`
      ).join("");
    }

    const sel = document.getElementById("thread-select");
    const curSel = sel.value;
    const threads = d.threads || [];
    while (sel.options.length > 1) sel.remove(1);
    threads.forEach(th => {
      const opt = document.createElement("option");
      opt.value = th.thread_id;
      opt.textContent = `${th.thread_id} (${th.turns})`;
      sel.appendChild(opt);
    });
    if (curSel) sel.value = curSel;

    lastTasks = d.tasks || [];
    renderTasks();
  } catch (e) {
    document.getElementById("health").textContent = "Error: " + e.message;
  }
}

applyLang();
refresh();
setInterval(refresh, 4500);
</script>
</body>
</html>
"""

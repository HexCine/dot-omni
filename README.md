<p align="center">
  <img src="assets/preview.png" alt="dot-omni — Local MCP Gateway for ChatGPT Dots" width="100%" />
</p>

<h1 align="center">dot-omni</h1>

<p align="center">
  <strong>Ultra-lightweight local MCP &amp; OpenAI-compatible gateway for OpenAI ChatGPT Dots.</strong><br />
  Connect your personal ChatGPT Dot to Claude Desktop, Claude Code, Cursor, Windsurf, Codex, Orca, Cline, BB, OpenAI SDK, or your terminal — with <strong>$0 API credits</strong> and <strong>zero dependencies</strong>.
</p>

<p align="center">
  <a href="https://github.com/HexCine/dot-omni/releases/latest"><img src="https://img.shields.io/badge/Release-v0.4.2-f2efe9?style=flat-square" alt="Release v0.4.2" /></a>
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.11+" />
  <img src="https://img.shields.io/badge/Dependencies-0%20(stdlib)-3fb97a?style=flat-square" alt="Zero Dependencies" />
  <img src="https://img.shields.io/badge/Idle%20RAM-~2%20MB-e05a36?style=flat-square" alt="~2 MB Idle RAM" />
  <img src="https://img.shields.io/badge/OpenAI%20API%20Cost-%240-e6b44c?style=flat-square" alt="$0 API Credits" />
  <img src="https://img.shields.io/badge/Tests-22%2F22%20passing-3fb97a?style=flat-square" alt="22/22 Tests Passing" />
  <img src="https://img.shields.io/badge/License-MIT-95a0b3?style=flat-square" alt="MIT License" />
  <a href="https://glama.ai/mcp/servers/HexCine/dot-omni"><img src="https://glama.ai/mcp/servers/HexCine/dot-omni/badges/score.svg" alt="View dot-omni on Glama" /></a>
</p>

<p align="center">
  <strong>English</strong> · <a href="README.ru.md">Русская версия</a> · <a href="#1-minute-setup">Quick Start</a> · <a href="#rich-interaction-toolkit">Tools</a> · <a href="#tech-stack--languages">Tech Stack</a> · <a href="#faq">FAQ</a> · <a href="SECURITY.md">Security</a>
</p>

---

## Why `dot-omni`?

- **Official MCP Events, not browser scraping** — runs silently in the background with **no open browser tab**, no Playwright, and no Electron bloat.
- **Tiny footprint (~2 MB idle RAM)** — pure Python 3.11+ standard library + SQLite WAL, with automatic 7-day pruning of old attachment blobs.
- **Dot-only quota guardrail (`dot_only_mode: true`)** — forces `pure_reasoning` & `quota_policy: "dot_only"` by default so Dot answers inside its own conversational quota without silently draining your shared Codex / ChatGPT Work quota.
- **True native multimodality** — send screenshots (`Ctrl+V` or `--clip`), photos, PDFs (including scanned PDFs!), `.docx`, `.xlsx`, `.pptx`, `.odt`, and code directly into Dot's native MCP vision (`type: "image"`).
- **1-minute onboarding & VPN/TUN-friendly** — interactive setup wizard, built-in RU/EN Control Dashboard with live HTTPS tunnel self-test, out-of-the-box compatibility with **Fake-IP TUN VPNs** (sing-box / Clash / Nekoray) and OS system proxies, 1-command client configs (`--write`), and native OS autostart.

| Bridge approach | Idle RAM | Active RAM | Dependencies | Browser tab needed? |
|---|---:|---:|---|---|
| **dot-omni** (+ SSH tunnel) | **~2 MB** | **~18 MB** | **0** (Python 3.11+ stdlib) | No |
| Node / Electron / Playwright bridges | 250–600 MB | 400–900 MB | Node + Chromium | Often yes |
| Docker-based gateways | 500+ MB | 800+ MB | Docker Engine + VM | No |

---

## Local Control Dashboard (Built-In, Zero CDN)

Open **`http://127.0.0.1:8765/`** for a live 4-step setup checklist, one-click public URL self-test, bilingual **RU / EN** UI, multi-turn thread playground (`Ctrl+V` screenshots & drag-and-drop files), and one-click download of artifacts returned by Dot:

<p align="center">
  <img src="assets/dashboard-preview.png" alt="dot-omni Local Control Dashboard" width="100%" />
</p>

---

## 1-Minute Setup

### Step 1 — Clone & run the bootstrap wizard
```powershell
# Windows (PowerShell):
git clone https://github.com/HexCine/dot-omni.git
cd dot-omni
.\install.ps1
```
```bash
# macOS / Linux:
git clone https://github.com/HexCine/dot-omni.git
cd dot-omni
bash install.sh
```
```bash
# Or install directly via pip (0 external packages):
pip install git+https://github.com/HexCine/dot-omni.git
dot-omni setup
```
The wizard detects your OS, available tunnels (**Serveo SSH**, **Tailscale Funnel**, **Cloudflare Quick Tunnel**, or **OpenAI tunnel-client**), and installed AI clients, generates an SSH key for Serveo ($0 permanent subdomain), enables `dot_only_mode: true`, and prints your exact ChatGPT MCP URL.

### Step 2 — Start gateway + tunnel & open Dashboard
```bash
python -m dot_omni start

# Optional: keep running silently after every reboot (Windows / macOS / Linux)
python -m dot_omni autostart install
```

### Step 3 — Connect in ChatGPT & subscribe your Dot
1. Open **`http://127.0.0.1:8765/`** and click **Test URL** (Step 2) to confirm your HTTPS tunnel is live.
2. Click **Copy URL**, then go to **ChatGPT → Plugins → Add → Add custom MCP server**:
   - **Connection:** Server URL → paste `https://.../dot/mcp/<secret>`
   - **Authentication:** `None`
   - Click **Create** → **Connect**.
3. Click **Copy Boot Prompt** in the Dashboard and send it once to your Dot. Done!

### Step 4 — Optional: Let Dot Read Your Local Folders Directly (Read-Only, $0 Shared Quota)
Want Dot to inspect your notes, code, screenshots, PDFs, or Office docs **on its own** instead of asking you to paste them?
1. Open **`http://127.0.0.1:8765/`** → card **4. Workspace & DB** → paste a folder path and click **`+ Add`** (or run `python -m dot_omni workspace add ./my-project`).
2. **Only the very first time** you mount a folder: in **ChatGPT → Plugin Settings → `dot-omni`**, click **Refresh tools** so ChatGPT loads `dot_workspace_list`, `dot_workspace_read`, and `dot_workspace_search`.
3. Done! Adding or removing more folders later applies **live with zero restart and no refresh needed**. Secrets (`.env*`, keys, `config.json`, databases, executables) are always blocked.

---

## Connect Any AI Client in One Command

```bash
# Auto-write configs (creates .bak backups automatically):
python -m dot_omni connect claude-desktop --write
python -m dot_omni connect claude-code --write
python -m dot_omni connect cursor --write
python -m dot_omni connect windsurf --write
python -m dot_omni connect codex --write

# Print snippets for Orca, Cline, BB, OpenAI SDK, or all:
python -m dot_omni connect all
```

---

## Rich Interaction Toolkit

### 10 Client MCP Tools (`/mcp` & `mcp-stdio`)
| Tool | What it does |
|---|---|
| `dots_ask` | Ask Dot with optional `thread_id` (automatic multi-turn memory), `system_prompt`, `file_paths`, `attachments`, sync or async |
| `dots_second_opinion` | Structured independent review (`architecture`, `security`, `ux`, `bugs`, `strategy`, `critique`) on code, diffs, plans, or screenshots |
| `dots_batch_ask` | Dispatch up to 5 independent prompts to Dot in parallel and wait for all replies |
| `dots_reply` | Follow up on an existing `request_id` — **with new screenshots or files attached** |
| `dots_thread_history` | List active threads or inspect full chronological turns of a `thread_id` |
| `dots_get_files` | Read or save downloadable artifact files returned by Dot (`files`) to disk |
| `dots_search` | Search local Q&A history by keyword |
| `dots_status` / `dots_list` / `dots_cancel` | Inspect live progress, filter tasks by `thread_id`/`status`, or cancel pending tasks |

### Native MCP Prompts (Slash Commands) & Resources
- **Prompts:** `ask-dot`, `dot-code-review`, `dot-ui-critique`, `dot-brainstorm`
- **Resources:** `dot-omni://status`, `dot-omni://tasks/recent`, `dot-omni://threads`, `dot-omni://tasks/{request_id}`

### Dot-Side MCP Tools (`/dot/mcp/<secret>`)
- **Always available:** `dot_poll_tasks`, `dot_get_task`, `dot_get_attachment`, `dot_list_threads`, `dot_get_thread_history`, `dot_search_history`, `dot_progress`, `dot_save_artifact`, `dot_reply`.
- **Opt-in read-only local workspace** (OFF by default; mount live via Dashboard or `dot-omni workspace add ./my-project` with zero restart): `dot_workspace_list` (directory-aware + `max_depth` + `glob`), `dot_workspace_read` (paginated text up to 8 MB + native MCP vision for images + PDF/Office extraction), `dot_workspace_search` (`glob` + up to 2 MB/file) — lets Dot inspect files on its own in `pure_reasoning` ($0 shared quota), with strict path-traversal and secret-file blocking (`.env`, `*.key`, `*.pem`, credentials, databases, executables).

---

## CLI Power Features

```bash
# Send a screenshot or text straight from your OS clipboard:
python -m dot_omni ask "What is wrong in this UI?" --clip

# Pipe git diff or logs straight into a structured second opinion:
git diff | python -m dot_omni ask --opinion bugs --stdin

# Persistent multi-turn terminal chat (/attach, /clip, /new, /history, /export):
python -m dot_omni chat --thread design-sprint

# Save artifact files Dot creates, or export an entire thread to Markdown:
python -m dot_omni ask "Draft a clean CHANGELOG" --save-dir ./out
python -m dot_omni export design-sprint --out notes.md

# Full health check + live public HTTPS tunnel probe:
python -m dot_omni doctor
```

<details>
<summary><strong>Architecture, Multimodal Matrix &amp; OpenAI Python SDK Example</strong></summary>

```text
[Claude Desktop / Claude Code / Cursor / Windsurf / Codex / Orca / BB / CLI / OpenAI SDK]
          │  mcp-stdio  |  Streamable-HTTP /mcp  |  /v1/chat/completions  |  /api/messages
          ▼
    dot-omni (127.0.0.1:8765 · Python 3.11+ stdlib · SQLite WAL · ~2 MB idle)
          │  /dot/mcp/<192-bit-secret> (Official MCP Events + Native Vision Image/File Tools)
          ▼
    $0 HTTPS Tunnel (Serveo SSH / Tailscale Funnel / Cloudflare / OpenAI tunnel-client)
          ▼
    ChatGPT Dot (pure_reasoning by default · vision-ready · replies via dot_reply)
```

| File type | How `dot-omni` delivers it to ChatGPT Dot | Optional accelerator |
|---|---|---|
| `PNG`, `JPEG`, `WebP`, `GIF` | Native MCP `type: "image"` vision block (`dot_get_task` & `dot_get_attachment`) | `Pillow` auto-downscales `>1.2 MB` 4K screenshots to crisp `<=1600px` JPEG |
| `.docx`, `.xlsx`, `.pptx`, `.odt` | Pure-stdlib `zipfile` + XML text extraction + MCP `resource` | None required |
| `.pdf` | MCP `resource` blob | `PyMuPDF` (`fitz`) or `pypdf` extracts pages & renders scanned PDFs as vision images |
| Code / `.md` / `.csv` / `.json` | Direct UTF-8 text | None required |

```python
from openai import OpenAI

client = OpenAI(base_url="http://127.0.0.1:8765/v1", api_key="<api_key from ~/.dot-omni/config.json>")
resp = client.chat.completions.create(
    model="dot-reasoning",
    messages=[{"role": "user", "content": "Review this architecture in 5 bullets"}],
)
print(resp.choices[0].message.content)
```

</details>

---

## Tech Stack & Languages

Every line of `dot-omni` is intentionally kept compact (~11 modules, ~2,200 LOC) with **zero mandatory third-party packages**, so any developer can audit the entire codebase in 10 minutes before running it:

| Layer | Language / Standard | Role in `dot-omni` |
|---|---|---|
| **Core Gateway & MCP Engine** | **Python 3.11+ (stdlib only, 99.2%)** | `http.server.ThreadingHTTPServer`, `hmac`/`hashlib` (Standard Webhooks HMAC-SHA256), `ipaddress`/`ssl`/`socket` (SSRF public-IP pinning), `zipfile` + `xml.etree` (zero-dep Office parsing), `unittest` offline test suite |
| **Local Persistence** | **SQL (SQLite WAL)** | Embedded local store (`~/.dot-omni/dot_omni.sqlite3`) for tasks, multi-turn threads, subscriptions, and 7-day auto-pruned attachments |
| **Control Dashboard UI** | **HTML5, CSS3, Vanilla JavaScript** | Single-file zero-CDN local UI on `127.0.0.1` with RU/EN switch, `Ctrl+V` screenshot upload, live tunnel probe, and ephemeral CSRF nonce protection |
| **Installers & Autostart** | **PowerShell, Bash, Batch** | Cross-platform 1-command installers (`install.ps1`, `install.sh`, `Start-dot-omni.cmd`) + native OS logon services (Task Scheduler / LaunchAgent / `systemd`) |
| **Protocols & APIs** | **JSON-RPC 2.0, MCP Events, OpenAI HTTP/SSE** | Official OpenAI MCP Events (`/dot/mcp/<secret>`), Streamable-HTTP & stdio client MCP (`/mcp`, `mcp-stdio`), and OpenAI `/v1/chat/completions` |

*Optional accelerators (auto-detected if already installed, never required):* `Pillow` (auto-downscales >1.2 MB 4K screenshots to crisp `<=1600px` JPEG) and `PyMuPDF` / `pypdf` (extracts PDF pages and renders scanned PDFs as vision images).

---

## FAQ

<details>
<summary><strong>Is this browser scraping or against ToS?</strong></summary>
No. <code>dot-omni</code> does not scrape ChatGPT's web UI, inject scripts, or touch session cookies. It implements OpenAI's official <strong>MCP Events</strong> (<code>events/list</code>, <code>events/subscribe</code>, <code>events/unsubscribe</code>, Standard Webhooks HMAC-SHA256) via ChatGPT's built-in Custom MCP Server feature.
</details>

<details>
<summary><strong>Does it spend paid OpenAI API credits or my Codex / ChatGPT Work quota?</strong></summary>
No paid OpenAI API key is ever requested or called (<strong>$0 API cost</strong>). By default, <code>dot_only_mode: true</code> enforces <code>environment: "pure_reasoning"</code> and <code>quota_policy: "dot_only"</code> so Dot answers strictly inside its own conversational quota instead of launching shared-quota cloud tools.
</details>

<details>
<summary><strong>Is my local machine exposed to the public internet?</strong></summary>
No. The server refuses to bind to anything except loopback (<code>127.0.0.1</code>). When traffic arrives via a public tunnel, <strong>only</strong> <code>POST /dot/mcp/&lt;192-bit-secret&gt;</code> is accepted — all local routes (<code>/</code>, <code>/health</code>, <code>/mcp</code>, <code>/api/*</code>, <code>/v1/*</code>, <code>/dashboard/*</code>, and plain <code>/dot/mcp</code>) return <code>403 Forbidden</code>. Local workspace file tools are disabled by default (<code>workspace_roots: []</code>).
</details>

<details>
<summary><strong>How long does a ChatGPT Dot webhook subscription last?</strong></summary>
By default 7 days (configurable up to 30 days via MCP Events <code>ttlMs</code>). The Control Dashboard and <code>dot-omni doctor</code> automatically show remaining hours and warn you when &lt;24 hours remain so you can renew in 1 click.
</details>

<details>
<summary><strong>ChatGPT says "Failed to refresh tools" or public tunnel shows HTTP 502?</strong></summary>
Open <code>http://127.0.0.1:8765/</code> and click <strong>Test URL</strong> in Step 2:
<ul>
  <li>If you use <strong>Serveo</strong> and previously force-killed the terminal/process, Serveo can temporarily lock the old subdomain for 5–15 minutes (<code>remote port forwarding failed for listen port 80</code>). <code>dot-omni</code> retries automatically with polite backoff — wait until Step 2 turns green <code>OK</code>, then click <strong>Refresh tools</strong> in ChatGPT.</li>
  <li>Always stop or restart cleanly with <code>python -m dot_omni stop</code> (closes SSH cleanly so Serveo releases your subdomain immediately).</li>
  <li>For a permanent HTTPS URL that never hangs on reconnects, choose <strong>Tailscale Funnel</strong> in <code>dot-omni setup</code>.</li>
</ul>
</details>

<details>
<summary><strong>Dot still asks me to paste files or previous chats manually?</strong></summary>
Make sure (1) at least one folder is mounted in Dashboard Step 4 (or via <code>dot-omni workspace add &lt;dir&gt;</code>), (2) you clicked <strong>Refresh tools</strong> once in ChatGPT → Plugins → <code>dot-omni</code> after mounting your first folder, and (3) you sent the updated <strong>Boot Prompt</strong> from the Dashboard so Dot knows read-only <code>dot-omni</code> MCP tools use <strong>$0 shared Codex/Work quota</strong>.
</details>

---

## Security, Contributing & Tests

- **Security:** See [SECURITY.md](SECURITY.md) for the complete threat model and built-in defenses.
- **Changelog & Contributing:** See [CHANGELOG.md](CHANGELOG.md) and [CONTRIBUTING.md](CONTRIBUTING.md).
- **Run the offline test suite (0 dependencies):**
  ```bash
  python -B -X utf8 -m unittest discover -s tests -v
  ```

## License

MIT — see [LICENSE](LICENSE). Built by [HexCine](https://github.com/HexCine). Independent open-source project, not affiliated with OpenAI.

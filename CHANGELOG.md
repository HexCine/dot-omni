# Changelog

All notable changes to `dot-omni` are documented here.

## [0.4.2] - 2027-01-02

### Added & Improved
- **Self-Service Multimodal Workspace Reading:** `dot_workspace_read` now returns native MCP vision images (`PNG`, `JPEG`, `WebP`, `GIF`), extracted text (and scanned-page vision previews) from `PDF`, and pure-stdlib extracted text from Office documents (`.docx`, `.xlsx`, `.pptx`, `.odt`) — plus paginated streaming reads for text/markdown/code files up to 8 MB (`has_more`) and 2 MB text search — while keeping secrets, `.env*`, keys, executables, archives, and databases strictly blocked.
- **Directory-Aware Navigation & Globs:** `dot_workspace_list` now lists subdirectories (`type: "dir"`) alongside files with `max_depth` and `glob` wildcard filtering, and `dot_workspace_search` supports `glob` filtering.
- **Thread Discovery for Dot (`dot_list_threads`):** Dot can now list recent local conversation threads itself before reading them with `dot_get_thread_history` or searching with `dot_search_history`.
- **Proactive Self-Service Guidance:** Updated `DOT_ONLY_INSTRUCTION`, outbound webhook hints (advertising mounted read-only root aliases), and Dashboard Boot Prompts so Dot knows local read-only `dot-omni` MCP tools consume **$0 shared Work/Codex quota** and proactively uses them before asking the user to manually paste files or chat history.
- **Live Workspace Mounting (No Restart):** Added `/dashboard/workspace` (CSRF nonce-protected) and `/api/workspace` (Bearer-protected) plus inline folder chips & `+ Add` controls in the Local Control Dashboard and live-sync in `dot-omni workspace add|remove`.

## [0.4.1] - 2026-12-26

### Fixed & Hardened
- **Fake-IP TUN & OS System Proxy compatibility:** Outbound webhook delivery and public tunnel self-tests now work out of the box with Fake-IP TUN VPN adapters (`198.18.0.0/15` on verified public TLS domains, e.g. sing-box, Clash, Mihomo, Nekoray, Shadowrocket) and Windows/macOS OS system HTTPS proxies (`urllib.request.getproxies()`), while keeping raw IP literals and all LAN/loopback/metadata SSRF ranges strictly blocked.
- **MCP Streamable-HTTP & JSON-RPC 2.0 compliance:** `GET /mcp` now returns `405 Method Not Allowed` (`Allow: POST, DELETE, OPTIONS`) per the MCP 2025-03-26 specification; `/mcp` and `/dot/mcp` now support JSON-RPC 2.0 batch arrays; malformed non-integer tool arguments degrade gracefully.
- **Clean multi-turn thread history:** `tasks.prompt` in SQLite now stores the clean user message without recursively nesting `[Previous turns...]` headers across turns.
- **Cross-platform zero-`pip` resilience & UTF-8 stdio:** Generated MCP client configs and OS autostart units (Windows `.cmd`, XML-escaped macOS `.plist`, space-quoted Linux `systemd`) automatically inject `PYTHONPATH` and `PYTHONUTF8=1`, and `mcp-stdio` forces UTF-8 pipes on Windows so Cyrillic/CJK/emoji never corrupt.
- **Defense-in-depth security:** Bounded `.docx`/`.xlsx`/`.pptx`/`.odt` XML decompression (`<=16 MB` per entry, `<=32 MB` total) against zip bombs; restricted `/dashboard/selftest` to `/dot/mcp/<secret>` via no-redirect `https_post`; enforced `0700`/`0600` permissions on `~/.dot-omni` secrets on Linux & macOS; enforced LF line endings for `install.sh` via `.gitattributes`.
- **Expanded offline QA suite:** 21 unit, cross-platform, concurrency-stress, and adversarial tests passing with zero warnings.

## [0.4.0] - 2026-12-26

### Added
- **10 Client MCP Tools (`/mcp` & `mcp-stdio`):** `dots_ask` (with automatic multi-turn `thread_id` history), `dots_second_opinion`, `dots_batch_ask`, `dots_reply` (with follow-up attachments), `dots_thread_history`, `dots_get_files`, `dots_search`, `dots_status`, `dots_list`, `dots_cancel`.
- **Native MCP Prompts & Resources:** Slash-command prompts (`ask-dot`, `dot-code-review`, `dot-ui-critique`, `dot-brainstorm`) and live JSON resources (`dot-omni://status`, `dot-omni://tasks/recent`, `dot-omni://threads`, `dot-omni://tasks/{request_id}`).
- **Richer Dot-Side Tools:** `dot_get_thread_history`, `dot_search_history`, `dot_save_artifact`, plus opt-in read-only local workspace tools (`dot_workspace_list`, `dot_workspace_read`, `dot_workspace_search`) guarded by `WorkspaceSandbox` (disabled by default).
- **Bilingual RU/EN Visual Control Dashboard (`http://127.0.0.1:8765/`):** 4-step setup checklist, live public HTTPS tunnel self-test button (`/dashboard/selftest`), multi-turn thread playground, quick presets, task cancellation, and 1-click artifact downloads.
- **1-Minute Setup & CLI Power Tools:** `install.ps1`, `install.sh`, `dot-omni start`, `dot-omni ask --clip` (OS clipboard screenshots/text), `--stdin`, `--opinion`, `--save-dir`, interactive `dot-omni chat`, `dot-omni export`, `dot-omni workspace`, and `--write` auto-config for Claude Desktop, Claude Code, Cursor, Windsurf, and Codex.
- **MCP Ecosystem Manifests:** `server.json`, `glama.json`, `smithery.yaml`, plus `CONTRIBUTING.md`, `CHANGELOG.md`, and issue templates.

## [0.3.0] - 2026-12-25

### Added
- Interactive setup wizard (`dot-omni setup`) supporting Serveo SSH, Tailscale Funnel, Cloudflare Quick Tunnel, and OpenAI `tunnel-client`.
- Cross-platform OS logon autostart (`dot-omni autostart install|uninstall|status`).
- Automatic 7-day pruning of old binary attachment blobs while retaining text history.
- Bilingual `README.md` / `README.ru.md` and `SECURITY.md`.

## [0.2.0] - 2026-12-25

### Added
- Initial zero-dependency Python 3.11+ unified gateway (`/dot/mcp/<secret>`, `/mcp`, `mcp-stdio`, `/v1/chat/completions`, `/api/*`, Dashboard).
- Official OpenAI MCP Events (Standard Webhooks HMAC-SHA256) with SSRF public-IP pinning and loopback-only tunnel isolation.
- Native multimodal MCP `image` vision delivery, pure-stdlib `.docx`/`.xlsx`/`.pptx`/`.odt` text extraction, and optional Pillow / PyMuPDF PDF + scanned-PDF support.
- Default `dot_only_mode: true` (`pure_reasoning`) guardrail.

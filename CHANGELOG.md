# Changelog

All notable changes to `dot-omni` are documented here.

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

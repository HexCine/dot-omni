# Security Policy

## Threat Model & Built-in Defenses

`dot-omni` is designed for personal local-first deployment with strict boundaries between your loopback machine and any public HTTPS tunnel:

1. **Loopback-only listener:** `dot-omni serve` and `dot-omni up` refuse to bind to non-loopback interfaces (`0.0.0.0`, LAN IPs). Only `127.0.0.1`, `localhost`, and `::1` are allowed.
2. **Public tunnel path isolation:** When a request arrives through a reverse proxy or public tunnel (`CF-Connecting-IP`, `X-Forwarded-For`, `X-Forwarded-Host`, or non-loopback `Host`), **only** `POST /dot/mcp/<dot_secret_path>` (using a 192-bit random URL-safe secret generated per install) and `GET /.well-known/*` (`404`) are accessible. Local routes (`/`, `/health`, `/mcp`, `/api/*`, `/v1/*`, `/dashboard/*`, and plain `/dot/mcp`) return `403 Forbidden`.
3. **Standard Webhooks HMAC-SHA256 & SSRF protection:** Outbound event verification and delivery sign every body with `v1,<hmac-sha256>` (`webhook-id`, `webhook-timestamp`, `webhook-signature`), reject non-HTTPS or credentialed callback URLs, and pin direct HTTPS connections strictly to global public IP addresses (blocking `127.0.0.0/8`, RFC1918 private ranges, link-local, and loopback IPv6).
4. **Loopback Dashboard CSRF defense:** `/dashboard/*` routes require an ephemeral per-process `X-Dot-Omni-Nonce` header and validate that any `Origin` header matches `http://127.0.0.1` / `http://localhost`. The persistent `api_key` is never embedded in HTML.
5. **Opt-in read-only workspace sandbox:** Local filesystem tools (`dot_workspace_list`, `dot_workspace_read`, `dot_workspace_search`) are **disabled by default** (`workspace_roots: []`). When explicitly enabled for specific folders (via CLI or CSRF-protected Dashboard), `WorkspaceSandbox` enforces `Path.resolve().is_relative_to(root)` containment (blocking `..` and escaping symlinks), read-only access, size limits (8 MB paginated text / 8 MB images / 12 MB PDF & Office docs), and a built-in denylist blocking `.env*`, `*.pem`, `*.key`, `*secret*`, `*credential*`, SSH keys, `config.json`, `dot.json`, databases (`.sqlite*`, `.db`), archives, and executables.
6. **Zip/XML decompression bounds:** Pure-stdlib Office extraction (`.docx`, `.xlsx`, `.pptx`, `.odt`) enforces strict uncompressed entry (`<= 16 MB`) and cumulative (`<= 32 MB`) size caps before reading ZIP members into memory.
7. **POSIX secret file permissions (`0700` / `0600`):** On Linux and macOS, `~/.dot-omni/` is restricted to `0700` and `config.json`, `dot.json`, and `dot_omni.sqlite3` are restricted to `0600` so other local OS users cannot read tokens or webhook secrets.
8. **Secrets stay out of git:** Runtime keys, `dot_secret_path`, and SQLite state live exclusively under `~/.dot-omni/` (outside the repository).

## Reporting a Vulnerability

Please do not open a public issue for security vulnerabilities. Report privately to the repository maintainer with reproduction steps and affected version.

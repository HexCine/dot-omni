"""Unified HTTP server for dot-omni (Python stdlib ThreadingHTTPServer, loopback-only):
  - POST /dot/mcp/<secret>    : Official OpenAI MCP Events + Tools server for ChatGPT Dot
  - POST /mcp                 : Streamable-HTTP MCP server (Tools, Prompts, Resources) for local AI clients
  - POST /v1/chat/completions : OpenAI-compatible chat gateway (sync & SSE, multimodal image_url)
  - GET  /v1/models           : OpenAI-compatible model list
  - GET/POST /api/*           : Native BB dot-launcher / CLI / automation API
  - GET  /                    : Local Control Dashboard & Visual Setup Checklist
  - GET  /health              : Health, subscription TTL, and DB stats
"""
from __future__ import annotations

import hmac
import json
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from . import __version__
from .attachments import attachment_to_mcp_content, normalize_attachments
from .dashboard import render_dashboard
from .mcp_events import (
    CallbackError,
    DEFAULT_CHANNEL,
    DOT_ONLY_INSTRUCTION,
    EventsBroker,
    EventsError,
    METHODS as EVENT_METHODS,
    https_post,
)
from .store import Store
from .workspace import WorkspaceSandbox

MAX_HTTP_BODY = 24 * 1024 * 1024

DOT_MODELS = [
    {"id": "dot-auto", "environment": "auto", "owned_by": "chatgpt-dot"},
    {"id": "dot-cloud", "environment": "cloud_computer", "owned_by": "chatgpt-dot"},
    {"id": "dot-browser", "environment": "cloud_browser", "owned_by": "chatgpt-dot"},
    {"id": "dot-local", "environment": "local", "owned_by": "chatgpt-dot"},
    {"id": "dot-reasoning", "environment": "pure_reasoning", "owned_by": "chatgpt-dot"},
]
MODEL_TO_ENV = {m["id"]: m["environment"] for m in DOT_MODELS}

OPINION_FOCUS_PROMPTS = {
    "architecture": "Review the architecture, coupling, failure modes, and simpler alternatives.",
    "security": "Audit security boundaries, auth/CSRF/SSRF/injection risks, and secret handling.",
    "ux": "Critique UX clarity, onboarding friction, visual hierarchy, and edge cases.",
    "bugs": "Hunt for subtle logic bugs, race conditions, state corruption, and missing error handling.",
    "strategy": "Challenge assumptions, point out blind spots, and suggest higher-leverage moves.",
    "critique": "Give a candid, high-signal independent critique: top flaws, blind spots, and concrete fixes.",
}

# Tools exposed TO ChatGPT Dot on /dot/mcp
DOT_SIDE_BASE_TOOLS = [
    {
        "name": "dot_poll_tasks",
        "description": "Return pending tasks waiting for ChatGPT Dot (useful on startup or manual check).",
        "inputSchema": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 20}},
            "additionalProperties": False,
        },
    },
    {
        "name": "dot_get_task",
        "description": "Read the full prompt, environment hint, attachment metadata (and inline images), and history for a specific request_id.",
        "inputSchema": {
            "type": "object",
            "properties": {"request_id": {"type": "string"}},
            "required": ["request_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "dot_get_attachment",
        "description": "Retrieve an attached image (as native MCP vision image), text/code file, Office document text, or PDF content for a request_id.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "request_id": {"type": "string"},
                "attachment_id": {"type": "string"},
            },
            "required": ["request_id", "attachment_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "dot_list_threads",
        "description": "List recent conversation threads stored locally in dot-omni (thread_id, turn count, last prompt) so you can inspect past chats yourself via dot_get_thread_history.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "minimum": 1, "maximum": 50},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "dot_get_thread_history",
        "description": "Fetch previous turns in the same thread_id so you can keep full continuity across multi-turn conversations.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "thread_id": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 30},
            },
            "required": ["thread_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "dot_search_history",
        "description": "Search past tasks and replies stored in dot-omni's local SQLite history by keyword.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 25},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "dot_progress",
        "description": "Send a live progress update or milestone message back to the waiting local client.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "request_id": {"type": "string"},
                "message": {"type": "string"},
                "status": {"type": "string"},
            },
            "required": ["request_id", "message"],
            "additionalProperties": False,
        },
    },
    {
        "name": "dot_save_artifact",
        "description": "Attach a downloadable text/code/markdown artifact file to request_id (shown in Dashboard and retrievable via CLI/MCP).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "request_id": {"type": "string"},
                "name": {"type": "string"},
                "content": {"type": "string"},
                "mime_type": {"type": "string"},
            },
            "required": ["request_id", "name", "content"],
            "additionalProperties": False,
        },
    },
    {
        "name": "dot_reply",
        "description": "Deliver the final answer (and optional text/code files) for request_id back to the owner's client.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "request_id": {"type": "string"},
                "reply": {"type": "string"},
                "files": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "content": {"type": "string"},
                            "mime_type": {"type": "string"},
                        },
                        "required": ["name", "content"],
                    },
                },
            },
            "required": ["request_id", "reply"],
            "additionalProperties": False,
        },
    },
]

# Opt-in read-only workspace tools exposed to Dot ONLY when workspace_roots is explicitly configured
DOT_WORKSPACE_TOOLS = [
    {
        "name": "dot_workspace_list",
        "description": "List subdirectories and files inside the owner's explicitly mounted read-only workspace folders (secrets and executables are hidden). Use this before asking the user to send files.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "subpath": {"type": "string", "description": "Optional relative subdirectory or root alias (e.g. 'tg-vault/playbooks')."},
                "max_entries": {"type": "integer", "minimum": 1, "maximum": 200},
                "max_depth": {"type": "integer", "minimum": 1, "maximum": 8, "description": "Directory traversal depth (default 2, or 6 when glob is set)."},
                "glob": {"type": "string", "description": "Optional case-insensitive filename/path wildcard (e.g. '*.md', '*vault*')."},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "dot_workspace_read",
        "description": "Read a file inside a mounted read-only workspace folder: numbered lines for text/code/markdown (up to 8 MB paginated), native vision image for PNG/JPEG/WebP/GIF, or extracted text for PDF/DOCX/XLSX/PPTX/ODT.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Relative file path returned by dot_workspace_list or dot_workspace_search."},
                "start_line": {"type": "integer", "minimum": 1},
                "end_line": {"type": "integer", "minimum": 1},
            },
            "required": ["path"],
            "additionalProperties": False,
        },
    },
    {
        "name": "dot_workspace_search",
        "description": "Search text across files (up to 2 MB each) in explicitly mounted read-only workspace directories.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "subpath": {"type": "string"},
                "glob": {"type": "string", "description": "Optional filename/path wildcard filter (e.g. '*.md', '*.py')."},
                "max_matches": {"type": "integer", "minimum": 1, "maximum": 60},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
]

# Backward-compatible alias
DOT_SIDE_TOOLS = DOT_SIDE_BASE_TOOLS

# Tools exposed TO local AI agents (BB, Orca, Antigravity, Claude Code, Claude Desktop, Cursor, Windsurf, Cline) on /mcp
CLIENT_SIDE_TOOLS = [
    {
        "name": "dots_ask",
        "description": (
            "Send a task, question, screenshot, or document to the owner's personal ChatGPT Dot ($0 API credits). "
            "Pass thread_id to keep multi-turn memory automatically. Set wait=false to dispatch asynchronously."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "description": "Full instruction or question for ChatGPT Dot."},
                "thread_id": {"type": "string", "description": "Optional thread name for stateful multi-turn memory."},
                "include_history": {"type": "boolean", "description": "Include recent turns from thread_id automatically (default true)."},
                "system_prompt": {"type": "string", "description": "Optional framing/persona prepended to this request."},
                "file_paths": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional local file paths (images, screenshots, PDF, DOCX, XLSX, PPTX, CSV, code) to attach.",
                },
                "attachments": {
                    "type": "array",
                    "description": "Optional base64 attachments ({name, mime_type, data_base64}).",
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "mime_type": {"type": "string"},
                            "data_base64": {"type": "string"},
                        },
                        "required": ["name", "data_base64"],
                    },
                },
                "environment": {
                    "type": "string",
                    "enum": ["auto", "cloud_computer", "cloud_browser", "local", "pure_reasoning"],
                },
                "wait": {"type": "boolean", "description": "Wait for final reply (default true)."},
                "timeout_seconds": {"type": "integer", "minimum": 5, "maximum": 900},
                "channel": {"type": "string"},
            },
            "required": ["prompt"],
            "additionalProperties": False,
        },
    },
    {
        "name": "dots_second_opinion",
        "description": (
            "Ask ChatGPT Dot for an independent, structured second opinion (architecture, security, UX, bugs, strategy, or critique) "
            "on a proposal, code snippet, diff, or screenshot."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "topic": {"type": "string", "description": "Short title or question being reviewed."},
                "proposal": {"type": "string", "description": "Code, diff, plan, or design to critique."},
                "focus": {
                    "type": "string",
                    "enum": ["architecture", "security", "ux", "bugs", "strategy", "critique"],
                    "description": "Review lens (default: critique).",
                },
                "file_paths": {"type": "array", "items": {"type": "string"}},
                "attachments": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "mime_type": {"type": "string"},
                            "data_base64": {"type": "string"},
                        },
                        "required": ["name", "data_base64"],
                    },
                },
                "thread_id": {"type": "string"},
                "wait": {"type": "boolean"},
                "timeout_seconds": {"type": "integer", "minimum": 5, "maximum": 900},
            },
            "required": ["topic", "proposal"],
            "additionalProperties": False,
        },
    },
    {
        "name": "dots_batch_ask",
        "description": "Dispatch up to 5 independent prompts to ChatGPT Dot in parallel and optionally wait for all replies.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "items": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 5,
                    "items": {
                        "type": "object",
                        "properties": {
                            "label": {"type": "string"},
                            "prompt": {"type": "string"},
                            "thread_id": {"type": "string"},
                            "file_paths": {"type": "array", "items": {"type": "string"}},
                        },
                        "required": ["prompt"],
                    },
                },
                "wait": {"type": "boolean", "description": "Wait for all replies (default true)."},
                "timeout_seconds": {"type": "integer", "minimum": 10, "maximum": 900},
                "channel": {"type": "string"},
            },
            "required": ["items"],
            "additionalProperties": False,
        },
    },
    {
        "name": "dots_status",
        "description": "Check progress, status updates, and final reply/files for a Dot request_id.",
        "inputSchema": {
            "type": "object",
            "properties": {"request_id": {"type": "string"}},
            "required": ["request_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "dots_reply",
        "description": "Send follow-up steering, answer a question, or attach new files/screenshots on an existing Dot request_id.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "request_id": {"type": "string"},
                "message": {"type": "string"},
                "file_paths": {"type": "array", "items": {"type": "string"}},
                "attachments": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "mime_type": {"type": "string"},
                            "data_base64": {"type": "string"},
                        },
                        "required": ["name", "data_base64"],
                    },
                },
                "wait": {"type": "boolean"},
                "timeout_seconds": {"type": "integer", "minimum": 5, "maximum": 900},
            },
            "required": ["request_id", "message"],
            "additionalProperties": False,
        },
    },
    {
        "name": "dots_thread_history",
        "description": "Retrieve chronological multi-turn history for a thread_id, or list all active threads if thread_id is omitted.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "thread_id": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "dots_get_files",
        "description": "Return artifact files created by Dot for a request_id (and optionally save them into a local directory).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "request_id": {"type": "string"},
                "save_dir": {"type": "string", "description": "Optional local directory path to write the files into."},
            },
            "required": ["request_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "dots_search",
        "description": "Search past Dot prompts and replies stored locally in dot-omni.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "dots_cancel",
        "description": "Cancel a pending Dot task locally.",
        "inputSchema": {
            "type": "object",
            "properties": {"request_id": {"type": "string"}},
            "required": ["request_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "dots_list",
        "description": "List recent ChatGPT Dot tasks (optionally filtered by thread_id or status) and active webhook subscriptions.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "minimum": 1, "maximum": 50},
                "thread_id": {"type": "string"},
                "status": {"type": "string", "enum": ["pending", "replied", "cancelled"]},
            },
            "additionalProperties": False,
        },
    },
]

# Native MCP Prompts (slash-commands in Claude Desktop, Cursor, Windsurf, etc.)
CLIENT_SIDE_PROMPTS = [
    {
        "name": "ask-dot",
        "description": "Ask your personal ChatGPT Dot a question (optionally with thread memory).",
        "arguments": [
            {"name": "question", "description": "Question or task for ChatGPT Dot", "required": True},
            {"name": "thread_id", "description": "Optional conversation thread ID", "required": False},
        ],
    },
    {
        "name": "dot-code-review",
        "description": "Request an independent security, bugs, and architecture review from ChatGPT Dot.",
        "arguments": [
            {"name": "target", "description": "File path, diff, or topic to review", "required": True},
            {"name": "focus", "description": "Focus lens: architecture, security, bugs, or critique", "required": False},
        ],
    },
    {
        "name": "dot-ui-critique",
        "description": "Send a UI screenshot to ChatGPT Dot for an honest design and UX critique.",
        "arguments": [
            {"name": "screenshot_path", "description": "Local path to a PNG/JPEG screenshot", "required": True},
            {"name": "goal", "description": "What this screen should achieve", "required": False},
        ],
    },
    {
        "name": "dot-brainstorm",
        "description": "Ask ChatGPT Dot for 3 unconventional alternatives and blind-spot checks.",
        "arguments": [
            {"name": "problem", "description": "Problem or design decision to brainstorm", "required": True},
        ],
    },
]

CLIENT_SIDE_RESOURCES = [
    {
        "uri": "dot-omni://status",
        "name": "Gateway Status & Subscriptions",
        "description": "Live dot-omni health, Dot-only mode, active subscriptions, and SQLite stats.",
        "mimeType": "application/json",
    },
    {
        "uri": "dot-omni://tasks/recent",
        "name": "Recent Dot Tasks",
        "description": "Most recent 20 tasks and replies handled by ChatGPT Dot.",
        "mimeType": "application/json",
    },
    {
        "uri": "dot-omni://threads",
        "name": "Conversation Threads",
        "description": "Active multi-turn conversation threads with ChatGPT Dot.",
        "mimeType": "application/json",
    },
]

CLIENT_SIDE_RESOURCE_TEMPLATES = [
    {
        "uriTemplate": "dot-omni://tasks/{request_id}",
        "name": "Specific Dot Task",
        "description": "Full prompt, progress updates, attachments, reply, and returned files for a request_id.",
        "mimeType": "application/json",
    },
]


def _safe_int(val, default: int, lo: int, hi: int) -> int:
    try:
        n = int(val) if val is not None and not isinstance(val, bool) else default
    except (ValueError, TypeError):
        n = default
    return max(lo, min(hi, n))


def probe_public_tunnel(public_url: str, timeout: float = 8.0) -> dict:
    """Send an SSRF-pinned, no-redirect MCP `initialize` probe to the configured public HTTPS tunnel URL."""
    url = (public_url or "").strip()
    if not url or "<" in url or not url.startswith("https://"):
        return {"ok": False, "url": url, "error": "No public HTTPS tunnel URL configured in config.json"}
    started = time.monotonic()
    payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}).encode("utf-8")
    headers = {"Content-Type": "application/json", "User-Agent": f"dot-omni-selftest/{__version__}"}
    try:
        status, raw_bytes = https_post(url, payload, headers, timeout=max(2, int(timeout)))
        elapsed_ms = int((time.monotonic() - started) * 1000)
        raw = raw_bytes.decode("utf-8", "replace")
        parsed = json.loads(raw) if raw and status == 200 else {}
        srv = ((parsed.get("result") or {}).get("serverInfo") or {}) if isinstance(parsed, dict) else {}
        ok = status == 200 and srv.get("name") == "dot-omni"
        return {
            "ok": ok,
            "status": status,
            "latency_ms": elapsed_ms,
            "url": url,
            "server_version": srv.get("version"),
            "error": None if ok else (f"HTTP {status}: {raw[:180]}" if status != 200 else f"Unexpected MCP response: {raw[:180]}"),
        }
    except CallbackError as exc:
        return {
            "ok": False,
            "status": None,
            "latency_ms": int((time.monotonic() - started) * 1000),
            "url": url,
            "error": f"Connection failed ({exc.reason})",
        }
    except ValueError as exc:
        return {
            "ok": False,
            "status": None,
            "latency_ms": int((time.monotonic() - started) * 1000),
            "url": url,
            "error": str(exc),
        }


class GatewayApp:
    def __init__(
        self,
        store: Store,
        broker: EventsBroker,
        api_key: str,
        *,
        allow_unauth_client_mcp: bool = True,
        dot_only_mode: bool = True,
        dot_secret_path: str = "",
        allow_plain_dot_mcp: bool = True,
        public_base_url: str = "",
        tunnel_mode: str = "",
        workspace_roots: list[str] | None = None,
        config_file: Path | None = None,
        on_shutdown=None,
    ):
        self.store = store
        self.broker = broker
        self.api_key = api_key
        self.allow_unauth_client_mcp = allow_unauth_client_mcp
        self.dot_only_mode = dot_only_mode
        self.dot_secret_path = dot_secret_path.strip("/")
        self.allow_plain_dot_mcp = allow_plain_dot_mcp
        self.public_base_url = public_base_url.rstrip("/")
        self.tunnel_mode = tunnel_mode
        self.config_file = config_file
        self.on_shutdown = on_shutdown
        self._workspace_lock = threading.Lock()
        self.workspace = WorkspaceSandbox(workspace_roots)
        self.dashboard_nonce = secrets.token_urlsafe(24)
        self._waiters: dict[str, set[threading.Event]] = {}
        self._waiters_lock = threading.Lock()

    def workspace_root_entries(self) -> list[dict]:
        with self._workspace_lock:
            return [{"alias": a, "path": str(p)} for a, p in self.workspace.roots]

    def _persist_workspace_roots(self, paths: list[str]) -> None:
        if not self.config_file or not self.config_file.is_file():
            return
        try:
            cfg = json.loads(self.config_file.read_text(encoding="utf-8-sig"))
            cfg["workspace_roots"] = paths
            self.config_file.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        except Exception:
            pass

    def add_workspace_root(self, raw_path: str) -> list[dict]:
        cleaned = (raw_path or "").strip()
        if not cleaned:
            raise ValueError("Directory path is required")
        target = Path(cleaned).expanduser().resolve()
        if not target.is_dir():
            raise ValueError(f"Directory does not exist: {cleaned}")
        with self._workspace_lock:
            paths = [str(p) for _, p in self.workspace.roots]
            if str(target) not in paths:
                paths.append(str(target))
            self.workspace = WorkspaceSandbox(paths)
            self._persist_workspace_roots([str(p) for _, p in self.workspace.roots])
            return [{"alias": a, "path": str(p)} for a, p in self.workspace.roots]

    def remove_workspace_root(self, path_or_alias: str) -> list[dict]:
        needle = (path_or_alias or "").strip()
        if not needle:
            raise ValueError("Path or alias is required")
        resolved_needle = ""
        try:
            resolved_needle = str(Path(needle).expanduser().resolve())
        except Exception:
            pass
        with self._workspace_lock:
            kept = [
                str(p)
                for a, p in self.workspace.roots
                if a != needle and str(p) != needle and (not resolved_needle or str(p) != resolved_needle)
            ]
            self.workspace = WorkspaceSandbox(kept)
            self._persist_workspace_roots([str(p) for _, p in self.workspace.roots])
            return [{"alias": a, "path": str(p)} for a, p in self.workspace.roots]

    @property
    def public_dot_mcp_url(self) -> str:
        if self.public_base_url and self.dot_secret_path:
            return f"{self.public_base_url}/dot/mcp/{self.dot_secret_path}"
        return ""

    def matches_dot_mcp_path(self, path: str, *, is_proxied: bool = False) -> bool:
        clean = path.rstrip("/")
        if self.dot_secret_path:
            expected = f"/dot/mcp/{self.dot_secret_path}"
            if hmac.compare_digest(clean.encode("utf-8"), expected.encode("utf-8")):
                return True
        if self.allow_plain_dot_mcp and not is_proxied and clean == "/dot/mcp":
            return True
        return False

    def _notify_waiter(self, request_id: str) -> None:
        with self._waiters_lock:
            evs = list(self._waiters.get(request_id) or ())
        for ev in evs:
            ev.set()

    def wait_for_reply(self, request_id: str, timeout: float = 300.0) -> dict | None:
        deadline = time.monotonic() + timeout
        ev = threading.Event()
        with self._waiters_lock:
            self._waiters.setdefault(request_id, set()).add(ev)
        try:
            while time.monotonic() < deadline:
                task = self.store.get_task(request_id)
                if not task or task["reply_status"] in ("replied", "cancelled"):
                    return task
                remaining = max(0.05, min(1.5, deadline - time.monotonic()))
                ev.wait(remaining)
                ev.clear()
            return self.store.get_task(request_id)
        finally:
            with self._waiters_lock:
                bucket = self._waiters.get(request_id)
                if bucket is not None:
                    bucket.discard(ev)
                    if not bucket:
                        self._waiters.pop(request_id, None)

    @staticmethod
    def _strip_history_header(text: str) -> str:
        s = (text or "").strip().replace("\r\n", "\n")
        marker = "[Previous turns in thread '"
        if s.startswith(marker):
            parts = s.split("\n\n", 1)
            if len(parts) == 2:
                return parts[1].strip()
        return s

    def _compose_thread_prompt(self, prompt: str, thread_id: str, include_history: bool, system_prompt: str = "") -> tuple[str, str]:
        """Return (stored_clean_prompt, dispatched_prompt_with_thread_context)."""
        clean_parts: list[str] = []
        if system_prompt.strip():
            clean_parts.append(f"[Instructions]\n{system_prompt.strip()}")
        clean_parts.append(prompt.strip())
        stored_prompt = "\n\n".join(clean_parts)

        dispatch_parts: list[str] = []
        if system_prompt.strip():
            dispatch_parts.append(f"[Instructions]\n{system_prompt.strip()}")
        if thread_id and include_history:
            prior = [t for t in self.store.get_thread_history(thread_id, limit=6) if t.get("reply_status") == "replied"]
            if prior:
                lines = [f"[Previous turns in thread '{thread_id}']"]
                for turn in prior[-5:]:
                    p_snip = self._strip_history_header(turn.get("prompt") or "")
                    r_snip = (turn.get("reply") or "").strip().replace("\r\n", "\n")
                    lines.append(f"User: {p_snip[:500]}")
                    lines.append(f"Dot: {r_snip[:800]}")
                dispatch_parts.append("\n".join(lines))
        dispatch_parts.append(prompt.strip())
        return stored_prompt, "\n\n".join(dispatch_parts)

    def submit_and_dispatch(
        self,
        prompt: str,
        *,
        channel: str = DEFAULT_CHANNEL,
        subscription_id: str | None = None,
        thread_id: str = "",
        include_history: bool = False,
        system_prompt: str = "",
        idempotency_key: str | None = None,
        source: str = "cli",
        environment: str = "",
        model_hint: str = "",
        effort_hint: str = "",
        attachments: list[dict] | None = None,
    ) -> dict:
        stored_prompt, dispatch_prompt = self._compose_thread_prompt(prompt, thread_id, include_history, system_prompt)
        eff_env = "pure_reasoning" if self.dot_only_mode else (environment or "auto")
        task, created = self.store.create_task(
            stored_prompt,
            channel=channel,
            subscription_id=subscription_id,
            thread_id=thread_id,
            idempotency_key=idempotency_key,
            source=source,
            environment=eff_env,
            model_hint=model_hint,
            effort_hint=effort_hint,
            attachments=attachments,
        )
        if created:
            threading.Thread(
                target=self.broker.dispatch_task,
                args=(task,),
                kwargs={
                    "kind": "task",
                    "dispatch_prompt": dispatch_prompt,
                    "subscription_id": subscription_id,
                    "workspace_aliases": self.workspace.aliases,
                },
                daemon=True,
            ).start()
        return task

    def check_bearer(self, header: str | None) -> bool:
        if not self.api_key:
            return True
        if not header or not header.startswith("Bearer "):
            return False
        supplied = header[7:].strip()
        return hmac.compare_digest(supplied.encode("utf-8"), self.api_key.encode("utf-8"))

    # -- /dot/mcp (ChatGPT Dot side) -----------------------------------------
    def _dot_tools_list(self) -> list[dict]:
        return DOT_SIDE_BASE_TOOLS + (DOT_WORKSPACE_TOOLS if self.workspace.enabled else [])

    def handle_dot_mcp(self, body: dict) -> tuple[int, dict | None]:
        req_id = body.get("id")
        method = body.get("method")
        params = body.get("params") or {}
        if isinstance(method, str) and method.startswith("notifications/"):
            return 202, None
        if method == "initialize":
            return 200, {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": params.get("protocolVersion", "2025-03-26"),
                    "capabilities": {"tools": {"listChanged": False}, "events": {}},
                    "serverInfo": {"name": "dot-omni", "version": __version__},
                },
            }
        if method == "ping":
            return 200, {"jsonrpc": "2.0", "id": req_id, "result": {}}
        if method == "resources/list":
            return 200, {"jsonrpc": "2.0", "id": req_id, "result": {"resources": []}}
        if method == "prompts/list":
            return 200, {"jsonrpc": "2.0", "id": req_id, "result": {"prompts": []}}
        if method in EVENT_METHODS:
            try:
                res = self.broker.handle(method, params, params.get("_meta") if isinstance(params, dict) else None)
                return 200, {"jsonrpc": "2.0", "id": req_id, "result": res}
            except EventsError as exc:
                err = {"code": exc.code, "message": str(exc)}
                if exc.data is not None:
                    err["data"] = exc.data
                return 200, {"jsonrpc": "2.0", "id": req_id, "error": err}
        if method == "tools/list":
            return 200, {"jsonrpc": "2.0", "id": req_id, "result": {"tools": self._dot_tools_list()}}
        if method == "tools/call":
            if not isinstance(params, dict):
                return 200, {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": "params must be an object"}}
            name = params.get("name")
            raw_args = params.get("arguments")
            args = raw_args if isinstance(raw_args, dict) else {}
            return 200, {"jsonrpc": "2.0", "id": req_id, "result": self._call_dot_tool(name, args)}
        return 200, {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}

    def _call_dot_tool(self, name: str, args: dict) -> dict:
        if name == "dot_poll_tasks":
            limit = _safe_int(args.get("limit"), 10, 1, 20)
            tasks = self.store.list_tasks(status="pending", limit=limit)
            return self._mcp_json({"pending": tasks})
        if name == "dot_get_task":
            rid = str(args.get("request_id") or "")
            task = self.store.get_task(rid)
            if not task:
                return self._mcp_json({"error": "Task not found"}, is_error=True)
            task = dict(task)
            if task.get("thread_id"):
                prior = [
                    {
                        "request_id": t["request_id"],
                        "prompt": t["prompt"][:800],
                        "reply": (t["reply"] or "")[:1200],
                    }
                    for t in self.store.get_thread_history(task["thread_id"], limit=6)
                    if t["request_id"] != rid and t.get("reply_status") == "replied"
                ]
                if prior:
                    task["thread_history"] = prior
            if self.dot_only_mode:
                task["environment"] = "pure_reasoning"
                task["quota_policy"] = "dot_only"
                if not str(task.get("prompt", "")).lstrip().startswith("Только внутри"):
                    task["prompt"] = DOT_ONLY_INSTRUCTION + str(task.get("prompt", ""))
            if self.workspace.enabled:
                task["workspace_roots"] = self.workspace.aliases
            content: list[dict] = [{"type": "text", "text": json.dumps(task, ensure_ascii=False, indent=2)}]
            img_count = 0
            for att in self.store.list_attachments_with_data(rid):
                mime = (att["mime_type"] or "").lower()
                if mime.startswith("image/") and att["size_bytes"] <= 2 * 1024 * 1024 and img_count < 3:
                    content.append({"type": "image", "data": att["data_b64"], "mimeType": mime})
                    img_count += 1
                else:
                    for blk in attachment_to_mcp_content(att):
                        content.append(blk)
            return {"content": content}
        if name == "dot_get_attachment":
            rid = str(args.get("request_id") or "")
            aid = str(args.get("attachment_id") or "")
            att = self.store.get_attachment(rid, aid)
            if not att:
                return self._mcp_json({"error": "Attachment not found"}, is_error=True)
            return {"content": attachment_to_mcp_content(att)}
        if name == "dot_list_threads":
            limit = _safe_int(args.get("limit"), 25, 1, 50)
            return self._mcp_json({"threads": self.store.list_threads(limit=limit)})
        if name == "dot_get_thread_history":
            tid = str(args.get("thread_id") or "").strip()
            if not tid:
                return self._mcp_json({"error": "thread_id is required"}, is_error=True)
            turns = self.store.get_thread_history(tid, limit=_safe_int(args.get("limit"), 10, 1, 30))
            compact = [
                {
                    "request_id": t["request_id"],
                    "created_iso": t["created_iso"],
                    "prompt": t["prompt"][:2000],
                    "reply": t["reply"][:3000],
                    "reply_status": t["reply_status"],
                    "attachments": t.get("attachments") or [],
                }
                for t in turns
            ]
            return self._mcp_json({"thread_id": tid, "turns": compact})
        if name == "dot_search_history":
            q = str(args.get("query") or "").strip()
            if not q:
                return self._mcp_json({"error": "query is required"}, is_error=True)
            hits = self.store.search_tasks(q, limit=_safe_int(args.get("limit"), 10, 1, 25))
            compact = [
                {
                    "request_id": t["request_id"],
                    "thread_id": t["thread_id"],
                    "created_iso": t["created_iso"],
                    "prompt": t["prompt"][:600],
                    "reply": t["reply"][:900],
                }
                for t in hits
            ]
            return self._mcp_json({"query": q, "count": len(compact), "results": compact})
        if name == "dot_progress":
            rid = str(args.get("request_id") or "")
            msg = str(args.get("message") or "").strip()
            st = str(args.get("status") or "running")
            ok = self.store.add_progress(rid, msg, st)
            return self._mcp_json({"ok": ok, "request_id": rid}, is_error=not ok)
        if name == "dot_save_artifact":
            rid = str(args.get("request_id") or "")
            fname = str(args.get("name") or "").strip()
            content = args.get("content")
            if not rid or not fname or content is None:
                return self._mcp_json({"error": "request_id, name, and content are required"}, is_error=True)
            ok = self.store.add_reply_files(
                rid,
                [{"name": fname, "content": str(content), "mime_type": str(args.get("mime_type") or "text/plain")}],
            )
            return self._mcp_json({"ok": ok, "request_id": rid, "name": fname}, is_error=not ok)
        if name == "dot_reply":
            rid = str(args.get("request_id") or "")
            reply = str(args.get("reply") or "").strip()
            files = args.get("files") if isinstance(args.get("files"), list) else []
            if not rid or not reply:
                return self._mcp_json({"error": "request_id and non-empty reply are required"}, is_error=True)
            ok = self.store.complete_task(rid, reply, files)
            if ok:
                self._notify_waiter(rid)
            return self._mcp_json({"ok": ok, "request_id": rid}, is_error=not ok)
        if name in ("dot_workspace_list", "dot_workspace_read", "dot_workspace_search"):
            if not self.workspace.enabled:
                return self._mcp_json({"error": "Workspace read access is disabled by the owner"}, is_error=True)
            try:
                if name == "dot_workspace_list":
                    raw_depth = args.get("max_depth")
                    max_depth = _safe_int(raw_depth, 2, 1, 8) if raw_depth is not None else None
                    return self._mcp_json(
                        self.workspace.list_files(
                            str(args.get("subpath") or ""),
                            _safe_int(args.get("max_entries"), 80, 1, 200),
                            max_depth=max_depth,
                            glob=str(args.get("glob") or ""),
                        )
                    )
                if name == "dot_workspace_read":
                    blocks = self.workspace.read_file_mcp_content(
                        str(args.get("path") or ""),
                        _safe_int(args.get("start_line"), 1, 1, 1_000_000),
                        _safe_int(args.get("end_line"), 200, 1, 1_000_000),
                    )
                    return {"content": blocks}
                return self._mcp_json(
                    self.workspace.search_text(
                        str(args.get("query") or ""),
                        str(args.get("subpath") or ""),
                        _safe_int(args.get("max_matches"), 30, 1, 60),
                        glob=str(args.get("glob") or ""),
                    )
                )
            except ValueError as exc:
                return self._mcp_json({"error": str(exc)}, is_error=True)
        return self._mcp_json({"error": f"Unknown tool: {name}"}, is_error=True)

    # -- /mcp (Local clients: BB / Orca / Antigravity / Claude / Cursor / Windsurf) --
    def handle_client_mcp(self, body: dict) -> tuple[int, dict | None]:
        req_id = body.get("id")
        method = body.get("method")
        params = body.get("params") or {}
        if isinstance(method, str) and method.startswith("notifications/"):
            return 202, None
        if method == "initialize":
            return 200, {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": params.get("protocolVersion", "2025-03-26"),
                    "capabilities": {
                        "tools": {"listChanged": False},
                        "prompts": {"listChanged": False},
                        "resources": {"subscribe": False, "listChanged": False},
                    },
                    "serverInfo": {"name": "dot-omni-client", "version": __version__},
                },
            }
        if method == "ping":
            return 200, {"jsonrpc": "2.0", "id": req_id, "result": {}}
        if method == "resources/list":
            return 200, {"jsonrpc": "2.0", "id": req_id, "result": {"resources": CLIENT_SIDE_RESOURCES}}
        if method == "resources/templates/list":
            return 200, {"jsonrpc": "2.0", "id": req_id, "result": {"resourceTemplates": CLIENT_SIDE_RESOURCE_TEMPLATES}}
        if method == "resources/read":
            uri = str(params.get("uri") or "")
            res, err = self._read_client_resource(uri)
            if err:
                return 200, {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32002, "message": err}}
            return 200, {"jsonrpc": "2.0", "id": req_id, "result": res}
        if method == "prompts/list":
            return 200, {"jsonrpc": "2.0", "id": req_id, "result": {"prompts": CLIENT_SIDE_PROMPTS}}
        if method == "prompts/get":
            pname = str(params.get("name") or "")
            pargs = params.get("arguments") or {}
            res, err = self._get_client_prompt(pname, pargs)
            if err:
                return 200, {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": err}}
            return 200, {"jsonrpc": "2.0", "id": req_id, "result": res}
        if method == "tools/list":
            return 200, {"jsonrpc": "2.0", "id": req_id, "result": {"tools": CLIENT_SIDE_TOOLS}}
        if method == "tools/call":
            if not isinstance(params, dict):
                return 200, {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": "params must be an object"}}
            name = params.get("name")
            raw_args = params.get("arguments")
            args = raw_args if isinstance(raw_args, dict) else {}
            return 200, {"jsonrpc": "2.0", "id": req_id, "result": self._call_client_tool(name, args)}
        return 200, {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}

    def _read_client_resource(self, uri: str) -> tuple[dict | None, str | None]:
        if uri == "dot-omni://status":
            data = {
                "ok": True,
                "version": __version__,
                "dot_only_mode": self.dot_only_mode,
                "public_url": self.public_dot_mcp_url,
                "workspace_roots": [a for a, _ in self.workspace.roots],
                "subscriptions": self.store.public_subscriptions(),
                "stats": self.store.stats(),
            }
        elif uri == "dot-omni://tasks/recent":
            data = {"tasks": self.store.list_tasks(limit=20)}
        elif uri == "dot-omni://threads":
            data = {"threads": self.store.list_threads(limit=30)}
        elif uri.startswith("dot-omni://tasks/"):
            rid = unquote(uri[len("dot-omni://tasks/"):].strip("/"))
            task = self.store.get_task(rid)
            if not task:
                return None, f"Task not found: {rid}"
            data = task
        else:
            return None, f"Unknown resource URI: {uri}"
        return {
            "contents": [{"uri": uri, "mimeType": "application/json", "text": json.dumps(data, ensure_ascii=False, indent=2)}]
        }, None

    def _get_client_prompt(self, name: str, args: dict) -> tuple[dict | None, str | None]:
        if name == "ask-dot":
            q = str(args.get("question") or "").strip() or "What should I focus on next?"
            tid = str(args.get("thread_id") or "").strip()
            msg = f"Call `dots_ask` with prompt={json.dumps(q, ensure_ascii=False)}" + (f" and thread_id={json.dumps(tid)}" if tid else "") + "."
            return {"description": "Ask ChatGPT Dot directly", "messages": [{"role": "user", "content": {"type": "text", "text": msg}}]}, None
        if name == "dot-code-review":
            target = str(args.get("target") or "current changes").strip()
            focus = str(args.get("focus") or "critique").strip()
            msg = (
                f"Gather the relevant code/diff for `{target}` and call `dots_second_opinion` with focus='{focus}' "
                "to get an independent review of blind spots, bugs, and simpler designs from ChatGPT Dot."
            )
            return {"description": "Independent Dot code review", "messages": [{"role": "user", "content": {"type": "text", "text": msg}}]}, None
        if name == "dot-ui-critique":
            sp = str(args.get("screenshot_path") or "").strip()
            goal = str(args.get("goal") or "improve clarity, visual hierarchy, and polish").strip()
            msg = (
                f"Call `dots_second_opinion` with topic='UI critique', focus='ux', file_paths=[{json.dumps(sp)}], "
                f"and proposal='Critique this screen against the goal: {goal}. Return concrete prioritized fixes.'"
            )
            return {"description": "Multimodal Dot UI screenshot critique", "messages": [{"role": "user", "content": {"type": "text", "text": msg}}]}, None
        if name == "dot-brainstorm":
            prob = str(args.get("problem") or "").strip() or "our current design decision"
            msg = (
                f"Call `dots_ask` asking ChatGPT Dot to propose 3 genuinely different, non-obvious approaches to: {prob}, "
                "including tradeoffs and which assumption is most likely wrong."
            )
            return {"description": "Brainstorm alternatives with Dot", "messages": [{"role": "user", "content": {"type": "text", "text": msg}}]}, None
        return None, f"Unknown prompt: {name}"

    def _call_client_tool(self, name: str, args: dict) -> dict:
        if name == "dots_ask":
            prompt = str(args.get("prompt") or "").strip()
            if not prompt:
                return self._mcp_json({"error": "prompt is required"}, is_error=True)
            env = str(args.get("environment") or "auto")
            channel = str(args.get("channel") or DEFAULT_CHANNEL)
            thread_id = str(args.get("thread_id") or "").strip()
            include_history = bool(args.get("include_history", True)) if thread_id else False
            system_prompt = str(args.get("system_prompt") or "")
            wait = bool(args.get("wait", True))
            timeout = _safe_int(args.get("timeout_seconds"), 300, 5, 900)
            try:
                atts = normalize_attachments(args.get("attachments"), args.get("file_paths"))
            except ValueError as exc:
                return self._mcp_json({"error": str(exc)}, is_error=True)
            task = self.submit_and_dispatch(
                prompt,
                channel=channel,
                thread_id=thread_id,
                include_history=include_history,
                system_prompt=system_prompt,
                source="mcp",
                environment=env,
                attachments=atts,
            )
            if not wait:
                return self._mcp_json({
                    "request_id": task["request_id"],
                    "thread_id": task["thread_id"],
                    "status": "pending",
                    "delivery": task["delivery_status"],
                })
            final = self.wait_for_reply(task["request_id"], timeout=timeout)
            return self._mcp_json(final or {"request_id": task["request_id"], "reply_status": "timeout"})

        if name == "dots_second_opinion":
            topic = str(args.get("topic") or "").strip()
            proposal = str(args.get("proposal") or "").strip()
            if not topic or not proposal:
                return self._mcp_json({"error": "topic and proposal are required"}, is_error=True)
            focus = str(args.get("focus") or "critique").strip().lower()
            lens = OPINION_FOCUS_PROMPTS.get(focus, OPINION_FOCUS_PROMPTS["critique"])
            structured_prompt = (
                f"Independent Second Opinion ({focus.upper()}): {topic}\n"
                f"Focus: {lens}\n"
                "Format your reply concisely with: 1) Verdict, 2) Top Issues / Blind Spots, 3) Concrete Improvements.\n\n"
                f"--- Material ---\n{proposal}"
            )
            thread_id = str(args.get("thread_id") or "").strip()
            wait = bool(args.get("wait", True))
            timeout = _safe_int(args.get("timeout_seconds"), 300, 5, 900)
            try:
                atts = normalize_attachments(args.get("attachments"), args.get("file_paths"))
            except ValueError as exc:
                return self._mcp_json({"error": str(exc)}, is_error=True)
            task = self.submit_and_dispatch(
                structured_prompt,
                thread_id=thread_id,
                include_history=bool(thread_id),
                source="mcp-opinion",
                attachments=atts,
            )
            if not wait:
                return self._mcp_json({"request_id": task["request_id"], "focus": focus, "status": "pending"})
            final = self.wait_for_reply(task["request_id"], timeout=timeout)
            return self._mcp_json(final or {"request_id": task["request_id"], "reply_status": "timeout"})

        if name == "dots_batch_ask":
            items = args.get("items")
            if not isinstance(items, list) or not (1 <= len(items) <= 5):
                return self._mcp_json({"error": "items must be a list of 1 to 5 prompts"}, is_error=True)
            channel = str(args.get("channel") or DEFAULT_CHANNEL)
            wait = bool(args.get("wait", True))
            timeout = _safe_int(args.get("timeout_seconds"), 300, 10, 900)
            dispatched: list[tuple[str, dict]] = []
            for idx, item in enumerate(items, 1):
                if not isinstance(item, dict) or not str(item.get("prompt") or "").strip():
                    return self._mcp_json({"error": f"Item #{idx} is missing a non-empty prompt"}, is_error=True)
                label = str(item.get("label") or f"item_{idx}")
                tid = str(item.get("thread_id") or "").strip()
                try:
                    atts = normalize_attachments(None, item.get("file_paths"))
                except ValueError as exc:
                    return self._mcp_json({"error": f"Item '{label}': {exc}"}, is_error=True)
                task = self.submit_and_dispatch(
                    str(item["prompt"]).strip(),
                    channel=channel,
                    thread_id=tid,
                    include_history=bool(tid),
                    source="mcp-batch",
                    attachments=atts,
                )
                dispatched.append((label, task))
            if not wait:
                return self._mcp_json({
                    "dispatched": [{"label": lbl, "request_id": t["request_id"], "status": "pending"} for lbl, t in dispatched]
                })
            deadline = time.monotonic() + timeout
            results = []
            for label, task in dispatched:
                rem = max(0.5, deadline - time.monotonic())
                final = self.wait_for_reply(task["request_id"], timeout=rem)
                results.append({"label": label, "task": final or {"request_id": task["request_id"], "reply_status": "timeout"}})
            return self._mcp_json({"count": len(results), "results": results})

        if name == "dots_status":
            task = self.store.get_task(str(args.get("request_id") or ""))
            if not task:
                return self._mcp_json({"error": "Task not found"}, is_error=True)
            return self._mcp_json(task)

        if name == "dots_reply":
            rid = str(args.get("request_id") or "")
            msg = str(args.get("message") or "").strip()
            if not rid or not msg:
                return self._mcp_json({"error": "request_id and message required"}, is_error=True)
            try:
                atts = normalize_attachments(args.get("attachments"), args.get("file_paths"))
            except ValueError as exc:
                return self._mcp_json({"error": str(exc)}, is_error=True)
            ok = self.store.add_followup(rid, msg)
            if not ok:
                return self._mcp_json({"error": "Task not found or cancelled"}, is_error=True)
            if atts:
                self.store.add_attachments(rid, atts)
            task = self.store.get_task(rid)
            threading.Thread(
                target=self.broker.dispatch_task,
                args=(task,),
                kwargs={"kind": "followup", "followup_text": msg, "workspace_aliases": self.workspace.aliases},
                daemon=True,
            ).start()
            if bool(args.get("wait", False)):
                timeout = _safe_int(args.get("timeout_seconds"), 300, 5, 900)
                return self._mcp_json(self.wait_for_reply(rid, timeout=timeout))
            return self._mcp_json({"ok": True, "request_id": rid, "reply_status": "pending", "attachments_added": len(atts)})

        if name == "dots_thread_history":
            tid = str(args.get("thread_id") or "").strip()
            limit = _safe_int(args.get("limit"), 20, 1, 50)
            if not tid:
                return self._mcp_json({"threads": self.store.list_threads(limit=limit)})
            return self._mcp_json({"thread_id": tid, "turns": self.store.get_thread_history(tid, limit=limit)})

        if name == "dots_get_files":
            rid = str(args.get("request_id") or "")
            task = self.store.get_task(rid)
            if not task:
                return self._mcp_json({"error": "Task not found"}, is_error=True)
            files = task.get("files") or []
            saved: list[str] = []
            save_dir = str(args.get("save_dir") or "").strip()
            if save_dir and files:
                out_dir = Path(save_dir).expanduser().resolve()
                out_dir.mkdir(parents=True, exist_ok=True)
                for f in files:
                    safe_name = Path(str(f.get("name") or "artifact.txt")).name or "artifact.txt"
                    dest = (out_dir / safe_name).resolve()
                    if dest.is_relative_to(out_dir):
                        dest.write_text(str(f.get("content") or ""), encoding="utf-8")
                        saved.append(str(dest))
            return self._mcp_json({"request_id": rid, "files": files, "saved_paths": saved})

        if name == "dots_search":
            q = str(args.get("query") or "").strip()
            if not q:
                return self._mcp_json({"error": "query is required"}, is_error=True)
            hits = self.store.search_tasks(q, limit=_safe_int(args.get("limit"), 15, 1, 50))
            return self._mcp_json({"query": q, "count": len(hits), "tasks": hits})

        if name == "dots_cancel":
            rid = str(args.get("request_id") or "")
            ok = self.store.cancel_task(rid)
            if ok:
                self._notify_waiter(rid)
            return self._mcp_json({"ok": ok, "request_id": rid})

        if name == "dots_list":
            limit = _safe_int(args.get("limit"), 20, 1, 50)
            tid = str(args.get("thread_id") or "").strip() or None
            st = str(args.get("status") or "").strip() or None
            return self._mcp_json({
                "subscriptions": self.store.public_subscriptions(),
                "tasks": self.store.list_tasks(status=st, thread_id=tid, limit=limit),
                "threads": self.store.list_threads(limit=15),
            })
        return self._mcp_json({"error": f"Unknown tool: {name}"}, is_error=True)

    @staticmethod
    def _mcp_json(payload: dict, *, is_error: bool = False) -> dict:
        out: dict = {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}]}
        if is_error:
            out["isError"] = True
        return out


class QuietThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def handle_error(self, request, client_address):
        import sys
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)


def make_server(app: GatewayApp, host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            pass

        def _send_json(self, status: int, data: dict | list | None, extra_headers: dict[str, str] | None = None):
            if data is None:
                self.send_response(status)
                for k, v in (extra_headers or {}).items():
                    self.send_header(k, v)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            for k, v in (extra_headers or {}).items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _check_dashboard_nonce(self) -> bool:
            supplied = (self.headers.get("X-Dot-Omni-Nonce") or "").strip()
            if not supplied or not hmac.compare_digest(supplied.encode("utf-8"), app.dashboard_nonce.encode("utf-8")):
                return False
            origin = (self.headers.get("Origin") or "").strip().lower()
            if origin:
                op = urlsplit(origin)
                if op.scheme != "http" or op.hostname not in ("127.0.0.1", "localhost", "::1"):
                    return False
            return True

        def _send_html(self, html: str):
            raw = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _read_json_any(self) -> tuple[bool, object]:
            try:
                length = int(self.headers.get("Content-Length") or "0")
            except ValueError:
                self._send_json(400, {"error": "Invalid Content-Length"})
                return False, None
            if length < 0 or length > MAX_HTTP_BODY:
                self._send_json(413, {"error": "Body too large"})
                return False, None
            raw = self.rfile.read(length) if length else b"{}"
            try:
                return True, json.loads(raw.decode("utf-8"))
            except ValueError:
                self._send_json(400, {"error": "Invalid JSON"})
                return False, None

        def _read_json_object(self) -> dict | None:
            ok, val = self._read_json_any()
            if not ok:
                return None
            if not isinstance(val, dict):
                self._send_json(400, {"error": "JSON object expected"})
                return None
            return val

        def _dispatch_mcp_payload(self, val: object, handler_fn, session_prefix: str) -> None:
            if isinstance(val, dict):
                method = val.get("method")
                status, res = handler_fn(val)
                extra = {}
                if method == "initialize":
                    extra["Mcp-Session-Id"] = self.headers.get("Mcp-Session-Id") or f"{session_prefix}_{secrets.token_hex(8)}"
                self._send_json(status, res, extra_headers=extra)
                return
            if isinstance(val, list):
                if not val:
                    self._send_json(200, {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request: empty batch"}})
                    return
                responses = []
                extra = {}
                for item in val:
                    if not isinstance(item, dict):
                        responses.append({"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}})
                        continue
                    if item.get("method") == "initialize":
                        extra["Mcp-Session-Id"] = self.headers.get("Mcp-Session-Id") or f"{session_prefix}_{secrets.token_hex(8)}"
                    st, r = handler_fn(item)
                    if st != 202 and r is not None:
                        responses.append(r)
                if not responses:
                    self._send_json(202, None, extra_headers=extra)
                else:
                    self._send_json(200, responses, extra_headers=extra)
                return
            self._send_json(200, {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}})

        def _is_proxied_request(self) -> bool:
            if self.headers.get("CF-Connecting-IP") or self.headers.get("Cf-Ray") or self.headers.get("X-Forwarded-For") or self.headers.get("X-Forwarded-Host"):
                return True
            host_hdr = (self.headers.get("Host") or "").strip().lower()
            if host_hdr:
                host_only = host_hdr.split("]", 1)[0] + "]" if host_hdr.startswith("[") else host_hdr.split(":", 1)[0]
                if host_only not in ("127.0.0.1", "localhost", "[::1]"):
                    return True
            return False

        def do_OPTIONS(self):
            path = urlsplit(self.path).path
            if app.matches_dot_mcp_path(path, is_proxied=self._is_proxied_request()) or path.rstrip("/") == "/mcp":
                self.send_response(204)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Methods", "POST, GET, DELETE, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, Mcp-Session-Id, MCP-Protocol-Version")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self._send_json(404, {"error": "Not found"})

        def do_DELETE(self):
            path = urlsplit(self.path).path
            if app.matches_dot_mcp_path(path, is_proxied=self._is_proxied_request()) or path.rstrip("/") == "/mcp":
                self.send_response(204)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self._send_json(404, {"error": "Not found"})

        def do_GET(self):
            parsed_url = urlsplit(self.path)
            path = parsed_url.path
            qs = parse_qs(parsed_url.query)
            is_proxied = self._is_proxied_request()
            if path.startswith("/.well-known/"):
                print(f"[dot-omni] GET {path} (proxied={is_proxied}) -> 404", flush=True)
                self._send_json(404, {"error": "Not found"})
                return
            if app.matches_dot_mcp_path(path, is_proxied=is_proxied):
                print(f"[dot-omni] GET /dot/mcp/<secret> (proxied={is_proxied}) -> 405", flush=True)
                self.send_response(405)
                self.send_header("Allow", "POST, DELETE, OPTIONS")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if is_proxied:
                self._send_json(403, {"error": "Local endpoint not exposed through public tunnel"})
                return
            if path in ("/mcp", "/mcp/"):
                # MCP Streamable-HTTP spec requires 405 Method Not Allowed when server-initiated GET SSE stream is not offered
                self.send_response(405)
                self.send_header("Allow", "POST, DELETE, OPTIONS")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if path == "/health":
                subs = app.store.public_subscriptions()
                self._send_json(200, {
                    "ok": True,
                    "version": __version__,
                    "dot_only_mode": app.dot_only_mode,
                    "public_url": app.public_dot_mcp_url,
                    "tunnel_mode": app.tunnel_mode,
                    "workspace_roots": [a for a, _ in app.workspace.roots],
                    "active_subscriptions": len(subs),
                    "subscriptions": subs,
                    "stats": app.store.stats(),
                })
                return
            if path == "/":
                self._send_html(
                    render_dashboard(
                        app.dashboard_nonce,
                        __version__,
                        app.dot_only_mode,
                        self.server.server_port,
                        app.dot_secret_path,
                        public_url=app.public_dot_mcp_url,
                        tunnel_mode=app.tunnel_mode,
                        workspace_roots=[a for a, _ in app.workspace.roots],
                    )
                )
                return
            if path == "/dashboard/tasks":
                if not self._check_dashboard_nonce():
                    self._send_json(403, {"error": "Invalid dashboard nonce"})
                    return
                tid = (qs.get("thread_id") or [""])[0].strip() or None
                self._send_json(200, {
                    "tasks": app.store.list_tasks(thread_id=tid, limit=30),
                    "threads": app.store.list_threads(limit=25),
                    "subscriptions": app.store.public_subscriptions(),
                    "stats": app.store.stats(),
                    "public_url": app.public_dot_mcp_url,
                    "workspace_roots": [a for a, _ in app.workspace.roots],
                    "workspace_entries": app.workspace_root_entries(),
                })
                return
            if path == "/v1/models":
                if not app.check_bearer(self.headers.get("Authorization")):
                    self._send_json(401, {"error": "Unauthorized"})
                    return
                self._send_json(200, {"object": "list", "data": [{"object": "model", **m} for m in DOT_MODELS]})
                return
            if path == "/api/shutdown":
                if not callable(app.on_shutdown):
                    self._send_json(400, {"ok": False, "error": "Shutdown hook not available"})
                    return
                self._send_json(200, {"ok": True, "stopping": True})
                threading.Thread(target=app.on_shutdown, daemon=True).start()
                return

            if path == "/api/workspace":
                if not app.check_bearer(self.headers.get("Authorization")):
                    self._send_json(401, {"error": "Unauthorized"})
                    return
                self._send_json(200, {"enabled": app.workspace.enabled, "roots": app.workspace_root_entries()})
                return
            if path == "/api/subscriptions":
                if not app.check_bearer(self.headers.get("Authorization")):
                    self._send_json(401, {"error": "Unauthorized"})
                    return
                self._send_json(200, {"subscriptions": app.store.public_subscriptions()})
                return
            if path == "/api/tasks":
                if not app.check_bearer(self.headers.get("Authorization")):
                    self._send_json(401, {"error": "Unauthorized"})
                    return
                tid = (qs.get("thread_id") or [""])[0].strip() or None
                st = (qs.get("status") or [""])[0].strip() or None
                self._send_json(200, {
                    "tasks": app.store.list_tasks(status=st, thread_id=tid, limit=50),
                    "threads": app.store.list_threads(limit=30),
                    "subscriptions": app.store.public_subscriptions(),
                })
                return
            if path == "/api/threads":
                if not app.check_bearer(self.headers.get("Authorization")):
                    self._send_json(401, {"error": "Unauthorized"})
                    return
                self._send_json(200, {"threads": app.store.list_threads(limit=50)})
                return
            if path.startswith("/api/threads/"):
                if not app.check_bearer(self.headers.get("Authorization")):
                    self._send_json(401, {"error": "Unauthorized"})
                    return
                tid = unquote(path[len("/api/threads/"):].strip("/"))
                self._send_json(200, {"thread_id": tid, "turns": app.store.get_thread_history(tid, limit=50)})
                return
            if path == "/api/search":
                if not app.check_bearer(self.headers.get("Authorization")):
                    self._send_json(401, {"error": "Unauthorized"})
                    return
                q = (qs.get("q") or [""])[0].strip()
                self._send_json(200, {"query": q, "tasks": app.store.search_tasks(q, limit=25)})
                return
            if path.startswith("/api/messages/"):
                if not app.check_bearer(self.headers.get("Authorization")):
                    self._send_json(401, {"error": "Unauthorized"})
                    return
                rid = unquote(path[len("/api/messages/"):].strip("/"))
                task = app.store.get_task(rid)
                if not task:
                    self._send_json(404, {"error": "Not found"})
                    return
                self._send_json(200, task)
                return
            self._send_json(404, {"error": "Not found"})

        def do_POST(self):
            path = urlsplit(self.path).path
            is_proxied = self._is_proxied_request()

            # 1. Official ChatGPT Dot MCP endpoint
            if app.matches_dot_mcp_path(path, is_proxied=is_proxied):
                ok, val = self._read_json_any()
                if not ok:
                    return
                if isinstance(val, dict) and val.get("method") != "server/discover":
                    print(f"[dot-omni] POST /dot/mcp (proxied={is_proxied}) method={val.get('method')}", flush=True)
                self._dispatch_mcp_payload(val, app.handle_dot_mcp, "domni")
                return

            if is_proxied:
                self._send_json(403, {"error": "Local endpoint not exposed through public tunnel"})
                return

            # 2. Local Client Streamable-HTTP MCP endpoint (supports single object and JSON-RPC 2.0 batch list)
            if path in ("/mcp", "/mcp/"):
                if not app.allow_unauth_client_mcp and not app.check_bearer(self.headers.get("Authorization")):
                    self._send_json(401, {"error": "Unauthorized"})
                    return
                ok, val = self._read_json_any()
                if not ok:
                    return
                self._dispatch_mcp_payload(val, app.handle_client_mcp, "domni_cli")
                return

            body = self._read_json_object()
            if body is None:
                return

            if path == "/dashboard/ask":
                if not self._check_dashboard_nonce():
                    self._send_json(403, {"error": "Invalid dashboard nonce or origin"})
                    return
                text = str(body.get("text") or "").strip()
                if not text:
                    self._send_json(400, {"error": "text is required"})
                    return
                thread_id = str(body.get("thread_id") or "").strip()
                include_history = bool(body.get("include_history", True)) if thread_id else False
                try:
                    atts = normalize_attachments(body.get("attachments"))
                except ValueError as exc:
                    self._send_json(400, {"error": str(exc)})
                    return
                task = app.submit_and_dispatch(
                    text,
                    thread_id=thread_id,
                    include_history=include_history,
                    source="dashboard",
                    attachments=atts,
                )
                self._send_json(200, task)
                return

            if path == "/dashboard/cancel":
                if not self._check_dashboard_nonce():
                    self._send_json(403, {"error": "Invalid dashboard nonce or origin"})
                    return
                rid = str(body.get("request_id") or "").strip()
                ok = app.store.cancel_task(rid)
                if ok:
                    app._notify_waiter(rid)
                self._send_json(200, {"ok": ok, "request_id": rid})
                return

            if path == "/dashboard/workspace":
                if not self._check_dashboard_nonce():
                    self._send_json(403, {"error": "Invalid dashboard nonce or origin"})
                    return
                action = str(body.get("action") or "").strip().lower()
                raw_path = str(body.get("path") or "").strip()
                try:
                    if action == "add":
                        entries = app.add_workspace_root(raw_path)
                    elif action == "remove":
                        entries = app.remove_workspace_root(raw_path)
                    else:
                        self._send_json(400, {"error": "action must be 'add' or 'remove'"})
                        return
                except ValueError as exc:
                    self._send_json(400, {"error": str(exc)})
                    return
                self._send_json(200, {"ok": True, "enabled": app.workspace.enabled, "roots": entries})
                return

            if path == "/dashboard/selftest":
                if not self._check_dashboard_nonce():
                    self._send_json(403, {"error": "Invalid dashboard nonce or origin"})
                    return
                target_url = str(body.get("url") or app.public_dot_mcp_url).strip()
                if target_url:
                    tp = urlsplit(target_url).path.rstrip("/")
                    if not app.matches_dot_mcp_path(tp, is_proxied=True):
                        self._send_json(400, {"ok": False, "url": target_url, "error": "Self-test URL must end with /dot/mcp/<dot_secret_path>"})
                        return
                self._send_json(200, probe_public_tunnel(target_url))
                return

            # All local control / API routes require Bearer token
            if not app.check_bearer(self.headers.get("Authorization")):
                self._send_json(401, {"error": "Unauthorized"})
                return

            if path == "/api/shutdown":
                if not callable(app.on_shutdown):
                    self._send_json(400, {"ok": False, "error": "Shutdown hook not available"})
                    return
                self._send_json(200, {"ok": True, "stopping": True})
                threading.Thread(target=app.on_shutdown, daemon=True).start()
                return

            if path == "/api/workspace":
                action = str(body.get("action") or "").strip().lower()
                raw_path = str(body.get("path") or "").strip()
                try:
                    if action == "add":
                        entries = app.add_workspace_root(raw_path)
                    elif action == "remove":
                        entries = app.remove_workspace_root(raw_path)
                    else:
                        self._send_json(400, {"error": "action must be 'add' or 'remove'"})
                        return
                except ValueError as exc:
                    self._send_json(400, {"error": str(exc)})
                    return
                self._send_json(200, {"ok": True, "enabled": app.workspace.enabled, "roots": entries})
                return

            # 3. Native BB dot-launcher / CLI API
            if path == "/api/messages":
                text = str(body.get("text") or "").strip()
                if not text:
                    self._send_json(400, {"error": "text is required"})
                    return
                channel = str(body.get("channel") or DEFAULT_CHANNEL)
                sub_id = body.get("subscription_id") or None
                thread_id = str(body.get("thread_id") or "").strip()
                include_history = bool(body.get("include_history", False))
                system_prompt = str(body.get("system_prompt") or "")
                idem = body.get("idempotency_key") or None
                env = str(body.get("environment") or "auto")
                source = str(body.get("source") or "bb-dot")
                try:
                    atts = normalize_attachments(body.get("attachments") or body.get("uploads"))
                except ValueError as exc:
                    self._send_json(400, {"error": str(exc)})
                    return
                task = app.submit_and_dispatch(
                    text,
                    channel=channel,
                    subscription_id=sub_id,
                    thread_id=thread_id,
                    include_history=include_history,
                    system_prompt=system_prompt,
                    idempotency_key=idem,
                    source=source,
                    environment=env,
                    attachments=atts,
                )
                self._send_json(200, task)
                return

            if path.startswith("/api/messages/") and path.endswith("/cancel"):
                rid = unquote(path[len("/api/messages/"):-len("/cancel")].strip("/"))
                ok = app.store.cancel_task(rid)
                if ok:
                    app._notify_waiter(rid)
                self._send_json(200, {"ok": ok, "request_id": rid})
                return

            # 4. OpenAI-compatible /v1/chat/completions
            if path == "/v1/chat/completions":
                messages = body.get("messages") or []
                model = str(body.get("model") or "dot-auto")
                env = MODEL_TO_ENV.get(model, "auto")
                stream = bool(body.get("stream", False))
                timeout = _safe_int(body.get("timeout_seconds"), 300, 10, 900)
                thread_id = str(self.headers.get("X-Dot-Thread-Id") or body.get("user") or "").strip()
                lines = []
                oai_atts = []
                for m in messages:
                    role = m.get("role", "user")
                    c = m.get("content", "")
                    if isinstance(c, list):
                        text_parts = []
                        for p in c:
                            if not isinstance(p, dict):
                                continue
                            if p.get("type") == "text" and str(p.get("text", "")).strip():
                                text_parts.append(str(p.get("text", "")))
                            elif p.get("type") == "image_url":
                                iu = p.get("image_url") or {}
                                u = iu.get("url", "") if isinstance(iu, dict) else str(iu)
                                if u.startswith("data:image/") and "," in u:
                                    oai_atts.append({"name": f"image_{len(oai_atts) + 1}.png", "data_base64": u})
                        c = "\n".join(text_parts)
                    if str(c).strip():
                        lines.append(f"[{role}] {c}")
                prompt = "\n\n".join(lines).strip()
                if not prompt and not oai_atts:
                    self._send_json(400, {"error": "Empty messages"})
                    return
                if not prompt:
                    prompt = "Рассмотри прикреплённые изображения."
                try:
                    atts = normalize_attachments(oai_atts)
                except ValueError as exc:
                    self._send_json(400, {"error": str(exc)})
                    return
                task = app.submit_and_dispatch(
                    prompt,
                    thread_id=thread_id,
                    source="openai-api",
                    environment=env,
                    model_hint=model,
                    attachments=atts,
                )
                final = app.wait_for_reply(task["request_id"], timeout=timeout)
                if not final or final["reply_status"] != "replied":
                    self._send_json(504, {"error": {"message": "Timed out waiting for ChatGPT Dot reply", "request_id": task["request_id"]}})
                    return
                created = int(time.time())
                cid = "chatcmpl-" + task["request_id"]
                reply_text = final["reply"]
                if stream:
                    chunk1 = {
                        "id": cid, "object": "chat.completion.chunk", "created": created, "model": model,
                        "choices": [{"index": 0, "delta": {"role": "assistant", "content": reply_text}, "finish_reason": None}],
                    }
                    chunk2 = {
                        "id": cid, "object": "chat.completion.chunk", "created": created, "model": model,
                        "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                    }
                    payload = (
                        f"data: {json.dumps(chunk1, ensure_ascii=False)}\n\n"
                        f"data: {json.dumps(chunk2, ensure_ascii=False)}\n\n"
                        "data: [DONE]\n\n"
                    ).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                    return
                self._send_json(200, {
                    "id": cid,
                    "object": "chat.completion",
                    "created": created,
                    "model": model,
                    "choices": [{"index": 0, "message": {"role": "assistant", "content": reply_text}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                })
                return

            self._send_json(404, {"error": "Not found"})

    return QuietThreadingHTTPServer((host, port), Handler)

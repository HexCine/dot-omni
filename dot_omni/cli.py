from __future__ import annotations

import argparse
import base64
import json
import mimetypes
import os
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

from . import __version__
from .mcp_events import DEFAULT_CHANNEL, EventsBroker
from .mcp_stdio import run_stdio_bridge
from .server import GatewayApp, OPINION_FOCUS_PROMPTS, make_server, probe_public_tunnel
from .setup_wizard import (
    autostart_status_text,
    connect_client,
    derive_public_base_url,
    detect_environment,
    grab_clipboard,
    manage_autostart,
    run_setup_wizard,
)
from .store import Store

DEFAULT_HOME = Path.home() / ".dot-omni"
DEFAULT_BB_BRIDGE_DIR = Path(
    os.environ.get("BB_DOT_BRIDGE_DIR") or (Path.home() / ".bb" / "plugins" / "dot-launcher" / "bridge-data")
)


def config_path(home: Path) -> Path:
    return home / "config.json"


def _chmod_private(path: Path, mode: int = 0o600) -> None:
    if os.name != "nt":
        try:
            os.chmod(path, mode)
        except OSError:
            pass


def ensure_config(home: Path, host: str = "127.0.0.1", port: int = 8765) -> dict:
    home.mkdir(parents=True, exist_ok=True)
    _chmod_private(home, 0o700)
    cfg_file = config_path(home)
    if cfg_file.exists():
        cfg = json.loads(cfg_file.read_text(encoding="utf-8-sig"))
        changed = False
        if "dot_only_mode" not in cfg:
            cfg["dot_only_mode"] = True
            changed = True
        if not cfg.get("dot_secret_path"):
            cfg["dot_secret_path"] = secrets.token_urlsafe(24)
            changed = True
        if "workspace_roots" not in cfg:
            cfg["workspace_roots"] = []
            changed = True
        if changed:
            cfg_file.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
        _chmod_private(cfg_file, 0o600)
        return cfg
    cfg = {
        "host": host,
        "port": port,
        "api_key": "domni_" + secrets.token_urlsafe(24),
        "dot_secret_path": secrets.token_urlsafe(24),
        "dot_only_mode": True,
        "channel": DEFAULT_CHANNEL,
        "db_path": str(home / "dot_omni.sqlite3"),
        "attachment_retention_days": 7,
        "workspace_roots": [],
    }
    cfg_file.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    _chmod_private(cfg_file, 0o600)
    return cfg


def _save_config(home: Path, cfg: dict) -> None:
    cfg_file = config_path(home)
    cfg_file.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    _chmod_private(cfg_file, 0o600)


def _api(cfg: dict, path: str, body: dict | None = None, timeout: int = 15) -> dict:
    url = f"http://{cfg['host']}:{cfg['port']}{path}"
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Authorization": "Bearer " + cfg["api_key"],
            "Content-Type": "application/json",
        },
        method="POST" if body is not None else "GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        raise RuntimeError(f"HTTP {exc.code}: {detail[:300]}") from None
    except OSError as exc:
        raise RuntimeError(f"Gateway unreachable at {url} ({exc}). Run: dot-omni start") from None


def _check_already_running(host: str, port: int) -> dict | None:
    try:
        with urllib.request.urlopen(f"http://{host}:{port}/health", timeout=2) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception:
        return None


def _load_file_attachments(file_paths: list[str]) -> list[dict]:
    atts = []
    for fp in file_paths:
        p = Path(fp).expanduser()
        if not p.is_file():
            raise RuntimeError(f"Attachment not found: {fp}")
        raw = p.read_bytes()
        atts.append({
            "name": p.name,
            "mime_type": mimetypes.guess_type(p.name)[0] or "application/octet-stream",
            "data_base64": base64.b64encode(raw).decode("ascii"),
        })
    return atts


def _save_returned_files(files: list[dict], save_dir: Path) -> list[Path]:
    saved: list[Path] = []
    if not files:
        return saved
    out_dir = save_dir.expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    for f in files:
        safe_name = Path(str(f.get("name") or "artifact.txt")).name or "artifact.txt"
        dest = (out_dir / safe_name).resolve()
        if dest.is_relative_to(out_dir):
            dest.write_text(str(f.get("content") or ""), encoding="utf-8")
            saved.append(dest)
    return saved


def _render_markdown_export(title: str, tasks: list[dict]) -> str:
    lines = [f"# {title}", ""]
    for idx, t in enumerate(tasks, 1):
        lines.append(f"## Turn {idx} · `{t['request_id']}` ({t.get('created_iso', '')})")
        lines.append("")
        lines.append("### Prompt")
        lines.append(t.get("prompt", ""))
        lines.append("")
        if t.get("attachments"):
            lines.append("**Attachments:** " + ", ".join(a["name"] for a in t["attachments"]))
            lines.append("")
        lines.append("### Dot Reply")
        lines.append(t.get("reply") or f"*(status: {t.get('reply_status')})*")
        lines.append("")
        if t.get("files"):
            lines.append("### Returned Artifacts")
            for f in t["files"]:
                lines.append(f"- `{f.get('name')}` ({f.get('mime_type', 'text/plain')})")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _dispatch_and_wait(
    cfg: dict,
    prompt: str,
    *,
    attachments: list[dict] | None = None,
    thread_id: str = "",
    include_history: bool = False,
    env: str = "pure_reasoning",
    source: str = "cli",
    is_async: bool = False,
    timeout: int = 300,
    save_dir: Path | None = None,
) -> tuple[int, dict]:
    task = _api(
        cfg,
        "/api/messages",
        {
            "text": prompt,
            "environment": env,
            "source": source,
            "channel": cfg.get("channel", DEFAULT_CHANNEL),
            "thread_id": thread_id,
            "include_history": include_history,
            "attachments": attachments or [],
        },
    )
    rid = task["request_id"]
    if is_async:
        return 0, task
    deadline = time.monotonic() + timeout
    last_prog = ""
    while time.monotonic() < deadline:
        cur = _api(cfg, f"/api/messages/{rid}")
        prog = str(cur.get("progress_text") or "").strip()
        if prog and prog != last_prog:
            print(f"[dot] {prog}", file=sys.stderr, flush=True)
            last_prog = prog
        if cur["reply_status"] == "replied":
            if save_dir and cur.get("files"):
                saved = _save_returned_files(cur["files"], save_dir)
                for p in saved:
                    print(f"[dot] Saved artifact: {p}", file=sys.stderr, flush=True)
            return 0, cur
        if cur["reply_status"] == "cancelled":
            return 1, cur
        time.sleep(1.5)
    return 2, task


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(errors="replace")
            except Exception:
                pass
    parser = argparse.ArgumentParser(prog="dot-omni", description="Unified local gateway for OpenAI ChatGPT Dots")
    parser.add_argument("--home", type=Path, default=Path(os.environ.get("DOT_OMNI_HOME") or DEFAULT_HOME))
    parser.add_argument("--version", action="version", version=f"dot-omni {__version__}")
    sub = parser.add_subparsers(dest="cmd", required=False)

    p_start = sub.add_parser("start", help="Smart entry point: run setup if needed, launch gateway+tunnel, open Dashboard")
    p_start.add_argument("--no-open", action="store_true", help="Do not open the Control Dashboard in browser")

    p_init = sub.add_parser("init", help="Create local config & API key")
    p_init.add_argument("--port", type=int, default=8765)

    sub.add_parser("setup", help="Interactive 2-minute setup wizard (tunnel, SSH key, ChatGPT URL)")

    p_auto = sub.add_parser("autostart", help="Install, check, or remove lightweight OS logon autostart")
    p_auto.add_argument("action", choices=["install", "uninstall", "status"])

    p_conn = sub.add_parser("connect", help="Print or write MCP config for Claude Desktop, Claude Code, Cursor, Windsurf, Codex, Orca, Cline, BB")
    p_conn.add_argument(
        "client",
        choices=["claude-desktop", "claude-code", "cursor", "windsurf", "codex", "orca", "cline", "bb", "openai-sdk", "all"],
    )
    p_conn.add_argument("--write", action="store_true", help="Write directly into the client's config file (with .bak backup)")

    p_ws = sub.add_parser("workspace", help="Manage optional read-only project folders visible to ChatGPT Dot")
    p_ws.add_argument("action", choices=["list", "add", "remove"])
    p_ws.add_argument("path", nargs="?", default="")

    p_serve = sub.add_parser("serve", help="Run the unified gateway server")
    p_serve.add_argument("--host", default=None)
    p_serve.add_argument("--port", type=int, default=None)
    p_serve.add_argument("--require-mcp-auth", action="store_true", help="Require Bearer auth on /mcp too")
    p_serve.add_argument("--allow-shared-quota", action="store_true", help="Disable dot_only_mode guardrail")

    p_up = sub.add_parser("up", help="Start gateway + auto-reconnecting HTTPS tunnel in one command")
    p_up.add_argument("--port", type=int, default=None)
    p_up.add_argument("--allow-shared-quota", action="store_true")
    p_up.add_argument("--open", dest="open_browser", action="store_true", help="Open Dashboard in default browser")
    grp = p_up.add_mutually_exclusive_group(required=False)
    grp.add_argument("--serveo", metavar="SUBDOMAIN", help="Serveo reserved subdomain (e.g. mydot -> mydot.serveousercontent.com)")
    grp.add_argument("--cloudflared", action="store_true", help="Cloudflare Quick Tunnel (trycloudflare.com)")
    grp.add_argument("--tailscale", action="store_true", help="Tailscale Funnel")
    grp.add_argument("--openai-tunnel", metavar="YAML", help="Official OpenAI tunnel-client profile YAML")
    p_up.add_argument("--ssh-key", default=str(Path.home() / ".ssh" / "id_ed25519"), help="SSH key for --serveo")

    p_ask = sub.add_parser("ask", help="Send a prompt (+ files, stdin pipe, or clipboard screenshot) to ChatGPT Dot")
    p_ask.add_argument("prompt", nargs="?", default="", help="Prompt text (pass '-' or --stdin to read piped stdin)")
    p_ask.add_argument("-f", "--file", dest="files", action="append", default=[], help="Attach an image or file (repeatable)")
    p_ask.add_argument("--stdin", action="store_true", help="Also read and append piped stdin content")
    p_ask.add_argument("--clip", action="store_true", help="Attach current OS clipboard screenshot or text")
    p_ask.add_argument("--thread", default="", help="Thread ID to maintain multi-turn conversation memory")
    p_ask.add_argument("--opinion", choices=sorted(OPINION_FOCUS_PROMPTS.keys()), default="", help="Ask for a structured second opinion")
    p_ask.add_argument("--save-dir", type=Path, default=None, help="Save any artifact files returned by Dot into this directory")
    p_ask.add_argument("--env", default="pure_reasoning", choices=["auto", "cloud_computer", "cloud_browser", "local", "pure_reasoning"])
    p_ask.add_argument("--async", dest="is_async", action="store_true", help="Return request_id immediately")
    p_ask.add_argument("--timeout", type=int, default=300)

    p_chat = sub.add_parser("chat", help="Interactive multi-turn terminal chat with ChatGPT Dot")
    p_chat.add_argument("--thread", default="", help="Thread ID (auto-generated if omitted)")
    p_chat.add_argument("--save-dir", type=Path, default=None, help="Directory to save returned artifacts")

    p_exp = sub.add_parser("export", help="Export a request_id or thread_id to Markdown")
    p_exp.add_argument("target", help="request_id (req_...) or thread_id")
    p_exp.add_argument("--out", type=Path, default=None, help="Write Markdown to file instead of stdout")

    sub.add_parser("mcp-stdio", help="Run stdio MCP bridge for Claude Desktop, Cursor, Windsurf, Orca, Cline")

    p_status = sub.add_parser("status", help="Show gateway health or specific request_id")
    p_status.add_argument("request_id", nargs="?")

    sub.add_parser("subs", help="List active ChatGPT Dot webhook subscriptions")

    p_cancel = sub.add_parser("cancel", help="Cancel a pending request_id")
    p_cancel.add_argument("request_id")

    p_bb = sub.add_parser("init-bb", help="Write bridge-data/dot.json for BB dot-launcher plugin")
    p_bb.add_argument("--bb-dir", type=Path, default=DEFAULT_BB_BRIDGE_DIR)
    p_bb.add_argument("--subscription-id", default="")

    sub.add_parser("doctor", help="Check local gateway, live public tunnel, subscriptions, autostart, and clients")
    sub.add_parser("stop", help="Gracefully stop the running local dot-omni gateway & tunnel (avoids Serveo 502 locks)")

    args = parser.parse_args(argv)
    home: Path = args.home
    cmd = args.cmd or "start"

    if cmd == "init":
        cfg = ensure_config(home, port=args.port)
        print(f"Config ready: {config_path(home)}")
        print(f"Gateway URL : http://{cfg['host']}:{cfg['port']}")
        print(f"Dot MCP URL : http://{cfg['host']}:{cfg['port']}/dot/mcp")
        print(f"Client MCP  : http://{cfg['host']}:{cfg['port']}/mcp")
        print(f"OpenAI API  : http://{cfg['host']}:{cfg['port']}/v1/chat/completions")
        return 0

    cfg = ensure_config(home)

    if cmd == "start":
        host = cfg.get("host", "127.0.0.1")
        port = int(cfg.get("port", 8765))
        no_open = bool(getattr(args, "no_open", False))
        running = _check_already_running(host, port)
        if running:
            print(f"dot-omni v{running.get('version')} is already running at http://{host}:{port}/ (active_subs={running.get('active_subscriptions')})")
            if not no_open:
                try:
                    webbrowser.open(f"http://{host}:{port}/")
                except Exception:
                    pass
            return 0
        if not cfg.get("tunnel"):
            rc = run_setup_wizard(home, config_path(home), cfg)
            if rc != 0:
                return rc
            cfg = ensure_config(home)
        if cfg.get("tunnel"):
            return main(["--home", str(home), "up"] + ([] if no_open else ["--open"]))
        return main(["--home", str(home), "serve"])

    if cmd == "setup":
        return run_setup_wizard(home, config_path(home), cfg)

    if cmd == "autostart":
        return manage_autostart(args.action, home, cfg)

    if cmd == "connect":
        return connect_client(args.client, cfg, write=args.write)

    if cmd == "workspace":
        roots = list(cfg.get("workspace_roots") or [])
        if args.action == "list":
            if not roots:
                print("Workspace read-only access is DISABLED (no directories mounted).")
                print("Enable for a project: dot-omni workspace add <path>")
            else:
                print("Mounted read-only workspace roots:")
                for r in roots:
                    print(f"  - {r}")
            return 0
        if not args.path:
            raise RuntimeError("Provide a directory path: dot-omni workspace add <dir>")
        target = str(Path(args.path).expanduser().resolve())
        if args.action == "add":
            if not Path(target).is_dir():
                raise RuntimeError(f"Directory does not exist: {target}")
            if target not in roots:
                roots.append(target)
                cfg["workspace_roots"] = roots
                _save_config(home, cfg)
            print(f"Added read-only workspace root: {target}")
            if _check_already_running(cfg.get("host", "127.0.0.1"), int(cfg.get("port", 8765))):
                try:
                    _api(cfg, "/api/workspace", {"action": "add", "path": target})
                    print("Live gateway updated immediately (no restart needed). Refresh the MCP connector in ChatGPT if this is your first mounted folder.")
                except Exception:
                    print("Restart dot-omni so Dot sees dot_workspace_list / dot_workspace_read / dot_workspace_search.")
            else:
                print("Start dot-omni so Dot sees dot_workspace_list / dot_workspace_read / dot_workspace_search.")
            return 0
        # remove
        roots = [r for r in roots if r != target and r != args.path]
        cfg["workspace_roots"] = roots
        _save_config(home, cfg)
        print(f"Removed workspace root: {args.path}")
        if _check_already_running(cfg.get("host", "127.0.0.1"), int(cfg.get("port", 8765))):
            try:
                _api(cfg, "/api/workspace", {"action": "remove", "path": args.path})
                print("Live gateway updated immediately.")
            except Exception:
                pass
        return 0

    def _start_pruner(store: Store, retention_days: int) -> threading.Event:
        stop_ev = threading.Event()
        def _loop():
            while not stop_ev.is_set():
                try:
                    store.prune_old_attachments(retention_days)
                except Exception:
                    pass
                stop_ev.wait(6 * 3600)
        threading.Thread(target=_loop, daemon=True).start()
        return stop_ev

    if cmd == "stop":
        host = cfg.get("host", "127.0.0.1")
        port = int(cfg.get("port", 8765))
        if not _check_already_running(host, port):
            print(f"dot-omni is not running on http://{host}:{port}/.")
            return 0
        try:
            _api(cfg, "/api/shutdown", {}, timeout=5)
        except Exception as exc:
            print(f"Could not request graceful shutdown ({exc}).", file=sys.stderr)
            return 1
        for _ in range(25):
            time.sleep(0.2)
            if not _check_already_running(host, port):
                print("dot-omni stopped cleanly (SSH tunnel closed gracefully).")
                return 0
        print("Shutdown signal sent; gateway is still exiting.")
        return 0

    if cmd == "up":
        host = cfg.get("host", "127.0.0.1")
        port = args.port or int(cfg.get("port", 8765))
        running = _check_already_running(host, port)
        if running:
            print(f"dot-omni v{running.get('version')} is ALREADY running on http://{host}:{port}/ — nothing to launch.")
            return 0
        dot_only = bool(cfg.get("dot_only_mode", True)) and not args.allow_shared_quota
        secret_path = str(cfg.get("dot_secret_path") or "")
        saved_tunnel = cfg.get("tunnel") if isinstance(cfg.get("tunnel"), dict) else {}
        use_serveo = args.serveo or (saved_tunnel.get("serveo") if saved_tunnel.get("mode") == "serveo" else None)
        use_cf = args.cloudflared or (not use_serveo and saved_tunnel.get("mode") == "cloudflared")
        use_ts = args.tailscale or (not use_serveo and not use_cf and saved_tunnel.get("mode") == "tailscale")
        use_oai = args.openai_tunnel or (saved_tunnel.get("openai_tunnel") if saved_tunnel.get("mode") == "openai-tunnel" else None)
        if not any((use_serveo, use_cf, use_ts, use_oai)):
            raise RuntimeError("No tunnel selected. Run `dot-omni setup` once or pass --serveo / --tailscale / --cloudflared / --openai-tunnel.")
        ssh_key = args.ssh_key if args.serveo else str(saved_tunnel.get("ssh_key") or args.ssh_key)

        pub_base = derive_public_base_url(cfg)
        tunnel_mode = "serveo" if use_serveo else ("cloudflared" if use_cf else ("tailscale" if use_ts else "openai-tunnel"))
        if use_serveo and not pub_base:
            sub_domain = use_serveo if "." in use_serveo else f"{use_serveo}.serveousercontent.com"
            pub_base = f"https://{sub_domain}"

        store = Store(cfg["db_path"])
        prune_stop = _start_pruner(store, int(cfg.get("attachment_retention_days", 7)))
        broker = EventsBroker(store, dot_only_mode=dot_only)
        stop_ev = threading.Event()
        proc_box: list[subprocess.Popen | None] = [None]

        def _graceful_stop(*_a):
            stop_ev.set()
            p = proc_box[0]
            if p and p.poll() is None:
                try:
                    p.terminate()
                except Exception:
                    pass

        app = GatewayApp(
            store,
            broker,
            cfg["api_key"],
            dot_only_mode=dot_only,
            dot_secret_path=secret_path,
            public_base_url=pub_base,
            tunnel_mode=tunnel_mode,
            workspace_roots=list(cfg.get("workspace_roots") or []),
            config_file=config_path(home),
            on_shutdown=_graceful_stop,
        )
        try:
            signal.signal(signal.SIGTERM, _graceful_stop)
        except Exception:
            pass
        try:
            httpd = make_server(app, host=host, port=port)
        except OSError as exc:
            prune_stop.set()
            store.close()
            raise RuntimeError(
                f"Port {port} on {host} is already in use ({exc}). "
                f"Choose another port with `dot-omni up --port {port + 1}` or update 'port' in {config_path(home)}."
            ) from None
        srv_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        srv_thread.start()
        print(f"dot-omni {__version__} listening on http://{host}:{port} (dot_only_mode={dot_only})", flush=True)
        print(f"  Dashboard : http://{host}:{port}/", flush=True)
        if getattr(args, "open_browser", False):
            try:
                webbrowser.open(f"http://{host}:{port}/")
            except Exception:
                pass
        if use_serveo:
            sub_domain = use_serveo if "." in use_serveo else f"{use_serveo}.serveousercontent.com"
            print(f"  ChatGPT MCP URL : https://{sub_domain}/dot/mcp/{secret_path}", flush=True)
            ssh_bin = shutil.which("ssh") or "ssh"
            cmd_list = [
                ssh_bin, "-N", "-T",
                "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=NUL" if os.name == "nt" else "UserKnownHostsFile=/dev/null",
                "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=3",
                "-o", "ExitOnForwardFailure=yes", "-o", "ConnectTimeout=15",
                "-R", f"{sub_domain}:80:{host}:{port}", "serveo.net",
            ]
            if Path(ssh_key).is_file():
                cmd_list[1:1] = ["-i", ssh_key, "-o", "IdentitiesOnly=yes"]
        elif use_cf:
            cf_bin = shutil.which("cloudflared") or r"C:\Program Files (x86)\cloudflared\cloudflared.exe"
            print(f"  Append secret path to printed trycloudflare URL : /dot/mcp/{secret_path}", flush=True)
            cmd_list = [cf_bin, "tunnel", "--url", f"http://{host}:{port}", "--protocol", "http2", "--no-autoupdate"]
        elif use_ts:
            ts_bin = shutil.which("tailscale") or "tailscale"
            print(f"  Append secret path to your *.ts.net URL : /dot/mcp/{secret_path}", flush=True)
            cmd_list = [ts_bin, "funnel", str(port)]
        else:
            tc_bin = shutil.which("tunnel-client") or "tunnel-client"
            cmd_list = [tc_bin, "run", "--profile-file", str(use_oai)]

        backoff = 3
        try:
            while not stop_ev.is_set():
                print(f"[dot-omni up] Launching tunnel: {' '.join(cmd_list)}", flush=True)
                started = time.monotonic()
                proc = subprocess.Popen(cmd_list, stdin=subprocess.DEVNULL)
                proc_box[0] = proc
                while proc.poll() is None and not stop_ev.is_set():
                    stop_ev.wait(0.3)
                if stop_ev.is_set():
                    break
                rc = proc.returncode
                if time.monotonic() - started >= 15.0:
                    backoff = 3
                print(f"[dot-omni up] Tunnel exited ({rc}); reconnecting in {backoff}s...", flush=True)
                stop_ev.wait(backoff)
                backoff = min(15, backoff + 3)
        except KeyboardInterrupt:
            print("\nStopping dot-omni + tunnel...", flush=True)
        finally:
            stop_ev.set()
            p = proc_box[0]
            if p and p.poll() is None:
                try:
                    p.terminate()
                    p.wait(timeout=3)
                except Exception:
                    try:
                        p.kill()
                    except Exception:
                        pass
            prune_stop.set()
            httpd.shutdown()
            httpd.server_close()
            store.close()
        return 0

    if cmd == "serve":
        host = args.host or cfg.get("host", "127.0.0.1")
        port = args.port or int(cfg.get("port", 8765))
        if host not in ("127.0.0.1", "::1", "localhost"):
            raise RuntimeError("Security guardrail: dot-omni only binds to loopback (127.0.0.1). Expose /dot/mcp/<secret> via Serveo/Tailscale/Cloudflare or OpenAI tunnel-client.")
        running = _check_already_running(host, port)
        if running:
            print(f"dot-omni v{running.get('version')} is ALREADY running on http://{host}:{port}/.")
            return 0
        dot_only = bool(cfg.get("dot_only_mode", True)) and not args.allow_shared_quota
        secret_path = str(cfg.get("dot_secret_path") or "")
        saved_tunnel = cfg.get("tunnel") if isinstance(cfg.get("tunnel"), dict) else {}
        store = Store(cfg["db_path"])
        prune_stop = _start_pruner(store, int(cfg.get("attachment_retention_days", 7)))
        broker = EventsBroker(store, dot_only_mode=dot_only)
        httpd_box: list = [None]

        def _stop_serve(*_a):
            h = httpd_box[0]
            if h is not None:
                try:
                    h.shutdown()
                except Exception:
                    pass

        app = GatewayApp(
            store,
            broker,
            cfg["api_key"],
            allow_unauth_client_mcp=not args.require_mcp_auth,
            dot_only_mode=dot_only,
            dot_secret_path=secret_path,
            public_base_url=derive_public_base_url(cfg),
            tunnel_mode=str(saved_tunnel.get("mode") or ""),
            workspace_roots=list(cfg.get("workspace_roots") or []),
            config_file=config_path(home),
            on_shutdown=_stop_serve,
        )
        try:
            httpd = make_server(app, host=host, port=port)
            httpd_box[0] = httpd
        except OSError as exc:
            prune_stop.set()
            store.close()
            raise RuntimeError(
                f"Port {port} on {host} is already in use ({exc}). "
                f"Choose another port with `dot-omni serve --port {port + 1}` or update 'port' in {config_path(home)}."
            ) from None
        print(f"dot-omni {__version__} listening on http://{host}:{port} (dot_only_mode={dot_only})", flush=True)
        print(f"  Dot MCP (public tunnel path) : /dot/mcp/{secret_path}", flush=True)
        print(f"  Dot MCP (local / OAI tunnel) : http://{host}:{port}/dot/mcp", flush=True)
        print(f"  Client MCP (BB/Orca/etc)     : http://{host}:{port}/mcp", flush=True)
        print(f"  OpenAI API                   : http://{host}:{port}/v1/chat/completions", flush=True)
        print(f"  Dashboard                    : http://{host}:{port}/", flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nStopping dot-omni...", flush=True)
        finally:
            prune_stop.set()
            httpd.server_close()
            store.close()
        return 0

    if cmd == "subs":
        res = _api(cfg, "/api/subscriptions")
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if cmd == "status":
        if args.request_id:
            res = _api(cfg, f"/api/messages/{urllib.parse.quote(args.request_id, safe='')}")
        else:
            res = _api(cfg, "/api/tasks")
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if cmd == "cancel":
        res = _api(cfg, f"/api/messages/{urllib.parse.quote(args.request_id, safe='')}/cancel", {})
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if cmd == "mcp-stdio":
        mcp_url = f"http://{cfg['host']}:{cfg['port']}/mcp"
        return run_stdio_bridge(mcp_url, cfg.get("api_key", ""))

    if cmd == "ask":
        atts = _load_file_attachments(args.files)
        piped = ""
        want_stdin = bool(args.stdin) or args.prompt == "-" or (not args.prompt and not args.files and not args.clip and not sys.stdin.isatty())
        if want_stdin and not sys.stdin.isatty():
            piped = sys.stdin.read().strip()
        prompt = ("" if args.prompt == "-" else args.prompt).strip()
        if args.clip:
            clip_txt, clip_img = grab_clipboard()
            if clip_img:
                atts.append(clip_img)
                print("[dot] Attached screenshot from clipboard.", file=sys.stderr, flush=True)
            elif clip_txt:
                piped = (piped + "\n\n" + clip_txt).strip() if piped else clip_txt
                print(f"[dot] Attached {len(clip_txt)} chars of text from clipboard.", file=sys.stderr, flush=True)
            else:
                print("[dot] Clipboard is empty or unsupported format.", file=sys.stderr, flush=True)
        if piped:
            prompt = f"{prompt}\n\n---\n{piped}" if prompt else piped
        if not prompt and atts:
            prompt = "Inspect the attached files/screenshots."
        if not prompt:
            raise RuntimeError("Provide a prompt, pipe stdin, or pass --file / --clip.")
        if args.opinion:
            lens = OPINION_FOCUS_PROMPTS[args.opinion]
            prompt = (
                f"Independent Second Opinion ({args.opinion.upper()})\n"
                f"Focus: {lens}\n"
                "Format concisely: 1) Verdict, 2) Top Issues/Blind Spots, 3) Concrete Improvements.\n\n"
                + prompt
            )
        rc, res = _dispatch_and_wait(
            cfg,
            prompt,
            attachments=atts,
            thread_id=args.thread,
            include_history=bool(args.thread),
            env=args.env,
            is_async=args.is_async,
            timeout=args.timeout,
            save_dir=args.save_dir,
        )
        if args.is_async:
            print(json.dumps({"request_id": res["request_id"], "delivery_status": res["delivery_status"]}, ensure_ascii=False))
            return 0
        if rc == 0:
            print(res["reply"])
            return 0
        if rc == 1:
            print("Cancelled.", file=sys.stderr)
            return 1
        print(f"Timed out waiting for {res['request_id']}. Check: dot-omni status {res['request_id']}", file=sys.stderr)
        return 2

    if cmd == "chat":
        thread_id = args.thread.strip() or f"cli_{secrets.token_hex(3)}"
        pending_atts: list[dict] = []
        print(f"dot-omni interactive chat · thread='{thread_id}'")
        print("Commands: /attach <path> | /clip | /new [thread] | /history | /export <file.md> | /quit")
        while True:
            try:
                line = input(f"\n[{thread_id}]> ").strip()
            except (EOFError, KeyboardInterrupt):
                print("\nBye.")
                return 0
            if not line:
                continue
            if line in ("/quit", "/exit"):
                return 0
            if line.startswith("/attach "):
                fp = line[8:].strip().strip('"')
                try:
                    pending_atts.extend(_load_file_attachments([fp]))
                    print(f"Attached {Path(fp).name} (queued: {len(pending_atts)})")
                except Exception as exc:
                    print(f"Attach error: {exc}")
                continue
            if line == "/clip":
                ct, ci = grab_clipboard()
                if ci:
                    pending_atts.append(ci)
                    print(f"Attached clipboard screenshot (queued: {len(pending_atts)})")
                elif ct:
                    print(f"Clipboard text ready ({len(ct)} chars) — send it or type a prompt.")
                    line = ct
                else:
                    print("Clipboard is empty.")
                    continue
            if line.startswith("/new"):
                parts = line.split(None, 1)
                thread_id = parts[1].strip() if len(parts) > 1 else f"cli_{secrets.token_hex(3)}"
                pending_atts.clear()
                print(f"Switched to thread '{thread_id}'.")
                continue
            if line == "/history":
                h = _api(cfg, f"/api/threads/{urllib.parse.quote(thread_id, safe='')}")
                for idx, t in enumerate(h.get("turns") or [], 1):
                    print(f"--- Turn {idx} ({t['request_id']}) ---\nYou: {t['prompt'][:200]}\nDot: {(t['reply'] or '')[:300]}")
                continue
            if line.startswith("/export "):
                out_p = Path(line[8:].strip().strip('"'))
                h = _api(cfg, f"/api/threads/{urllib.parse.quote(thread_id, safe='')}")
                md = _render_markdown_export(f"Dot Thread: {thread_id}", h.get("turns") or [])
                out_p.write_text(md, encoding="utf-8")
                print(f"Exported to {out_p}")
                continue
            rc, res = _dispatch_and_wait(
                cfg,
                line,
                attachments=pending_atts,
                thread_id=thread_id,
                include_history=True,
                source="cli-chat",
                save_dir=args.save_dir,
            )
            pending_atts.clear()
            if rc == 0:
                print(f"\nDot:\n{res['reply']}")
            else:
                print(f"\n[dot] Request {res.get('request_id')} did not finish (code={rc}).")

    if cmd == "export":
        store = Store(cfg["db_path"])
        try:
            if args.target.startswith("req_"):
                t = store.get_task(args.target)
                if not t:
                    raise RuntimeError(f"Task not found: {args.target}")
                md = _render_markdown_export(f"Dot Task {t['request_id']}", [t])
            else:
                turns = store.get_thread_history(args.target, limit=100)
                if not turns:
                    raise RuntimeError(f"No turns found for thread: {args.target}")
                md = _render_markdown_export(f"Dot Thread: {args.target}", turns)
        finally:
            store.close()
        if args.out:
            args.out.write_text(md, encoding="utf-8")
            print(f"Exported Markdown to {args.out}")
        else:
            print(md)
        return 0

    if cmd == "init-bb":
        sub_id = args.subscription_id.strip()
        if not sub_id:
            store = Store(cfg["db_path"])
            try:
                subs = store.active_subscriptions(channel=cfg.get("channel", DEFAULT_CHANNEL))
            finally:
                store.close()
            if not subs:
                raise RuntimeError("No active ChatGPT Dot subscription on channel 'bb-dot' yet. Subscribe Dot first, then re-run dot-omni init-bb.")
            sub_id = subs[0]["id"]
        args.bb_dir.mkdir(parents=True, exist_ok=True)
        out = args.bb_dir / "dot.json"
        out.write_text(json.dumps({"api_key": cfg["api_key"], "subscription_id": sub_id}, indent=2) + "\n", encoding="utf-8")
        _chmod_private(out, 0o600)
        print(f"BB dot-launcher configured: {out} (subscription_id={sub_id})")
        print("Verify with: bb provider models personal-dot")
        return 0

    if cmd == "doctor":
        env = detect_environment()
        print(f"dot-omni v{__version__} · OS={env['os']} · Python={env['python']}")
        print(f"Config   : {config_path(home)}")
        print(f"Autostart: {autostart_status_text(str(cfg.get('autostart_task_name') or 'DotOmni'))}")
        print(f"Extras   : Pillow={'yes' if env['pillow'] else 'no'}, PDF={'yes' if (env['pymupdf'] or env['pypdf']) else 'no'}")
        print(f"Clients  : {', '.join(env['clients']) or 'none detected'}")
        roots = cfg.get("workspace_roots") or []
        print(f"Workspace: {len(roots)} read-only root(s)" + (f" ({', '.join(roots)})" if roots else " (disabled)"))

        store = Store(cfg["db_path"])
        try:
            subs = store.public_subscriptions()
            st = store.stats()
        finally:
            store.close()
        print(f"DB stats : tasks={st['tasks_total']}, threads={st['threads_total']}, attachments={st['attachments_count']} ({st['attachments_bytes'] // 1024} KB), db={st['db_bytes'] // 1024} KB")
        print(f"Active DB subscriptions: {len(subs)}")
        for s in subs:
            warn = " [EXPIRING SOON!]" if s.get("expiring_soon") else ""
            print(f"  - {s['id']} channel={s['channel']} host={s['callback_host']} expires={s['expires_at']} ({s.get('expires_in_hours')}h){warn} err={s['last_error']}")
        try:
            h = _api(cfg, "/health", timeout=3)
            print(f"Live server: UP (v{h.get('version')}, dot_only={h.get('dot_only_mode')}, active_subs={h.get('active_subscriptions')})")
        except RuntimeError as exc:
            print(f"Live server: DOWN ({exc})")
        pub_base = derive_public_base_url(cfg)
        if pub_base and cfg.get("dot_secret_path"):
            pub_url = f"{pub_base}/dot/mcp/{cfg['dot_secret_path']}"
            probe = probe_public_tunnel(pub_url)
            if probe["ok"]:
                print(f"Public HTTPS tunnel: REACHABLE ({probe['latency_ms']}ms, server=v{probe.get('server_version')})")
            else:
                print(f"Public HTTPS tunnel: FAILED ({probe.get('error')})")
        else:
            print("Public HTTPS tunnel: NOT CONFIGURED in config.json (run `dot-omni setup`)")
        bb_dot = DEFAULT_BB_BRIDGE_DIR / "dot.json"
        print(f"BB dot-launcher dot.json: {'PRESENT' if bb_dot.exists() else 'NOT SET (run dot-omni init-bb after Dot subscribes)'}")
        return 0

    return 0

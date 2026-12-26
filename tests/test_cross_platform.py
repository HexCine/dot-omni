"""Cross-platform (Windows / macOS / Linux), zero-dependency, concurrency,
and CLI edge-case tests for dot-omni.
"""
from __future__ import annotations

import base64
import concurrent.futures
import io
import json
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from unittest.mock import patch

from dot_omni.attachments import MAX_OFFICE_XML_ENTRY_BYTES, attachment_to_mcp_content, extract_office_text, normalize_attachments
from dot_omni.cli import ensure_config, main as cli_main
from dot_omni.dashboard import render_dashboard
from dot_omni.mcp_events import (
    CallbackError,
    EVENT_TASK_CREATED,
    MAX_EVENT_BYTES,
    EventsBroker,
    _bounded_event,
    _resolved_address_allowed,
    https_post,
)
from dot_omni.mcp_stdio import run_stdio_bridge
from dot_omni.server import GatewayApp, make_server, probe_public_tunnel
from dot_omni.setup_wizard import connect_client, manage_autostart
from dot_omni.store import Store
from dot_omni.workspace import WorkspaceSandbox


def _http_json(url: str, body=None, headers=None, timeout: int = 10):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    hdrs = {"Content-Type": "application/json", **(headers or {})}
    req = urllib.request.Request(url, data=data, headers=hdrs, method="POST" if body is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
        return r.status, (json.loads(raw.decode("utf-8")) if raw else None)


class CrossPlatformTests(unittest.TestCase):
    def test_zero_optional_dependencies_graceful_fallback(self):
        """Even on bare Python without Pillow, PyMuPDF, or pypdf, images/PDF/Office must never crash."""
        blocked = {"PIL": None, "PIL.Image": None, "fitz": None, "pypdf": None}
        # >1.2 MB fake PNG payload + minimal fake PDF + valid ODT
        big_png = b"\x89PNG\r\n\x1a\n" + (b"\x00" * 1_300_000)
        fake_pdf = b"%PDF-1.4\n1 0 obj<<>>endobj\n%%EOF"
        odt_buf = io.BytesIO()
        with zipfile.ZipFile(odt_buf, "w") as zf:
            zf.writestr("content.xml", "<office:document-content xmlns:office='urn:x'><p>ODT body text</p></office:document-content>")

        with patch.dict(sys.modules, blocked):
            atts = normalize_attachments([
                {"name": "4k.png", "mime_type": "image/png", "data_base64": base64.b64encode(big_png).decode("ascii")},
                {"name": "scan.pdf", "mime_type": "application/pdf", "data_base64": base64.b64encode(fake_pdf).decode("ascii")},
                {"name": "note.odt", "mime_type": "application/vnd.oasis.opendocument.text", "data_base64": base64.b64encode(odt_buf.getvalue()).decode("ascii")},
            ])
            self.assertEqual(len(atts), 3)
            # PNG passes through untouched without Pillow
            self.assertEqual(atts[0]["mime_type"], "image/png")

            for idx, a in enumerate(atts):
                blocks = attachment_to_mcp_content({
                    "id": f"att_{idx}",
                    "request_id": "req_test",
                    "name": a["name"],
                    "mime_type": a["mime_type"],
                    "size_bytes": a["size_bytes"],
                    "data_b64": a["data_base64"],
                })
                self.assertTrue(blocks)
            odt_blocks = attachment_to_mcp_content({
                "id": "att_2",
                "request_id": "req_test",
                "name": "note.odt",
                "mime_type": "application/vnd.oasis.opendocument.text",
                "size_bytes": atts[2]["size_bytes"],
                "data_b64": atts[2]["data_base64"],
            })
            self.assertIn("ODT body text", odt_blocks[0]["text"])

    def test_macos_plist_and_linux_systemd_quoting_with_spaces_and_ampersands(self):
        with tempfile.TemporaryDirectory() as td:
            fake_home = Path(td) / "User R&D Home"
            fake_home.mkdir()
            dot_home = fake_home / ".dot-omni"
            dot_home.mkdir()
            cfg = {"tunnel": {"mode": "serveo", "serveo": "demo.serveousercontent.com"}}
            tricky_root = str(fake_home / "My Apps & Tools" / "dot-omni")

            # macOS LaunchAgent must produce valid XML even with '&' and spaces!
            with (
                patch("dot_omni.setup_wizard.platform.system", return_value="Darwin"),
                patch("dot_omni.setup_wizard.Path.home", return_value=fake_home),
                patch("dot_omni.setup_wizard._repo_root", return_value=tricky_root),
            ):
                rc = manage_autostart("install", dot_home, cfg)
                self.assertEqual(rc, 0)
                plist_path = fake_home / "Library/LaunchAgents/io.dot-omni.agent.plist"
                raw_xml = plist_path.read_text(encoding="utf-8")
                parsed = ET.fromstring(raw_xml)  # raises ParseError if XML escaping failed
                self.assertIn("My Apps &amp; Tools", raw_xml)
                self.assertIsNotNone(parsed)

            # Linux systemd unit must quote POSIX paths containing spaces!
            linux_root = "/home/user R&D/My Apps & Tools/dot-omni"
            with (
                patch("dot_omni.setup_wizard.platform.system", return_value="Linux"),
                patch("dot_omni.setup_wizard.Path.home", return_value=fake_home),
                patch("dot_omni.setup_wizard._repo_root", return_value=linux_root),
            ):
                rc = manage_autostart("install", dot_home, cfg)
                self.assertEqual(rc, 0)
                unit_path = fake_home / ".config/systemd/user/dot-omni.service"
                unit_txt = unit_path.read_text(encoding="utf-8")
                self.assertIn(f'WorkingDirectory="{linux_root}"', unit_txt)
                self.assertIn(f'Environment="PYTHONPATH={linux_root}"', unit_txt)
                self.assertIn('ExecStart="', unit_txt)

    def test_connect_client_writes_safely_with_backups_and_empty_files(self):
        with tempfile.TemporaryDirectory() as td:
            fake_home = Path(td)
            cfg = {"host": "127.0.0.1", "port": 8765, "api_key": "domni_demo"}

            # 1) Empty existing Cursor mcp.json must not crash json.loads!
            cursor_cfg = fake_home / ".cursor" / "mcp.json"
            cursor_cfg.parent.mkdir(parents=True)
            cursor_cfg.write_text("   \n", encoding="utf-8")
            with patch("dot_omni.setup_wizard.Path.home", return_value=fake_home):
                self.assertEqual(connect_client("cursor", cfg, write=True), 0)
                self.assertEqual(connect_client("windsurf", cfg, write=True), 0)
                # Codex TOML: create, preserve existing content, and verify idempotency on second run
                codex_toml = fake_home / ".codex" / "config.toml"
                codex_toml.parent.mkdir(parents=True)
                codex_toml.write_text('model = "gpt-5"\n', encoding="utf-8")
                self.assertEqual(connect_client("codex", cfg, write=True), 0)
                self.assertEqual(connect_client("codex", cfg, write=True), 0)

            parsed_cursor = json.loads(cursor_cfg.read_text(encoding="utf-8"))
            self.assertIn("chatgpt-dot", parsed_cursor["mcpServers"])
            self.assertIn("PYTHONPATH", parsed_cursor["mcpServers"]["chatgpt-dot"]["env"])
            self.assertTrue((fake_home / ".cursor" / "mcp.json.bak").exists())

            ws_parsed = json.loads((fake_home / ".codeium" / "windsurf" / "mcp_config.json").read_text(encoding="utf-8"))
            self.assertIn("chatgpt-dot", ws_parsed["mcpServers"])

            toml_txt = (fake_home / ".codex" / "config.toml").read_text(encoding="utf-8")
            self.assertIn('model = "gpt-5"', toml_txt)
            self.assertEqual(toml_txt.count("[mcp_servers.chatgpt-dot]"), 1)

    def test_concurrency_stress_and_large_event_truncation(self):
        # Oversized 300 KB prompt must stay strictly <= MAX_EVENT_BYTES
        huge_task = {
            "request_id": "req_huge",
            "channel": "bb-dot",
            "prompt": "X" * 300_000,
            "updated_at": time.time(),
            "attachments": [],
        }
        _, body = _bounded_event(huge_task)
        self.assertLessEqual(len(body), MAX_EVENT_BYTES)
        self.assertIn(b"dot_get_task", body)

        # 12 concurrent requests against SQLite WAL + ThreadingHTTPServer
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "stress.sqlite3")
            sec = "whsec_" + base64.b64encode(b"S" * 32).decode("ascii")
            dispatched: list[str] = []
            lock = threading.Lock()

            def fake_post(url, raw, hdrs):
                p = json.loads(raw.decode("utf-8"))
                if p.get("type") == "verification":
                    return 200, json.dumps({"challenge": p["challenge"]}).encode("utf-8")
                with lock:
                    dispatched.append(p["data"]["request_id"])
                return 200, b'{"ok":true}'

            broker = EventsBroker(store, post=fake_post, sleep=lambda _: None, dot_only_mode=True)
            app = GatewayApp(store, broker, "domni_stress", dot_only_mode=True, dot_secret_path="sec_stress")
            httpd = make_server(app, host="127.0.0.1", port=0)
            port = httpd.server_address[1]
            base = f"http://127.0.0.1:{port}"
            srv = threading.Thread(target=httpd.serve_forever, daemon=True)
            srv.start()

            stop = threading.Event()

            def replier():
                done = set()
                while not stop.is_set():
                    with lock:
                        todo = [r for r in dispatched if r not in done]
                    for rid in todo:
                        done.add(rid)
                        _http_json(
                            f"{base}/dot/mcp",
                            {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "dot_reply", "arguments": {"request_id": rid, "reply": f"ok:{rid}"}}},
                        )
                    time.sleep(0.02)

            rt = threading.Thread(target=replier, daemon=True)
            rt.start()
            try:
                _http_json(
                    f"{base}/dot/mcp",
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "events/subscribe",
                        "params": {
                            "name": EVENT_TASK_CREATED,
                            "arguments": {"channel": "bb-dot"},
                            "delivery": {"mode": "webhook", "url": "https://callbacks.openai.example/cb", "secret": sec},
                        },
                    },
                )

                def call_one(i: int):
                    _, res = _http_json(
                        f"{base}/mcp",
                        {"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": "dots_ask", "arguments": {"prompt": f"Concurrent #{i}", "thread_id": f"th_{i % 3}", "wait": True, "timeout_seconds": 15}}},
                    )
                    return json.loads(res["result"]["content"][0]["text"])

                with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
                    results = list(pool.map(call_one, range(12)))
                self.assertEqual(len(results), 12)
                self.assertTrue(all(r["reply_status"] == "replied" for r in results))
                self.assertEqual(store.stats()["tasks_total"], 12)
                self.assertEqual(store.stats()["threads_total"], 3)
            finally:
                stop.set()
                rt.join(timeout=2)
                httpd.shutdown()
                httpd.server_close()
                store.close()

    def test_security_limits_port_conflict_and_dashboard_escaping(self):
        # Corrupt base64 and >5 attachments rejected
        with self.assertRaises(ValueError):
            normalize_attachments([{"name": "bad.txt", "data_base64": "!!!not-base64!!!"}])
        with self.assertRaises(ValueError):
            normalize_attachments([{"name": f"f{i}.txt", "data_base64": "QUFB"} for i in range(6)])

        # Dashboard safely escapes </script> in embedded boot JSON
        html_out = render_dashboard("n1", "0.4.0", True, 8765, "sec</script><img src=x>")
        self.assertNotIn("sec</script>", html_out)
        self.assertIn("pythonBin", html_out)
        self.assertIn("repoRoot", html_out)

        # Workspace sandbox blocks Windows backslash traversal and binary files
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "proj"
            root.mkdir()
            (root / "bin.dat").write_bytes(b"ABC\x00DEF")
            sb = WorkspaceSandbox([str(root)])
            with self.assertRaises(ValueError):
                sb.read_file("..\\outside.txt")
            with self.assertRaises(ValueError):
                sb.read_file("bin.dat")

        # Non-loopback bind refused & busy non-dot-omni port gives actionable error
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            with self.assertRaises(RuntimeError) as ctx_bind:
                cli_main(["--home", str(home), "serve", "--host", "0.0.0.0"])
            self.assertIn("loopback", str(ctx_bind.exception).lower())

            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.bind(("127.0.0.1", 0))
            sock.listen(1)
            busy_port = sock.getsockname()[1]
            try:
                with self.assertRaises(RuntimeError) as ctx_port:
                    cli_main(["--home", str(home), "serve", "--port", str(busy_port)])
                self.assertIn("--port", str(ctx_port.exception))
            finally:
                sock.close()

    def test_cli_subprocesses_workspace_export_and_non_tty_stdin(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td) / "home with spaces"
            proj = Path(td) / "sample_repo"
            proj.mkdir()
            repo_root = str(Path(__file__).resolve().parent.parent)

            def run_cli(*cli_args: str, stdin_text: str | None = None):
                return subprocess.run(
                    [sys.executable, "-B", "-X", "utf8", "-m", "dot_omni", "--home", str(home), *cli_args],
                    cwd=repo_root,
                    input=stdin_text,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=15,
                )

            r_ver = run_cli("--version")
            self.assertEqual(r_ver.returncode, 0)
            self.assertIn("dot-omni", r_ver.stdout)

            r_init = run_cli("init", "--port", "19765")
            self.assertEqual(r_init.returncode, 0)

            r_ws_add = run_cli("workspace", "add", str(proj))
            self.assertEqual(r_ws_add.returncode, 0)
            r_ws_ls = run_cli("workspace", "list")
            self.assertIn("sample_repo", r_ws_ls.stdout)
            r_ws_rm = run_cli("workspace", "remove", str(proj))
            self.assertEqual(r_ws_rm.returncode, 0)

            # Seed one task into SQLite and test `dot-omni export`
            cfg = ensure_config(home, port=19765)
            st = Store(cfg["db_path"])
            try:
                t, _ = st.create_task("Export test prompt", thread_id="demo-thread")
                st.complete_task(t["request_id"], "Export test reply")
            finally:
                st.close()

            md_out = Path(td) / "thread.md"
            r_exp = run_cli("export", "demo-thread", "--out", str(md_out))
            self.assertEqual(r_exp.returncode, 0)
            md_txt = md_out.read_text(encoding="utf-8")
            self.assertIn("Export test prompt", md_txt)
            self.assertIn("Export test reply", md_txt)

            # Non-TTY `ask "hello"` must NOT hang waiting on open stdin; it should immediately try HTTP and fail fast (gateway down)
            r_ask = run_cli("ask", "hello")
            self.assertNotEqual(r_ask.returncode, 0)
            self.assertIn("unreachable", (r_ask.stderr + r_ask.stdout).lower())

    def test_mcp_streamable_http_405_jsonrpc_batch_and_malformed_args(self):
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "proto.sqlite3")
            broker = EventsBroker(store, post=lambda *a, **k: (200, b"{}"), sleep=lambda _: None)
            app = GatewayApp(store, broker, "domni_proto", dot_secret_path="sec_proto")
            httpd = make_server(app, host="127.0.0.1", port=0)
            base = f"http://127.0.0.1:{httpd.server_address[1]}"
            srv = threading.Thread(target=httpd.serve_forever, daemon=True)
            srv.start()
            try:
                # 1) GET /mcp MUST return 405 Method Not Allowed (MCP Streamable-HTTP spec)
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    _http_json(f"{base}/mcp")
                self.assertEqual(ctx.exception.code, 405)
                self.assertIn("POST", ctx.exception.headers.get("Allow", ""))
                ctx.exception.close()

                # 2) JSON-RPC 2.0 batch request on /mcp (notification + ping + tools/list)
                st, batch_res = _http_json(
                    f"{base}/mcp",
                    [
                        {"jsonrpc": "2.0", "method": "notifications/initialized"},
                        {"jsonrpc": "2.0", "id": 101, "method": "ping", "params": {}},
                        {"jsonrpc": "2.0", "id": 102, "method": "tools/list", "params": {}},
                    ],
                )
                self.assertEqual(st, 200)
                self.assertIsInstance(batch_res, list)
                self.assertEqual(len(batch_res), 2)
                self.assertEqual(batch_res[0]["id"], 101)
                self.assertEqual(batch_res[1]["id"], 102)

                # Empty batch [] returns JSON-RPC -32600 Invalid Request
                _, empty_batch = _http_json(f"{base}/mcp", [])
                self.assertEqual(empty_batch["error"]["code"], -32600)

                # Non-dict JSON on /api/messages returns HTTP 400 (never closes connection with 0 bytes!)
                with self.assertRaises(urllib.error.HTTPError) as ctx_arr:
                    _http_json(f"{base}/api/messages", ["not", "an", "object"], headers={"Authorization": "Bearer domni_proto"})
                self.assertEqual(ctx_arr.exception.code, 400)
                ctx_arr.exception.close()

                # 3) Malformed tool arguments ("limit": "abc", "arguments": "not-dict") never crash
                st_bad, res_bad = _http_json(
                    f"{base}/mcp",
                    {"jsonrpc": "2.0", "id": 103, "method": "tools/call", "params": {"name": "dots_list", "arguments": {"limit": "not_an_int"}}},
                )
                self.assertEqual(st_bad, 200)
                self.assertIn("tasks", json.loads(res_bad["result"]["content"][0]["text"]))

                st_bad2, res_bad2 = _http_json(
                    f"{base}/mcp",
                    {"jsonrpc": "2.0", "id": 104, "method": "tools/call", "params": {"name": "dots_list", "arguments": "wrong"}},
                )
                self.assertEqual(st_bad2, 200)
                self.assertIn("tasks", json.loads(res_bad2["result"]["content"][0]["text"]))

                # 4) Cyrillic & space-containing thread_id via URL-encoded /api/threads/<tid>
                from urllib.parse import quote
                tricky_tid = "мой проект #1 / UI"
                store.create_task("Привет, проверь макет", thread_id=tricky_tid)
                st_th, res_th = _http_json(
                    f"{base}/api/threads/{quote(tricky_tid, safe='')}",
                    headers={"Authorization": "Bearer domni_proto"},
                )
                self.assertEqual(st_th, 200)
                self.assertEqual(res_th["thread_id"], tricky_tid)
                self.assertEqual(len(res_th["turns"]), 1)

                # 5) mcp-stdio UTF-8 roundtrip with Cyrillic & emoji
                req_line = json.dumps({"jsonrpc": "2.0", "id": 88, "method": "prompts/get", "params": {"name": "ask-dot", "arguments": {"question": "Привет 🚀 — всё ок?"}}}, ensure_ascii=False) + "\n"
                fake_in = io.StringIO(req_line)
                fake_out = io.StringIO()
                with patch("sys.stdin", fake_in), patch("sys.stdout", fake_out):
                    self.assertEqual(run_stdio_bridge(f"{base}/mcp", "domni_proto"), 0)
                self.assertIn("Привет 🚀", fake_out.getvalue())
            finally:
                httpd.shutdown()
                httpd.server_close()
                store.close()

    def test_ssrf_proxy_hostname_guard_selftest_restriction_and_zip_bomb(self):
        # 1) Proxy SSRF guard blocks localhost, internal, and private IP targets BEFORE connecting to proxy
        for blocked_url in (
            "https://localhost/cb",
            "https://api.localhost/cb",
            "https://metadata.google.internal/cb",
            "https://host.docker.internal/cb",
            "https://intranet/cb",
            "https://192.168.1.50/cb",
            "https://127.0.0.1/cb",
        ):
            with self.assertRaises(CallbackError):
                https_post(blocked_url, b"{}", {}, proxy_url="http://127.0.0.1:9")

        # probe_public_tunnel blocks private/localhost URLs too
        self.assertFalse(probe_public_tunnel("https://127.0.0.1:8765/dot/mcp/sec")["ok"])
        self.assertFalse(probe_public_tunnel("https://localhost/dot/mcp/sec")["ok"])

        # Fake-IP TUN compatibility (198.18.0.0/15): allowed ONLY for public domain resolution, NEVER as raw IP literal or LAN
        self.assertTrue(_resolved_address_allowed("198.19.80.221", "connectors.api.openai.com"))
        self.assertFalse(_resolved_address_allowed("198.19.80.221", "198.19.80.221"))
        self.assertFalse(_resolved_address_allowed("198.19.80.221", "localhost"))
        self.assertFalse(_resolved_address_allowed("192.168.1.1", "connectors.api.openai.com"))
        self.assertFalse(_resolved_address_allowed("169.254.169.254", "connectors.api.openai.com"))

        # 2) /dashboard/selftest rejects arbitrary URLs not matching /dot/mcp/<secret>
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "sec.sqlite3")
            broker = EventsBroker(store, post=lambda *a, **k: (200, b"{}"))
            app = GatewayApp(store, broker, "domni_sec", dot_secret_path="real_secret_123")
            httpd = make_server(app, host="127.0.0.1", port=0)
            base = f"http://127.0.0.1:{httpd.server_address[1]}"
            srv = threading.Thread(target=httpd.serve_forever, daemon=True)
            srv.start()
            try:
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    _http_json(
                        f"{base}/dashboard/selftest",
                        {"url": "https://example.com/arbitrary"},
                        headers={"X-Dot-Omni-Nonce": app.dashboard_nonce},
                    )
                self.assertEqual(ctx.exception.code, 400)
                ctx.exception.close()
            finally:
                httpd.shutdown()
                httpd.server_close()
                store.close()

        # 3) Zip-bomb bound: an entry advertising > MAX_OFFICE_XML_ENTRY_BYTES is safely skipped without reading
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("word/document.xml", "<w:document xmlns:w='urn:w'><w:p><w:t> Bomb </w:t></w:p></w:document>")
        raw_zip = buf.getvalue()
        orig_getinfo = zipfile.ZipFile.getinfo

        def fake_getinfo(self_zf, name):
            info = orig_getinfo(self_zf, name)
            info.file_size = MAX_OFFICE_XML_ENTRY_BYTES + 1024
            return info

        with patch.object(zipfile.ZipFile, "getinfo", fake_getinfo):
            self.assertIsNone(extract_office_text("bomb.docx", raw_zip))

    def test_simultaneous_multi_waiters_both_wake_immediately(self):
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "wait.sqlite3")
            broker = EventsBroker(store, post=lambda *a, **k: (200, b"{}"))
            app = GatewayApp(store, broker, "domni_wait", dot_secret_path="sec_wait")
            try:
                task, _ = store.create_task("Shared wait test")
                rid = task["request_id"]
                woke_times: list[float] = []

                def waiter():
                    t0 = time.monotonic()
                    res = app.wait_for_reply(rid, timeout=5.0)
                    if res and res["reply_status"] == "replied":
                        woke_times.append(time.monotonic() - t0)

                t1 = threading.Thread(target=waiter)
                t2 = threading.Thread(target=waiter)
                t1.start()
                t2.start()
                time.sleep(0.08)
                store.complete_task(rid, "Instant wake!")
                app._notify_waiter(rid)
                t1.join(timeout=2)
                t2.join(timeout=2)
                self.assertEqual(len(woke_times), 2)
                # Both concurrent waiters must wake via Event.set() well under the 1.5s poll fallback
                self.assertTrue(all(dt < 0.6 for dt in woke_times), f"Slow wake: {woke_times}")
            finally:
                store.close()


if __name__ == "__main__":
    unittest.main()

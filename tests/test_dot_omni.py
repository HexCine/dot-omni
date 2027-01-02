import base64
import hashlib
import hmac
import json
import secrets
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from dot_omni.mcp_events import EVENT_TASK_CREATED, EventsBroker, EventsError, check_url, public_address, sign
from dot_omni.server import GatewayApp, make_server
from dot_omni.store import Store


def make_secret() -> str:
    return "whsec_" + base64.b64encode(secrets.token_bytes(32)).decode("ascii")


def http_json(url: str, body=None, headers=None, timeout: int = 10):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    hdrs = {"Content-Type": "application/json", **(headers or {})}
    req = urllib.request.Request(url, data=data, headers=hdrs, method="POST" if body is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
        return r.status, (json.loads(raw.decode("utf-8")) if raw else None)


class DotOmniTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "dot_omni.sqlite3"
        self.store = Store(self.db_path)
        self.posted_webhooks = []
        self.secret = make_secret()

        def fake_post(url, body, headers):
            payload = json.loads(body.decode("utf-8"))
            # Verify Standard Webhooks HMAC-SHA256 signature on every single outbound POST!
            expected_sig = sign(self.secret, headers["webhook-id"], headers["webhook-timestamp"], body)
            if not hmac.compare_digest(headers["webhook-signature"], expected_sig):
                return 401, b'{"error":"bad sig"}'
            if payload.get("type") == "verification":
                return 200, json.dumps({"challenge": payload["challenge"]}).encode("utf-8")
            self.posted_webhooks.append((url, payload, headers))
            return 200, b'{"ok":true}'

        self.broker = EventsBroker(self.store, post=fake_post, sleep=lambda _: None, dot_only_mode=True)
        self.api_key = "domni_test_token_12345"
        self.secret_path = "sec_test_path_987654321"
        self.app = GatewayApp(self.store, self.broker, self.api_key, dot_only_mode=True, dot_secret_path=self.secret_path)
        self.httpd = make_server(self.app, host="127.0.0.1", port=0)
        self.port = self.httpd.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.store.close()
        self.tmp.cleanup()

    def _subscribe_dot(self, channel="bb-dot"):
        st, res = http_json(
            f"{self.base}/dot/mcp",
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "events/subscribe",
                "params": {
                    "name": EVENT_TASK_CREATED,
                    "arguments": {"channel": channel},
                    "delivery": {
                        "mode": "webhook",
                        "url": "https://callbacks.openai.example/mcp/events",
                        "secret": self.secret,
                    },
                    "ttlMs": 3600000,
                },
            },
        )
        self.assertEqual(st, 200)
        self.assertIn("result", res)
        return res["result"]["id"]

    def test_ssrf_and_url_validation(self):
        self.assertFalse(public_address("127.0.0.1"))
        self.assertFalse(public_address("10.0.0.1"))
        self.assertFalse(public_address("192.168.1.1"))
        self.assertFalse(public_address("::1"))
        self.assertTrue(public_address("93.184.216.34"))
        for bad in ("http://example.com/cb", "https://user:pass@example.com/cb", "https://example.com/cb#frag"):
            with self.assertRaises(ValueError):
                check_url(bad)

    def test_dot_mcp_initialize_events_and_unsubscribe(self):
        st, init = http_json(f"{self.base}/dot/mcp", {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertEqual(st, 200)
        self.assertIn("events", init["result"]["capabilities"])
        self.assertIn("tools", init["result"]["capabilities"])

        st, listed = http_json(f"{self.base}/dot/mcp", {"jsonrpc": "2.0", "id": 2, "method": "events/list", "params": {}})
        self.assertEqual(listed["result"]["events"][0]["name"], EVENT_TASK_CREATED)

        sub_id = self._subscribe_dot()
        self.assertTrue(sub_id.startswith("sub_"))

        # Unsubscribe cleanly
        st, unsub = http_json(
            f"{self.base}/dot/mcp",
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "events/unsubscribe",
                "params": {
                    "name": EVENT_TASK_CREATED,
                    "arguments": {"channel": "bb-dot"},
                    "delivery": {"mode": "webhook", "url": "https://callbacks.openai.example/mcp/events"},
                },
            },
        )
        self.assertEqual(unsub["result"], {})
        self.assertEqual(len(self.store.active_subscriptions()), 0)

    def test_bb_dot_launcher_api_roundtrip(self):
        sub_id = self._subscribe_dot("bb-dot")
        auth = {"Authorization": "Bearer " + self.api_key}

        # Unauthorized request must fail with 401
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            http_json(f"{self.base}/api/subscriptions")
        self.assertEqual(ctx.exception.code, 401)
        ctx.exception.close()

        # BB dot-launcher transport.mjs flow: GET /api/subscriptions -> POST /api/messages -> poll GET /api/messages/<id>
        st, subs = http_json(f"{self.base}/api/subscriptions", headers=auth)
        self.assertEqual(st, 200)
        self.assertEqual(subs["subscriptions"][0]["id"], sub_id)
        self.assertEqual(subs["subscriptions"][0]["channel"], "bb-dot")

        st, msg = http_json(
            f"{self.base}/api/messages",
            {"channel": "bb-dot", "subscription_id": sub_id, "idempotency_key": "idem-1", "text": "Hello Dot from BB"},
            headers=auth,
        )
        self.assertEqual(st, 200)
        rid = msg["request_id"]
        self.assertEqual(msg["subscription_id"], sub_id)
        self.assertEqual(msg["reply_status"], "pending")

        # Idempotent retry returns the same request_id
        _, msg2 = http_json(
            f"{self.base}/api/messages",
            {"channel": "bb-dot", "subscription_id": sub_id, "idempotency_key": "idem-1", "text": "Hello Dot from BB"},
            headers=auth,
        )
        self.assertEqual(msg2["request_id"], rid)

        # Wait briefly for async webhook dispatch
        for _ in range(30):
            if self.posted_webhooks:
                break
            time.sleep(0.05)
        self.assertEqual(len(self.posted_webhooks), 1)
        self.assertEqual(self.posted_webhooks[0][1]["data"]["request_id"], rid)

        # Simulated Dot sends progress + final reply via /dot/mcp
        http_json(
            f"{self.base}/dot/mcp",
            {"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "dot_progress", "arguments": {"request_id": rid, "message": "Checking files..."}}},
        )
        http_json(
            f"{self.base}/dot/mcp",
            {"jsonrpc": "2.0", "id": 11, "method": "tools/call", "params": {"name": "dot_reply", "arguments": {"request_id": rid, "reply": "Done from Dot!"}}},
        )

        _, final = http_json(f"{self.base}/api/messages/{rid}", headers=auth)
        self.assertEqual(final["reply_status"], "replied")
        self.assertEqual(final["reply"], "Done from Dot!")

    def test_client_mcp_and_openai_completions_roundtrip(self):
        self._subscribe_dot("bb-dot")
        auth = {"Authorization": "Bearer " + self.api_key}

        # Background thread acts as ChatGPT Dot answering any dispatched webhook
        stop_flag = threading.Event()

        def dot_worker():
            seen = set()
            while not stop_flag.is_set():
                for _, payload, _ in list(self.posted_webhooks):
                    rid = payload["data"]["request_id"]
                    if rid not in seen:
                        seen.add(rid)
                        http_json(
                            f"{self.base}/dot/mcp",
                            {
                                "jsonrpc": "2.0",
                                "id": 99,
                                "method": "tools/call",
                                "params": {"name": "dot_reply", "arguments": {"request_id": rid, "reply": f"Echo: {payload['data']['text']}"}},
                            },
                        )
                time.sleep(0.05)

        t = threading.Thread(target=dot_worker, daemon=True)
        t.start()
        try:
            # 1) Streamable-HTTP client MCP (/mcp -> dots_ask)
            st, mcp_res = http_json(
                f"{self.base}/mcp",
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "tools/call",
                    "params": {"name": "dots_ask", "arguments": {"prompt": "Ping via MCP", "environment": "cloud_browser", "wait": True, "timeout_seconds": 10}},
                },
            )
            self.assertEqual(st, 200)
            parsed = json.loads(mcp_res["result"]["content"][0]["text"])
            self.assertEqual(parsed["reply_status"], "replied")
            self.assertIn("Ping via MCP", parsed["reply"])
            self.assertIn("pure_reasoning", parsed["reply"])

            # 2) OpenAI-compatible /v1/chat/completions
            st, oai = http_json(
                f"{self.base}/v1/chat/completions",
                {"model": "dot-cloud", "messages": [{"role": "user", "content": "Hello via OpenAI API"}]},
                headers=auth,
            )
            self.assertEqual(st, 200)
            self.assertIn("[user] Hello via OpenAI API", oai["choices"][0]["message"]["content"])
            # Verify dot_only_mode enforced pure_reasoning & quota_policy on dispatched webhooks
            for _, payload, _ in self.posted_webhooks:
                self.assertEqual(payload["data"]["environment"], "pure_reasoning")
                self.assertEqual(payload["data"]["quota_policy"], "dot_only")
        finally:
            stop_flag.set()
            t.join(timeout=2)

    def test_public_tunnel_proxy_isolation_and_secret_path(self):
        # Simulated public Cloudflare tunnel request (carries CF-Connecting-IP + trycloudflare Host)
        cf_headers = {"CF-Connecting-IP": "198.51.100.10", "Host": "demo.trycloudflare.com"}

        # 1) Secret path /dot/mcp/<secret> MUST succeed through public tunnel
        st, init = http_json(
            f"{self.base}/dot/mcp/{self.secret_path}",
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            headers=cf_headers,
        )
        self.assertEqual(st, 200)
        self.assertIn("events", init["result"]["capabilities"])

        # 2) Plain /dot/mcp MUST be blocked (403) when proxied through public tunnel
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            http_json(f"{self.base}/dot/mcp", {"jsonrpc": "2.0", "id": 2, "method": "ping", "params": {}}, headers=cf_headers)
        self.assertEqual(ctx.exception.code, 403)
        ctx.exception.close()

        # 3) Local-only /mcp, /health, /api/subscriptions MUST be blocked (403) when proxied
        for path in ("/health", "/api/subscriptions"):
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                http_json(f"{self.base}{path}", headers=cf_headers)
            self.assertEqual(ctx.exception.code, 403)
            ctx.exception.close()
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            http_json(f"{self.base}/mcp", {"jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": {}}, headers=cf_headers)
        self.assertEqual(ctx.exception.code, 403)
        ctx.exception.close()

    def test_multimodal_image_and_docx_attachments(self):
        import io
        import zipfile

        sub_id = self._subscribe_dot("bb-dot")
        auth = {"Authorization": "Bearer " + self.api_key}
        # 1x1 transparent PNG
        png_bytes = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
        )
        # Minimal valid .docx with text
        docx_buf = io.BytesIO()
        with zipfile.ZipFile(docx_buf, "w") as zf:
            zf.writestr(
                "word/document.xml",
                '<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Hello from DOCX</w:t></w:r></w:p></w:body></w:document>',
            )
        docx_b64 = base64.b64encode(docx_buf.getvalue()).decode("ascii")

        st, msg = http_json(
            f"{self.base}/api/messages",
            {
                "channel": "bb-dot",
                "subscription_id": sub_id,
                "text": "Check these attachments",
                "attachments": [
                    {"name": "shot.png", "type": "image/png", "data": base64.b64encode(png_bytes).decode("ascii")},
                    {"name": "brief.docx", "type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "data": docx_b64},
                ],
            },
            headers=auth,
        )
        self.assertEqual(st, 200)
        rid = msg["request_id"]
        self.assertEqual(len(msg["attachments"]), 2)

        for _ in range(30):
            if self.posted_webhooks:
                break
            time.sleep(0.05)
        self.assertEqual(len(self.posted_webhooks), 1)
        wh_data = self.posted_webhooks[0][1]["data"]
        self.assertEqual(len(wh_data["attachments"]), 2)
        self.assertIn("dot_get_attachment", wh_data["text"])

        # 1) dot_get_task returns task JSON + inline native MCP image block
        _, task_res = http_json(
            f"{self.base}/dot/mcp",
            {"jsonrpc": "2.0", "id": 20, "method": "tools/call", "params": {"name": "dot_get_task", "arguments": {"request_id": rid}}},
        )
        blocks = task_res["result"]["content"]
        img_blocks = [b for b in blocks if b.get("type") == "image"]
        self.assertEqual(len(img_blocks), 1)
        self.assertEqual(img_blocks[0]["mimeType"], "image/png")

        # 2) dot_get_attachment returns image block for PNG and extracted text + resource blob for DOCX
        img_id = wh_data["attachments"][0]["id"]
        docx_id = wh_data["attachments"][1]["id"]
        _, att_img = http_json(
            f"{self.base}/dot/mcp",
            {"jsonrpc": "2.0", "id": 21, "method": "tools/call", "params": {"name": "dot_get_attachment", "arguments": {"request_id": rid, "attachment_id": img_id}}},
        )
        self.assertTrue(any(b.get("type") == "image" and b.get("mimeType") == "image/png" for b in att_img["result"]["content"]))

        _, att_doc = http_json(
            f"{self.base}/dot/mcp",
            {"jsonrpc": "2.0", "id": 22, "method": "tools/call", "params": {"name": "dot_get_attachment", "arguments": {"request_id": rid, "attachment_id": docx_id}}},
        )
        doc_meta = json.loads(att_doc["result"]["content"][0]["text"])
        self.assertIn("Hello from DOCX", doc_meta["extracted_text"])
        self.assertTrue(any(b.get("type") == "resource" for b in att_doc["result"]["content"]))

    def test_pptx_and_xlsx_extraction_and_strict_mcp_methods(self):
        import io
        import zipfile
        from dot_omni.attachments import extract_office_text

        pptx_buf = io.BytesIO()
        with zipfile.ZipFile(pptx_buf, "w") as zf:
            zf.writestr(
                "ppt/slides/slide1.xml",
                '<?xml version="1.0" encoding="UTF-8"?><p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><a:t>Slide One Title</a:t></p:sld>',
            )
        self.assertIn("Slide One Title", extract_office_text("deck.pptx", pptx_buf.getvalue()))

        # Strict MCP resources/list and prompts/list on both /dot/mcp and /mcp
        st, r_res = http_json(f"{self.base}/dot/mcp", {"jsonrpc": "2.0", "id": 30, "method": "resources/list", "params": {}})
        self.assertEqual(st, 200)
        self.assertEqual(r_res["result"], {"resources": []})
        st, p_res = http_json(f"{self.base}/dot/mcp", {"jsonrpc": "2.0", "id": 31, "method": "prompts/list", "params": {}})
        self.assertEqual(st, 200)
        self.assertEqual(p_res["result"], {"prompts": []})

        # Client /mcp exposes live MCP resources, resource templates, and slash prompts!
        st, cr = http_json(f"{self.base}/mcp", {"jsonrpc": "2.0", "id": 32, "method": "resources/list", "params": {}})
        self.assertEqual(st, 200)
        uris = [r["uri"] for r in cr["result"]["resources"]]
        self.assertIn("dot-omni://status", uris)
        self.assertIn("dot-omni://threads", uris)

        st, crr = http_json(f"{self.base}/mcp", {"jsonrpc": "2.0", "id": 33, "method": "resources/read", "params": {"uri": "dot-omni://status"}})
        self.assertEqual(st, 200)
        status_json = json.loads(crr["result"]["contents"][0]["text"])
        self.assertTrue(status_json["ok"])

        st, cp = http_json(f"{self.base}/mcp", {"jsonrpc": "2.0", "id": 34, "method": "prompts/list", "params": {}})
        self.assertEqual(st, 200)
        pnames = [p["name"] for p in cp["result"]["prompts"]]
        self.assertIn("dot-code-review", pnames)
        self.assertIn("dot-ui-critique", pnames)

        st, cpg = http_json(
            f"{self.base}/mcp",
            {"jsonrpc": "2.0", "id": 35, "method": "prompts/get", "params": {"name": "dot-code-review", "arguments": {"target": "server.py", "focus": "security"}}},
        )
        self.assertEqual(st, 200)
        self.assertIn("dots_second_opinion", cpg["result"]["messages"][0]["content"]["text"])

    def test_dashboard_nonce_origin_protection_and_thread_id(self):
        sub_id = self._subscribe_dot("bb-dot")
        auth = {"Authorization": "Bearer " + self.api_key}

        # Dashboard endpoints reject missing/wrong nonce or cross-origin requests
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            http_json(f"{self.base}/dashboard/tasks")
        self.assertEqual(ctx.exception.code, 403)
        ctx.exception.close()

        with self.assertRaises(urllib.error.HTTPError) as ctx:
            http_json(
                f"{self.base}/dashboard/ask",
                {"text": "CSRF attempt"},
                headers={"X-Dot-Omni-Nonce": self.app.dashboard_nonce, "Origin": "https://evil.example"},
            )
        self.assertEqual(ctx.exception.code, 403)
        ctx.exception.close()

        # Valid loopback dashboard ask works and exposes subscription expiry metadata
        st, d_task = http_json(
            f"{self.base}/dashboard/ask",
            {"text": "Hello from dashboard"},
            headers={"X-Dot-Omni-Nonce": self.app.dashboard_nonce, "Origin": f"http://127.0.0.1:{self.port}"},
        )
        self.assertEqual(st, 200)
        self.assertEqual(d_task["source"], "dashboard")

        st, d_list = http_json(f"{self.base}/dashboard/tasks", headers={"X-Dot-Omni-Nonce": self.app.dashboard_nonce})
        self.assertEqual(st, 200)
        self.assertIn("expires_in_hours", d_list["subscriptions"][0])
        self.assertIn("expiring_soon", d_list["subscriptions"][0])

        # thread_id propagates to stored task and outbound webhook payload
        st, msg = http_json(
            f"{self.base}/api/messages",
            {"channel": "bb-dot", "subscription_id": sub_id, "thread_id": "thr_abc123", "text": "Threaded prompt"},
            headers=auth,
        )
        self.assertEqual(st, 200)
        self.assertEqual(msg["thread_id"], "thr_abc123")

    def test_mcp_stdio_bridge_roundtrip(self):
        import io
        from unittest.mock import patch
        from dot_omni.mcp_stdio import run_stdio_bridge

        req_line = json.dumps({"jsonrpc": "2.0", "id": 7, "method": "tools/list", "params": {}}) + "\n"
        fake_in = io.StringIO(req_line)
        fake_out = io.StringIO()
        with patch("sys.stdin", fake_in), patch("sys.stdout", fake_out):
            rc = run_stdio_bridge(f"{self.base}/mcp", self.api_key)
        self.assertEqual(rc, 0)
        parsed = json.loads(fake_out.getvalue().strip())
        self.assertEqual(parsed["id"], 7)
        tool_names = [t["name"] for t in parsed["result"]["tools"]]
        self.assertIn("dots_ask", tool_names)

    def test_attachment_pruning_stats_and_client_snippets(self):
        from dot_omni.setup_wizard import client_snippet, detect_environment

        old_ts = time.time() - 10 * 86400
        task, _ = self.store.create_task(
            "Old screenshot",
            attachments=[{"name": "old.png", "mime_type": "image/png", "size_bytes": 4, "data_base64": "AAAA"}],
            now=old_ts,
        )
        self.assertEqual(self.store.stats()["attachments_count"], 1)
        pruned = self.store.prune_old_attachments(retention_days=7)
        self.assertEqual(pruned, 1)
        self.assertEqual(self.store.stats()["attachments_count"], 0)
        # Task text itself is preserved!
        self.assertEqual(self.store.get_task(task["request_id"])["prompt"], "Old screenshot")

        env = detect_environment()
        self.assertIn("os", env)
        self.assertIn("python", env)
        snip = client_snippet("claude-desktop", {"host": "127.0.0.1", "port": 8765})
        self.assertEqual(snip["mcpServers"]["chatgpt-dot"]["args"], ["-m", "dot_omni", "mcp-stdio"])
        self.assertIn("PYTHONPATH", snip["mcpServers"]["chatgpt-dot"]["env"])
        self.assertIn("claude mcp add", client_snippet("claude-code", {"host": "127.0.0.1", "port": 8765}))
        self.assertIn("[mcp_servers.chatgpt-dot]", client_snippet("codex", {"host": "127.0.0.1", "port": 8765}))

    def test_v04_threads_second_opinion_batch_artifacts_and_followup_attachments(self):
        self._subscribe_dot("bb-dot")
        stop_flag = threading.Event()

        def dot_worker():
            seen = set()
            while not stop_flag.is_set():
                for _, payload, _ in list(self.posted_webhooks):
                    rid = payload["data"]["request_id"]
                    evt_id = payload["eventId"]
                    if evt_id in seen:
                        continue
                    seen.add(evt_id)
                    http_json(
                        f"{self.base}/dot/mcp",
                        {
                            "jsonrpc": "2.0",
                            "id": 91,
                            "method": "tools/call",
                            "params": {
                                "name": "dot_save_artifact",
                                "arguments": {"request_id": rid, "name": "summary.md", "content": "# Notes\nOK"},
                            },
                        },
                    )
                    http_json(
                        f"{self.base}/dot/mcp",
                        {
                            "jsonrpc": "2.0",
                            "id": 92,
                            "method": "tools/call",
                            "params": {
                                "name": "dot_reply",
                                "arguments": {"request_id": rid, "reply": f"Answered: {payload['data']['text'][:180]}"},
                            },
                        },
                    )
                time.sleep(0.05)

        t = threading.Thread(target=dot_worker, daemon=True)
        t.start()
        try:
            # 1) Turn 1 in thread 'arch-review'
            _, r1 = http_json(
                f"{self.base}/mcp",
                {
                    "jsonrpc": "2.0",
                    "id": 40,
                    "method": "tools/call",
                    "params": {"name": "dots_ask", "arguments": {"prompt": "First question about SQLite WAL", "thread_id": "arch-review", "wait": True, "timeout_seconds": 10}},
                },
            )
            t1 = json.loads(r1["result"]["content"][0]["text"])
            self.assertEqual(t1["reply_status"], "replied")
            self.assertEqual(t1["files"][0]["name"], "summary.md")

            # 2) Turn 2 in same thread keeps clean stored prompt while dispatching Turn 1 history to Dot!
            _, r2 = http_json(
                f"{self.base}/mcp",
                {
                    "jsonrpc": "2.0",
                    "id": 41,
                    "method": "tools/call",
                    "params": {"name": "dots_ask", "arguments": {"prompt": "Second follow-up question", "thread_id": "arch-review", "wait": True, "timeout_seconds": 10}},
                },
            )
            t2 = json.loads(r2["result"]["content"][0]["text"])
            self.assertEqual(t2["prompt"], "Second follow-up question")
            dispatched_t2_text = next(p["data"]["text"] for _, p, _ in self.posted_webhooks if p["data"]["request_id"] == t2["request_id"])
            self.assertIn("Previous turns in thread 'arch-review'", dispatched_t2_text)
            self.assertIn("First question about SQLite WAL", dispatched_t2_text)

            # 3) dots_thread_history & dot_get_thread_history & dots_search
            _, th = http_json(
                f"{self.base}/mcp",
                {"jsonrpc": "2.0", "id": 42, "method": "tools/call", "params": {"name": "dots_thread_history", "arguments": {"thread_id": "arch-review"}}},
            )
            self.assertEqual(len(json.loads(th["result"]["content"][0]["text"])["turns"]), 2)

            _, dth = http_json(
                f"{self.base}/dot/mcp",
                {"jsonrpc": "2.0", "id": 43, "method": "tools/call", "params": {"name": "dot_get_thread_history", "arguments": {"thread_id": "arch-review"}}},
            )
            self.assertEqual(len(json.loads(dth["result"]["content"][0]["text"])["turns"]), 2)

            _, srch = http_json(
                f"{self.base}/mcp",
                {"jsonrpc": "2.0", "id": 44, "method": "tools/call", "params": {"name": "dots_search", "arguments": {"query": "SQLite WAL"}}},
            )
            self.assertGreaterEqual(json.loads(srch["result"]["content"][0]["text"])["count"], 1)

            # 4) dots_get_files saves returned artifacts to disk cleanly
            out_dir = Path(self.tmp.name) / "artifacts"
            _, gf = http_json(
                f"{self.base}/mcp",
                {"jsonrpc": "2.0", "id": 45, "method": "tools/call", "params": {"name": "dots_get_files", "arguments": {"request_id": t1["request_id"], "save_dir": str(out_dir)}}},
            )
            gf_parsed = json.loads(gf["result"]["content"][0]["text"])
            self.assertEqual(len(gf_parsed["saved_paths"]), 1)
            self.assertIn("# Notes", (out_dir / "summary.md").read_text(encoding="utf-8"))

            # 5) dots_second_opinion & dots_batch_ask
            _, op = http_json(
                f"{self.base}/mcp",
                {
                    "jsonrpc": "2.0",
                    "id": 46,
                    "method": "tools/call",
                    "params": {"name": "dots_second_opinion", "arguments": {"topic": "Auth flow", "proposal": "Use bearer token on loopback", "focus": "security", "wait": True, "timeout_seconds": 10}},
                },
            )
            op_task = json.loads(op["result"]["content"][0]["text"])
            self.assertIn("SECURITY", op_task["prompt"])
            self.assertEqual(op_task["reply_status"], "replied")

            _, ba = http_json(
                f"{self.base}/mcp",
                {
                    "jsonrpc": "2.0",
                    "id": 47,
                    "method": "tools/call",
                    "params": {"name": "dots_batch_ask", "arguments": {"items": [{"label": "a", "prompt": "Task A"}, {"label": "b", "prompt": "Task B"}], "wait": True, "timeout_seconds": 10}},
                },
            )
            ba_parsed = json.loads(ba["result"]["content"][0]["text"])
            self.assertEqual(ba_parsed["count"], 2)
            self.assertEqual(ba_parsed["results"][0]["task"]["reply_status"], "replied")

            # 6) dots_reply with new attachment
            sample_file = Path(self.tmp.name) / "extra.txt"
            sample_file.write_text("Follow-up context", encoding="utf-8")
            _, fr = http_json(
                f"{self.base}/mcp",
                {
                    "jsonrpc": "2.0",
                    "id": 48,
                    "method": "tools/call",
                    "params": {"name": "dots_reply", "arguments": {"request_id": t1["request_id"], "message": "Also check extra.txt", "file_paths": [str(sample_file)], "wait": True, "timeout_seconds": 10}},
                },
            )
            fr_task = json.loads(fr["result"]["content"][0]["text"])
            self.assertEqual(len(fr_task["attachments"]), 1)
            self.assertEqual(fr_task["attachments"][0]["name"], "extra.txt")
        finally:
            stop_flag.set()
            t.join(timeout=2)

    def test_workspace_sandbox_opt_in_and_secret_blocking(self):
        from dot_omni.workspace import WorkspaceSandbox

        # Disabled by default in GatewayApp -> workspace tools MUST NOT be listed
        _, listed = http_json(f"{self.base}/dot/mcp", {"jsonrpc": "2.0", "id": 50, "method": "tools/list", "params": {}})
        names = [t["name"] for t in listed["result"]["tools"]]
        self.assertNotIn("dot_workspace_read", names)
        self.assertIn("dot_get_thread_history", names)
        self.assertIn("dot_save_artifact", names)

        # Create a temp project with safe code and sensitive secret files
        proj = Path(self.tmp.name) / "demo_proj"
        proj.mkdir()
        (proj / "app.py").write_text("def hello():\n    return 'world'\n", encoding="utf-8")
        (proj / ".env").write_text("API_KEY=supersecret\n", encoding="utf-8")
        (proj / "private.key").write_text("PRIVATE KEY\n", encoding="utf-8")

        sb = WorkspaceSandbox([str(proj)])
        ls = sb.list_files()
        paths = [e["path"] for e in ls["entries"]]
        self.assertTrue(any(p.endswith("app.py") for p in paths))
        self.assertFalse(any(".env" in p or "private.key" in p for p in paths))

        rd = sb.read_file("app.py", 1, 10)
        self.assertIn("return 'world'", rd["content"])
        sr = sb.search_text("world")
        self.assertEqual(sr["count"], 1)

        # Secret files and path traversal MUST raise ValueError
        with self.assertRaises(ValueError):
            sb.read_file(".env")
        with self.assertRaises(ValueError):
            sb.read_file("private.key")
        with self.assertRaises(ValueError):
            sb.read_file("../outside.txt")

        # Dashboard cancel endpoint works with nonce
        _, d_task = http_json(
            f"{self.base}/dashboard/ask",
            {"text": "Cancel me"},
            headers={"X-Dot-Omni-Nonce": self.app.dashboard_nonce},
        )
        _, c_res = http_json(
            f"{self.base}/dashboard/cancel",
            {"request_id": d_task["request_id"]},
            headers={"X-Dot-Omni-Nonce": self.app.dashboard_nonce},
        )
        self.assertTrue(c_res["ok"])
        self.assertEqual(self.store.get_task(d_task["request_id"])["reply_status"], "cancelled")

    def test_v042_self_service_multimodal_workspace_live_reload_and_list_threads(self):
        import io
        import zipfile

        # Create a workspace with nested folders, markdown, PNG, DOCX, and blocked files
        proj = Path(self.tmp.name) / "knowledge_vault"
        (proj / "playbooks").mkdir(parents=True)
        (proj / "playbooks" / "notes.md").write_text("Line 1\nTG Vault insight\nLine 3\n", encoding="utf-8")
        (proj / "vault.sqlite3").write_bytes(b"SQLite format 3\x00")
        png_bytes = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        )
        (proj / "screen.png").write_bytes(png_bytes)

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr(
                "word/document.xml",
                '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                "<w:body><w:p><w:r><w:t>Hello from local DOCX</w:t></w:r></w:p></w:body></w:document>",
            )
        (proj / "brief.docx").write_bytes(buf.getvalue())

        # Dashboard workspace endpoint must enforce CSRF nonce
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            http_json(f"{self.base}/dashboard/workspace", {"action": "add", "path": str(proj)})
        self.assertEqual(ctx.exception.code, 403)
        ctx.exception.close()

        # Mount workspace LIVE via /dashboard/workspace (no server restart!)
        st_ok, ws_res = http_json(
            f"{self.base}/dashboard/workspace",
            {"action": "add", "path": str(proj)},
            headers={"X-Dot-Omni-Nonce": self.app.dashboard_nonce},
        )
        self.assertEqual(st_ok, 200)
        self.assertTrue(ws_res["enabled"])
        self.assertEqual(ws_res["roots"][0]["alias"], "knowledge_vault")

        # tools/list on /dot/mcp MUST immediately include dot_workspace_* and dot_list_threads
        _, listed = http_json(f"{self.base}/dot/mcp", {"jsonrpc": "2.0", "id": 60, "method": "tools/list", "params": {}})
        names = [t["name"] for t in listed["result"]["tools"]]
        self.assertIn("dot_list_threads", names)
        self.assertIn("dot_workspace_list", names)
        self.assertIn("dot_workspace_read", names)

        # Directory-aware listing shows playbooks/ dir, hides sqlite3
        _, ls_resp = http_json(
            f"{self.base}/dot/mcp",
            {"jsonrpc": "2.0", "id": 61, "method": "tools/call", "params": {"name": "dot_workspace_list", "arguments": {"max_depth": 1}}},
        )
        ls_data = json.loads(ls_resp["result"]["content"][0]["text"])
        types = {e["path"]: e["type"] for e in ls_data["entries"]}
        self.assertEqual(types.get("knowledge_vault/playbooks/"), "dir")
        self.assertFalse(any("sqlite3" in p for p in types))

        # Glob listing finds nested markdown
        _, glob_resp = http_json(
            f"{self.base}/dot/mcp",
            {"jsonrpc": "2.0", "id": 62, "method": "tools/call", "params": {"name": "dot_workspace_list", "arguments": {"glob": "*.md"}}},
        )
        glob_data = json.loads(glob_resp["result"]["content"][0]["text"])
        self.assertTrue(any(e["path"].endswith("playbooks/notes.md") for e in glob_data["entries"]))

        # Multimodal dot_workspace_read returns native MCP image for PNG
        _, img_resp = http_json(
            f"{self.base}/dot/mcp",
            {"jsonrpc": "2.0", "id": 63, "method": "tools/call", "params": {"name": "dot_workspace_read", "arguments": {"path": "knowledge_vault/screen.png"}}},
        )
        blocks = img_resp["result"]["content"]
        self.assertEqual(blocks[1]["type"], "image")
        self.assertEqual(blocks[1]["mimeType"], "image/png")

        # Multimodal dot_workspace_read extracts DOCX text
        _, docx_resp = http_json(
            f"{self.base}/dot/mcp",
            {"jsonrpc": "2.0", "id": 64, "method": "tools/call", "params": {"name": "dot_workspace_read", "arguments": {"path": "knowledge_vault/brief.docx"}}},
        )
        self.assertIn("Hello from local DOCX", docx_resp["result"]["content"][0]["text"])

        # dot_list_threads returns stored threads and outbound webhook advertises mounted roots
        self._subscribe_dot("bb-dot")
        auth = {"Authorization": f"Bearer {self.api_key}"}
        st_m, msg = http_json(
            f"{self.base}/api/messages",
            {"channel": "bb-dot", "thread_id": "thr_vault_01", "text": "Continue TG Vault"},
            headers=auth,
        )
        self.assertEqual(st_m, 200)
        for _ in range(30):
            if any(p["data"]["request_id"] == msg["request_id"] for _, p, _ in self.posted_webhooks):
                break
            time.sleep(0.05)
        evt = next(p for _, p, _ in self.posted_webhooks if p["data"]["request_id"] == msg["request_id"])
        self.assertIn("knowledge_vault", evt["data"]["text"])
        self.assertIn("dot_workspace_list", evt["data"]["text"])

        _, th_resp = http_json(
            f"{self.base}/dot/mcp",
            {"jsonrpc": "2.0", "id": 65, "method": "tools/call", "params": {"name": "dot_list_threads", "arguments": {"limit": 10}}},
        )
        th_data = json.loads(th_resp["result"]["content"][0]["text"])
        self.assertTrue(any(t["thread_id"] == "thr_vault_01" for t in th_data["threads"]))

        # Unmount via Bearer /api/workspace
        st_rm, rm_res = http_json(
            f"{self.base}/api/workspace",
            {"action": "remove", "path": "knowledge_vault"},
            headers=auth,
        )
        self.assertEqual(st_rm, 200)
        self.assertFalse(rm_res["enabled"])

        # Graceful /api/shutdown requires Bearer auth and triggers on_shutdown hook
        stopped = threading.Event()
        self.app.on_shutdown = stopped.set
        with self.assertRaises(urllib.error.HTTPError) as ctx2:
            http_json(f"{self.base}/api/shutdown", {})
        self.assertEqual(ctx2.exception.code, 401)
        ctx2.exception.close()
        st_sd, sd_res = http_json(f"{self.base}/api/shutdown", {}, headers=auth)
        self.assertEqual(st_sd, 200)
        self.assertTrue(sd_res["ok"])
        self.assertTrue(stopped.wait(timeout=2.0))


if __name__ == "__main__":
    unittest.main()

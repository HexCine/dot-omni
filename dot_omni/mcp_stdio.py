"""Stdio JSON-RPC 2.0 MCP bridge for desktop MCP clients (Claude Desktop, Cursor, Windsurf, Orca, Cline).
Forwards MCP tool calls over loopback HTTP to a running `dot-omni` instance (`http://127.0.0.1:8765/mcp`).
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request


def run_stdio_bridge(mcp_url: str, api_key: str = "") -> int:
    # Force UTF-8 on stdio pipes so non-ASCII prompts/replies (Cyrillic, CJK, emoji) never corrupt on Windows
    for stream in (sys.stdin, sys.stdout):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass

    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
        except ValueError:
            continue
        req = urllib.request.Request(
            mcp_url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=920) as resp:
                body = resp.read()
                if resp.status == 202 or not body:
                    continue
                sys.stdout.write(body.decode("utf-8") + "\n")
                sys.stdout.flush()
        except (urllib.error.HTTPError, OSError) as exc:
            req_id = payload.get("id") if isinstance(payload, dict) else None
            if req_id is not None:
                err = {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {
                        "code": -32000,
                        "message": f"dot-omni gateway unreachable at {mcp_url}: {exc}. Start `dot-omni start` (or `dot-omni up`) first.",
                    },
                }
                sys.stdout.write(json.dumps(err, ensure_ascii=False) + "\n")
                sys.stdout.flush()
    return 0

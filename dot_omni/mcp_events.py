"""Spec-compliant OpenAI MCP Events (Standard Webhooks HMAC-SHA256) engine.
Zero external dependencies; works identically on Windows, macOS, and Linux.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import http.client
import ipaddress
import json
import os
import secrets
import socket
import ssl
import time
import urllib.request
from urllib.parse import urlsplit

from .store import Store, iso_utc

EVENT_TASK_CREATED = "dot.task.created"
METHODS = ("events/list", "events/subscribe", "events/unsubscribe")
DEFAULT_CHANNEL = "bb-dot"
DOT_ONLY_INSTRUCTION = (
    "Только внутри беседы Dot (pure_reasoning). Не запускай ChatGPT Work, Codex, облачный компьютер "
    "или другие задачи с общим лимитом GPT/Codex. "
    "Локальные read-only MCP-инструменты dot-omni (dot_list_threads, dot_get_thread_history, dot_search_history, "
    "dot_get_task, dot_get_attachment, dot_workspace_list, dot_workspace_search, dot_workspace_read) НЕ тратят "
    "общий лимит Codex/Work — используй их самостоятельно, чтобы находить прошлые треды, файлы, скриншоты и документы, "
    "прежде чем просить пользователя прислать их вручную. "
    "Если задача требует запуска инструментов с общим лимитом — остановись и предупреди.\n\n"
)

MAX_SUBSCRIPTIONS = 12
DEFAULT_TTL_MS = 7 * 24 * 3600 * 1000
MAX_TTL_MS = 30 * 24 * 3600 * 1000
MIN_TTL_MS = 10 * 60 * 1000
MAX_EVENT_BYTES = 256 * 1024
MAX_RESPONSE_BYTES = 64 * 1024
MAX_URL_CHARS = 2048
TIMEOUT_SECONDS = 10
RETRY_DELAYS = (2, 6, 18)
USER_AGENT = "dot-omni-mcp-events/0.1"

INVALID_PARAMS = -32602
NOT_FOUND = -32011
FORBIDDEN = -32012
EXHAUSTED = -32013
UNSUPPORTED = -32014
CALLBACK_ERROR = -32015

PAYLOAD_SCHEMA = {
    "type": "object",
    "properties": {
        "request_id": {"type": "string", "description": "Unique task ID to pass to dot_progress and dot_reply."},
        "channel": {"type": "string", "description": "Logical channel name (default: bb-dot)."},
        "thread_id": {"type": "string", "description": "Optional client thread/session ID to separate concurrent chats."},
        "kind": {"type": "string", "enum": ["task", "followup"]},
        "source": {"type": "string", "description": "Origin client (bb, mcp, openai-api, cli, dashboard)."},
        "environment": {
            "type": "string",
            "enum": ["auto", "cloud_computer", "cloud_browser", "local", "pure_reasoning"],
        },
        "quota_policy": {
            "type": "string",
            "enum": ["dot_only", "standard"],
            "description": "When dot_only, answer purely inside Dot chat without delegating to Codex or ChatGPT shared-quota tools.",
        },
        "model_hint": {"type": "string"},
        "effort_hint": {"type": "string"},
        "text": {"type": "string", "description": "Task prompt or follow-up instruction."},
        "attachments": {
            "type": "array",
            "description": "Metadata for user-attached images or files. Call dot_get_attachment(request_id, attachment_id) or dot_get_task(request_id) to view/read them.",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "name": {"type": "string"},
                    "mime_type": {"type": "string"},
                    "size_bytes": {"type": "integer"},
                    "kind": {"type": "string"},
                },
            },
        },
        "at": {"type": "string"},
    },
    "required": ["request_id", "channel", "kind", "text", "at"],
    "additionalProperties": False,
}

CATALOG = [
    {
        "name": EVENT_TASK_CREATED,
        "description": (
            "Fired when the owner's local client (BB, Orca, CLI, or MCP/OpenAI client) submits a task "
            "or follow-up for ChatGPT Dot. Call dot_progress for long work and always call dot_reply "
            "with the exact request_id to send the final answer back."
        ),
        "delivery": ["webhook"],
        "inputSchema": {
            "type": "object",
            "properties": {
                "channel": {
                    "type": "string",
                    "description": "Channel to subscribe to (default: bb-dot).",
                }
            },
            "additionalProperties": False,
        },
        "payloadSchema": PAYLOAD_SCHEMA,
    }
]


class EventsError(Exception):
    def __init__(self, code: int, message: str, data: dict | None = None):
        super().__init__(message)
        self.code = code
        self.data = data


class CallbackError(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def canonical(value) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def decode_secret(secret: str) -> bytes:
    if not isinstance(secret, str) or not secret.startswith("whsec_") or len(secret) > 200:
        raise ValueError("expected a whsec_ secret")
    raw = secret[len("whsec_"):]
    try:
        key = base64.b64decode(raw + "=" * (-len(raw) % 4), validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("secret is not valid base64") from None
    if not 24 <= len(key) <= 64:
        raise ValueError("secret must decode to 24-64 bytes")
    return key


def sign(secret: str, msg_id: str, timestamp: str, body: bytes) -> str:
    mac = hmac.new(decode_secret(secret), f"{msg_id}.{timestamp}.".encode("utf-8") + body, hashlib.sha256)
    return "v1," + base64.b64encode(mac.digest()).decode("ascii")


def _is_blocked_hostname(hostname: str) -> bool:
    h = (hostname or "").strip().lower().rstrip(".")
    if not h or "." not in h:
        return True
    if h == "localhost" or h.endswith((".localhost", ".local", ".internal", ".home.arpa")):
        return True
    if h in ("host.docker.internal", "gateway.docker.internal", "metadata.google.internal"):
        return True
    return False


def check_url(url: str):
    if not isinstance(url, str) or not 0 < len(url) <= MAX_URL_CHARS:
        raise ValueError("callback URL missing or too long")
    if any(ord(c) <= 0x20 or ord(c) >= 0x7F for c in url):
        raise ValueError("callback URL contains whitespace or control chars")
    parts = urlsplit(url)
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
        or parts.fragment
    ):
        raise ValueError("callback URL must be https without credentials or fragment")
    _ = parts.port
    return parts


FAKE_IP_V4_NET = ipaddress.ip_network("198.18.0.0/15")


def _is_global_ip(ip) -> bool:
    return (
        ip.is_global
        and not ip.is_private
        and not ip.is_loopback
        and not ip.is_link_local
        and not ip.is_multicast
        and not ip.is_reserved
        and not ip.is_unspecified
    )


def public_address(text: str) -> bool:
    ip = ipaddress.ip_address(text.split("%", 1)[0])
    if ip.version == 6:
        if ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        else:
            if ip.sixtofour is not None and not _is_global_ip(ip.sixtofour):
                return False
            if ip.teredo is not None and not (_is_global_ip(ip.teredo[0]) and _is_global_ip(ip.teredo[1])):
                return False
    return _is_global_ip(ip)


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]").split("%", 1)[0])
        return True
    except ValueError:
        return False


def _resolved_address_allowed(addr: str, hostname: str) -> bool:
    """Allow global public IPs, plus RFC 2544 Fake-IP TUN DNS mappings (198.18.0.0/15, used by
    sing-box / Clash / Mihomo / Shadowrocket TUN adapters) ONLY when resolving a non-local domain name.
    Raw IP literals in 198.18.0.0/15 and all loopback/RFC1918/link-local/metadata ranges stay blocked.
    """
    if public_address(addr):
        return True
    if _is_ip_literal(hostname) or _is_blocked_hostname(hostname):
        return False
    ip = ipaddress.ip_address(addr.split("%", 1)[0])
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.version == 4 and ip in FAKE_IP_V4_NET


class PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host: str, port: int, address: str, timeout: int, context: ssl.SSLContext):
        super().__init__(host, port, timeout=timeout, context=context)
        self._address = address

    def connect(self):
        sock = socket.create_connection((self._address, self.port), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


def https_post(url: str, body: bytes, headers: dict[str, str], resolve=socket.getaddrinfo, timeout: int = TIMEOUT_SECONDS, proxy_url: str | None = None):
    parts = check_url(url)
    port = parts.port or 443
    target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    context = ssl.create_default_context()

    # Optional local HTTP CONNECT proxy (DOT_OMNI_PROXY, HTTPS_PROXY, or OS system HTTPS proxy)
    if proxy_url is not None:
        eff_proxy = proxy_url.strip()
    else:
        sys_proxies = urllib.request.getproxies()
        eff_proxy = (
            os.environ.get("DOT_OMNI_PROXY")
            or os.environ.get("HTTPS_PROXY")
            or os.environ.get("https_proxy")
            or sys_proxies.get("https")
            or ""
        ).strip()
    if eff_proxy:
        p = urlsplit(eff_proxy)
        if p.scheme in ("http", "https") and p.hostname:
            # Block local/internal hostnames and private IP literals even when routing via proxy
            try:
                if not public_address(parts.hostname):
                    raise CallbackError("connection_refused")
            except ValueError:
                if _is_blocked_hostname(parts.hostname):
                    raise CallbackError("connection_refused") from None
            conn = http.client.HTTPSConnection(p.hostname, p.port or 8080, timeout=timeout, context=context)
            try:
                conn.set_tunnel(parts.hostname, port)
                conn.request("POST", target, body=body, headers=headers)
                response = conn.getresponse()
                return response.status, response.read(MAX_RESPONSE_BYTES)
            except (socket.timeout, TimeoutError):
                raise CallbackError("timeout") from None
            except ssl.SSLError:
                raise CallbackError("tls_error") from None
            except (OSError, http.client.HTTPException):
                raise CallbackError("connection_refused") from None
            finally:
                conn.close()

    if _is_blocked_hostname(parts.hostname) and not _is_ip_literal(parts.hostname):
        raise CallbackError("connection_refused")
    try:
        infos = resolve(parts.hostname, port, 0, socket.SOCK_STREAM)
    except OSError:
        raise CallbackError("connection_refused") from None
    addresses = list(dict.fromkeys(info[4][0] for info in infos))
    if not addresses or not all(_resolved_address_allowed(a, parts.hostname) for a in addresses):
        raise CallbackError("connection_refused")
    last_error = None
    for address in addresses[:6]:
        conn = PinnedHTTPSConnection(parts.hostname, port, address, timeout, context)
        try:
            conn.request("POST", target, body=body, headers=headers)
            response = conn.getresponse()
            return response.status, response.read(MAX_RESPONSE_BYTES)
        except (socket.timeout, TimeoutError):
            last_error = "timeout"
        except ssl.SSLError:
            last_error = "tls_error"
        except (OSError, http.client.HTTPException):
            last_error = last_error or "connection_refused"
        finally:
            conn.close()
    raise CallbackError(last_error or "connection_refused")


def status_reason(status: int) -> str:
    if 400 <= status < 500:
        return "http_4xx"
    if status >= 500:
        return "http_5xx"
    return "challenge_failed"


def signed_headers(secret: str, msg_id: str, sub_id: str, body: bytes, now: float) -> dict[str, str]:
    ts = str(int(now))
    return {
        "Content-Type": "application/json",
        "User-Agent": USER_AGENT,
        "webhook-id": msg_id,
        "webhook-timestamp": ts,
        "webhook-signature": sign(secret, msg_id, ts, body),
        "X-MCP-Subscription-Id": sub_id,
    }


def _bounded_event(
    task: dict,
    kind: str = "task",
    followup_text: str = "",
    attempt_tag: int = 0,
    *,
    dot_only_mode: bool = True,
    workspace_aliases: list[str] | None = None,
) -> tuple[dict, bytes]:
    text = followup_text if kind == "followup" and followup_text else task["prompt"]
    env = task.get("environment") or ("pure_reasoning" if dot_only_mode else "auto")
    if dot_only_mode:
        env = "pure_reasoning"
        if not text.lstrip().startswith("Только внутри"):
            text = DOT_ONLY_INSTRUCTION + text
    if workspace_aliases:
        roots_str = ", ".join(workspace_aliases)
        text = (
            text
            + f"\n\n[Локальные папки (read-only): {roots_str}. "
            + "Ты можешь сам просматривать, искать и читать файлы/скрины/PDF/Office через "
            + "dot_workspace_list, dot_workspace_search и dot_workspace_read — не проси прислать их вручную.]"
        )
    attachments = task.get("attachments") or []
    if attachments:
        desc = ", ".join(
            f"{a['name']} ({a['mime_type']}, {max(1, (int(a.get('size_bytes') or 0) + 1023) // 1024)} KB, id={a['id']})"
            for a in attachments
        )
        text = (
            text
            + f"\n\n[Вложения ({len(attachments)}): {desc}. "
            + f"Вызови dot_get_task(request_id='{task['request_id']}') "
            + f"(или dot_get_attachment) чтобы увидеть изображения / прочитать файлы.]"
        )
    ts = task.get("updated_at") or time.time()
    event_id = f"evt_{task['request_id']}_{int(ts * 1000)}" + (f"_r{attempt_tag}" if attempt_tag else "")
    event = {
        "eventId": event_id,
        "name": EVENT_TASK_CREATED,
        "timestamp": iso_utc(ts),
        "data": {
            "request_id": task["request_id"],
            "channel": task.get("channel") or DEFAULT_CHANNEL,
            "thread_id": task.get("thread_id") or "",
            "kind": kind,
            "source": task.get("source") or "cli",
            "environment": env,
            "quota_policy": "dot_only" if dot_only_mode else "standard",
            "model_hint": task.get("model_hint") or "",
            "effort_hint": task.get("effort_hint") or "",
            "text": text,
            "attachments": attachments,
            "at": iso_utc(ts),
        },
        "cursor": None,
    }
    body = json.dumps(event, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(body) <= MAX_EVENT_BYTES:
        return event, body
    note = f"\n[... truncated for webhook size limit; call dot_get_task(request_id='{task['request_id']}') for full text ...]"
    lo, hi = 0, len(text)
    best = None
    while lo <= hi:
        mid = (lo + hi) // 2
        event["data"]["text"] = text[:mid] + note
        cand = json.dumps(event, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(cand) <= MAX_EVENT_BYTES:
            best = cand
            lo = mid + 1
        else:
            hi = mid - 1
    return event, (best if best is not None else json.dumps(event, separators=(",", ":")).encode("utf-8"))


class EventsBroker:
    def __init__(self, store: Store, clock=time.time, post=https_post, sleep=time.sleep, *, dot_only_mode: bool = True):
        self.store = store
        self.clock = clock
        self.post = post
        self.sleep = sleep
        self.dot_only_mode = dot_only_mode

    def handle(self, method: str, params: dict, meta: dict | None = None) -> dict:
        if method == "events/list":
            return {"events": CATALOG}
        if not isinstance(params, dict):
            raise EventsError(INVALID_PARAMS, "params must be an object")

        subject = meta.get("openai/subject") if isinstance(meta, dict) else None
        principal = "subject:" + hashlib.sha256(subject.encode("utf-8")).hexdigest() if isinstance(subject, str) and subject else "tunnel:connection"

        name = params.get("name")
        if name != EVENT_TASK_CREATED:
            raise EventsError(NOT_FOUND, f"Unknown event: {name}")

        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            raise EventsError(INVALID_PARAMS, "arguments must be an object")
        channel = str(arguments.get("channel") or DEFAULT_CHANNEL).strip() or DEFAULT_CHANNEL

        delivery = params.get("delivery")
        if not isinstance(delivery, dict):
            raise EventsError(INVALID_PARAMS, "delivery must be an object")
        if delivery.get("mode") != "webhook":
            raise EventsError(UNSUPPORTED, "Only webhook delivery mode is supported")

        url = delivery.get("url")
        try:
            check_url(url)
        except ValueError as exc:
            raise EventsError(INVALID_PARAMS, str(exc)) from None

        sub_id = "sub_" + hashlib.sha256(canonical([principal, url, name, {"channel": channel}]).encode("utf-8")).hexdigest()[:24]

        if method == "events/unsubscribe":
            self.store.delete_subscription(sub_id)
            return {}

        # events/subscribe
        secret = delivery.get("secret")
        try:
            decode_secret(secret)
        except ValueError as exc:
            raise EventsError(INVALID_PARAMS, str(exc)) from None

        ttl_ms = params.get("ttlMs")
        if ttl_ms is None:
            ttl_ms = DEFAULT_TTL_MS
        if not isinstance(ttl_ms, int) or isinstance(ttl_ms, bool):
            raise EventsError(INVALID_PARAMS, "ttlMs must be an integer")
        ttl_ms = max(MIN_TTL_MS, min(MAX_TTL_MS, ttl_ms))

        now = self.clock()
        self.store.prune_subscriptions(now)
        active = self.store.active_subscriptions(now=now)
        if not any(s["id"] == sub_id for s in active) and len(active) >= MAX_SUBSCRIPTIONS:
            raise EventsError(EXHAUSTED, "Maximum active subscriptions reached")

        cache_key = hashlib.sha256(canonical([url, hashlib.sha256(secret.encode("utf-8")).hexdigest()]).encode("utf-8")).hexdigest()
        if not self.store.is_callback_verified(cache_key, now=now):
            self._verify_callback(url, secret, sub_id)
            self.store.mark_callback_verified(cache_key, now=now)

        expires_at = now + ttl_ms / 1000.0
        old = self.store.upsert_subscription(
            sub_id=sub_id,
            event_name=name,
            channel=channel,
            principal=principal,
            url=url,
            secret=secret,
            expires_at=expires_at,
            now=now,
        )
        result: dict = {
            "id": sub_id,
            "refreshBefore": iso_utc(expires_at),
            "cursor": None,
            "truncated": False,
        }
        if old:
            result["deliveryStatus"] = {
                "active": True,
                "lastError": old.get("last_error"),
                "lastDeliveryAt": iso_utc(old["last_delivery_at"]) if old.get("last_delivery_at") else None,
            }
        return result

    def _verify_callback(self, url: str, secret: str, sub_id: str) -> None:
        challenge = secrets.token_urlsafe(32)
        body = canonical({"type": "verification", "challenge": challenge}).encode("utf-8")
        headers = signed_headers(secret, f"msg_verify_{secrets.token_hex(12)}", sub_id, body, self.clock())
        try:
            status, reply = self.post(url, body, headers)
        except CallbackError as exc:
            raise EventsError(CALLBACK_ERROR, "Callback verification failed", {"reason": exc.reason}) from None
        if not 200 <= status < 300:
            raise EventsError(CALLBACK_ERROR, "Callback verification failed", {"reason": status_reason(status)})
        try:
            echoed = json.loads(reply.decode("utf-8")).get("challenge")
        except (ValueError, AttributeError, UnicodeError):
            echoed = None
        if not isinstance(echoed, str) or not hmac.compare_digest(echoed.encode("utf-8"), challenge.encode("utf-8")):
            raise EventsError(CALLBACK_ERROR, "Callback verification failed", {"reason": "challenge_failed"})

    def dispatch_task(
        self,
        task: dict,
        *,
        kind: str = "task",
        followup_text: str = "",
        dispatch_prompt: str = "",
        subscription_id: str | None = None,
        workspace_aliases: list[str] | None = None,
    ) -> list[dict]:
        channel = task.get("channel") or DEFAULT_CHANNEL
        subs = self.store.active_subscriptions(event_name=EVENT_TASK_CREATED, channel=channel, now=self.clock())
        if subscription_id:
            filtered = [s for s in subs if s["id"] == subscription_id]
            if filtered:
                subs = filtered
        if not subs:
            self.store.set_delivery_status(
                task["request_id"],
                "waiting_dot_poll",
                "No active webhook subscription; waiting for Dot poll or subscription",
                now=self.clock(),
            )
            return []

        eff_task = {**task, "prompt": dispatch_prompt} if dispatch_prompt else task
        event, body = _bounded_event(
            eff_task,
            kind=kind,
            followup_text=followup_text,
            dot_only_mode=self.dot_only_mode,
            workspace_aliases=workspace_aliases,
        )
        outcomes = []
        any_ok = False
        for sub in subs:
            outcome = self._deliver_one(sub, event["eventId"], body)
            self.store.record_delivery(
                sub["id"],
                accepted=outcome["accepted"],
                status=outcome["status"],
                error=outcome["error"],
                now=self.clock(),
            )
            outcomes.append(outcome)
            if outcome["accepted"]:
                any_ok = True
        self.store.set_delivery_status(
            task["request_id"],
            "dispatched" if any_ok else "delivery_failed",
            f"Webhook dispatched to {sum(1 for o in outcomes if o['accepted'])}/{len(outcomes)} subscription(s)",
            now=self.clock(),
        )
        return outcomes

    def _deliver_one(self, sub: dict, event_id: str, body: bytes) -> dict:
        status, error, attempts = None, None, 0
        for delay in (0, *RETRY_DELAYS):
            if delay:
                self.sleep(delay)
            attempts += 1
            try:
                status, _ = self.post(
                    sub["url"],
                    body,
                    signed_headers(sub["secret"], event_id, sub["id"], body, self.clock()),
                )
            except CallbackError as exc:
                status, error = None, exc.reason
                continue
            if 200 <= status < 300:
                return {"subscription": sub["id"], "accepted": True, "status": status, "attempts": attempts, "error": None}
            error = status_reason(status)
            if not (status in (408, 425, 429) or status >= 500):
                break
        return {"subscription": sub["id"], "accepted": False, "status": status, "attempts": attempts, "error": error}

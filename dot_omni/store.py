from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path


def iso_utc(epoch: float | None = None) -> str:
    ts = time.time() if epoch is None else epoch
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class Store:
    """Thread-safe SQLite WAL store for Dot tasks, progress logs, and MCP Event subscriptions."""

    def __init__(self, db_path: str | Path):
        self.path = Path(db_path)
        if str(db_path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if os.name != "nt":
                try:
                    os.chmod(self.path.parent, 0o700)
                except OSError:
                    pass
        self._lock = threading.RLock()
        self.db = sqlite3.connect(str(db_path), check_same_thread=False, timeout=15)
        if str(db_path) != ":memory:" and os.name != "nt" and self.path.exists():
            try:
                os.chmod(self.path, 0o600)
            except OSError:
                pass
        self.db.row_factory = sqlite3.Row
        with self._lock:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA foreign_keys=ON")
            self.db.executescript(
                """
                CREATE TABLE IF NOT EXISTS subscriptions (
                    id TEXT PRIMARY KEY,
                    event_name TEXT NOT NULL,
                    channel TEXT NOT NULL DEFAULT 'bb-dot',
                    principal TEXT NOT NULL,
                    url TEXT NOT NULL,
                    secret TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    refreshed_at REAL NOT NULL,
                    expires_at REAL NOT NULL,
                    delivered INTEGER NOT NULL DEFAULT 0,
                    last_delivery_at REAL,
                    last_error TEXT
                );
                CREATE TABLE IF NOT EXISTS verified_callbacks (
                    cache_key TEXT PRIMARY KEY,
                    verified_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS tasks (
                    request_id TEXT PRIMARY KEY,
                    idempotency_key TEXT UNIQUE,
                    channel TEXT NOT NULL DEFAULT 'bb-dot',
                    subscription_id TEXT,
                    thread_id TEXT NOT NULL DEFAULT '',
                    source TEXT NOT NULL DEFAULT 'cli',
                    environment TEXT NOT NULL DEFAULT 'auto',
                    model_hint TEXT NOT NULL DEFAULT '',
                    effort_hint TEXT NOT NULL DEFAULT '',
                    prompt TEXT NOT NULL,
                    reply TEXT DEFAULT '',
                    reply_status TEXT NOT NULL DEFAULT 'pending',
                    delivery_status TEXT NOT NULL DEFAULT 'queued',
                    progress_text TEXT DEFAULT '',
                    files_json TEXT NOT NULL DEFAULT '[]',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS task_updates (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    request_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    message TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    FOREIGN KEY(request_id) REFERENCES tasks(request_id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS attachments (
                    id TEXT PRIMARY KEY,
                    request_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    mime_type TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL,
                    data_b64 TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    FOREIGN KEY(request_id) REFERENCES tasks(request_id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(reply_status, created_at);
                CREATE INDEX IF NOT EXISTS idx_attachments_req ON attachments(request_id);
                """
            )
            # Lightweight schema migration for existing DBs
            cols = {r["name"] for r in self.db.execute("PRAGMA table_info(tasks)").fetchall()}
            if "thread_id" not in cols:
                self.db.execute("ALTER TABLE tasks ADD COLUMN thread_id TEXT NOT NULL DEFAULT ''")
            self.db.commit()

    def close(self) -> None:
        with self._lock:
            self.db.close()

    # -- subscriptions -------------------------------------------------------
    def prune_subscriptions(self, now: float | None = None, verify_ttl: float = 86400.0) -> None:
        now = time.time() if now is None else now
        with self._lock, self.db:
            self.db.execute("DELETE FROM subscriptions WHERE expires_at <= ?", (now,))
            self.db.execute("DELETE FROM verified_callbacks WHERE verified_at <= ?", (now - verify_ttl,))

    def is_callback_verified(self, cache_key: str, now: float | None = None, verify_ttl: float = 86400.0) -> bool:
        now = time.time() if now is None else now
        with self._lock:
            row = self.db.execute(
                "SELECT verified_at FROM verified_callbacks WHERE cache_key=?", (cache_key,)
            ).fetchone()
            return bool(row and now - row["verified_at"] <= verify_ttl)

    def mark_callback_verified(self, cache_key: str, now: float | None = None) -> None:
        now = time.time() if now is None else now
        with self._lock, self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO verified_callbacks(cache_key, verified_at) VALUES (?, ?)",
                (cache_key, now),
            )

    def upsert_subscription(
        self,
        sub_id: str,
        event_name: str,
        channel: str,
        principal: str,
        url: str,
        secret: str,
        expires_at: float,
        now: float | None = None,
    ) -> dict | None:
        now = time.time() if now is None else now
        with self._lock, self.db:
            old_row = self.db.execute("SELECT * FROM subscriptions WHERE id=?", (sub_id,)).fetchone()
            old = dict(old_row) if old_row else None
            if old:
                self.db.execute(
                    """UPDATE subscriptions
                       SET event_name=?, channel=?, principal=?, url=?, secret=?, refreshed_at=?, expires_at=?
                       WHERE id=?""",
                    (event_name, channel, principal, url, secret, now, expires_at, sub_id),
                )
            else:
                self.db.execute(
                    """INSERT INTO subscriptions
                       (id, event_name, channel, principal, url, secret, created_at, refreshed_at, expires_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (sub_id, event_name, channel, principal, url, secret, now, now, expires_at),
                )
            return old

    def delete_subscription(self, sub_id: str) -> bool:
        with self._lock, self.db:
            cur = self.db.execute("DELETE FROM subscriptions WHERE id=?", (sub_id,))
            return cur.rowcount > 0

    def active_subscriptions(self, event_name: str | None = None, channel: str | None = None, now: float | None = None) -> list[dict]:
        now = time.time() if now is None else now
        self.prune_subscriptions(now)
        query = "SELECT * FROM subscriptions WHERE expires_at > ?"
        args: list = [now]
        if event_name:
            query += " AND event_name=?"
            args.append(event_name)
        if channel:
            query += " AND channel=?"
            args.append(channel)
        query += " ORDER BY (last_error IS NULL) DESC, COALESCE(last_delivery_at, 0) DESC, refreshed_at DESC"
        with self._lock:
            return [dict(r) for r in self.db.execute(query, args).fetchall()]

    def record_delivery(self, sub_id: str, *, accepted: bool, status: int | None, error: str | None, now: float | None = None) -> None:
        now = time.time() if now is None else now
        with self._lock, self.db:
            if status == 410:
                self.db.execute("DELETE FROM subscriptions WHERE id=?", (sub_id,))
                return
            if accepted:
                self.db.execute(
                    "UPDATE subscriptions SET delivered=delivered+1, last_delivery_at=?, last_error=NULL WHERE id=?",
                    (now, sub_id),
                )
            else:
                self.db.execute("UPDATE subscriptions SET last_error=? WHERE id=?", (error or "failed", sub_id))

    def public_subscriptions(self, now: float | None = None) -> list[dict]:
        from urllib.parse import urlsplit

        now = time.time() if now is None else now
        subs = self.active_subscriptions(now=now)
        return [
            {
                "id": s["id"],
                "event_name": s["event_name"],
                "channel": s["channel"],
                "callback_host": urlsplit(s["url"]).hostname or "",
                "created_at": iso_utc(s["created_at"]),
                "expires_at": iso_utc(s["expires_at"]),
                "expires_in_hours": round(max(0.0, (s["expires_at"] - now) / 3600.0), 1),
                "expiring_soon": (s["expires_at"] - now) < 24 * 3600.0,
                "delivered": s["delivered"],
                "last_delivery_at": iso_utc(s["last_delivery_at"]) if s["last_delivery_at"] else None,
                "last_error": s["last_error"],
            }
            for s in subs
        ]

    # -- tasks ---------------------------------------------------------------
    def create_task(
        self,
        prompt: str,
        *,
        channel: str = "bb-dot",
        subscription_id: str | None = None,
        thread_id: str = "",
        idempotency_key: str | None = None,
        source: str = "cli",
        environment: str = "auto",
        model_hint: str = "",
        effort_hint: str = "",
        attachments: list[dict] | None = None,
        now: float | None = None,
    ) -> tuple[dict, bool]:
        now = time.time() if now is None else now
        with self._lock, self.db:
            if idempotency_key:
                existing = self.db.execute(
                    "SELECT * FROM tasks WHERE idempotency_key=?", (idempotency_key,)
                ).fetchone()
                if existing:
                    return self._row_to_task(existing), False
            request_id = "req_" + uuid.uuid4().hex[:20]
            self.db.execute(
                """INSERT INTO tasks
                   (request_id, idempotency_key, channel, subscription_id, thread_id, source, environment,
                    model_hint, effort_hint, prompt, reply_status, delivery_status, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', 'queued', ?, ?)""",
                (
                    request_id,
                    idempotency_key,
                    channel,
                    subscription_id,
                    (thread_id or "")[:120],
                    source,
                    environment,
                    model_hint,
                    effort_hint,
                    prompt,
                    now,
                    now,
                ),
            )
            for idx, att in enumerate(attachments or []):
                att_id = f"att_{idx + 1}_{uuid.uuid4().hex[:8]}"
                name = str(att.get("name") or f"file_{idx + 1}")[:200]
                mime = str(att.get("mime_type") or att.get("type") or "application/octet-stream")[:120]
                b64 = str(att.get("data_base64") or att.get("data") or "")
                size_bytes = int(att.get("size_bytes") or (len(b64) * 3 // 4))
                self.db.execute(
                    """INSERT INTO attachments (id, request_id, name, mime_type, size_bytes, data_b64, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (att_id, request_id, name, mime, size_bytes, b64, now),
                )
            self.db.execute(
                "INSERT INTO task_updates(request_id, kind, message, created_at) VALUES (?, 'created', ?, ?)",
                (request_id, f"Task queued from {source} ({environment}, attachments={len(attachments or [])})", now),
            )
            row = self.db.execute("SELECT * FROM tasks WHERE request_id=?", (request_id,)).fetchone()
            return self._row_to_task(row), True

    def list_attachments(self, request_id: str) -> list[dict]:
        with self._lock:
            rows = self.db.execute(
                "SELECT id, name, mime_type, size_bytes, created_at FROM attachments WHERE request_id=? ORDER BY id ASC",
                (request_id,),
            ).fetchall()
            out = []
            for r in rows:
                mime = r["mime_type"]
                kind = "image" if mime.startswith("image/") else ("text" if mime.startswith("text/") else "file")
                out.append({
                    "id": r["id"],
                    "name": r["name"],
                    "mime_type": mime,
                    "size_bytes": r["size_bytes"],
                    "kind": kind,
                })
            return out

    def get_attachment(self, request_id: str, attachment_id: str) -> dict | None:
        with self._lock:
            row = self.db.execute(
                "SELECT id, request_id, name, mime_type, size_bytes, data_b64, created_at FROM attachments WHERE request_id=? AND id=?",
                (request_id, attachment_id),
            ).fetchone()
            return dict(row) if row else None

    def list_attachments_with_data(self, request_id: str) -> list[dict]:
        with self._lock:
            rows = self.db.execute(
                "SELECT id, request_id, name, mime_type, size_bytes, data_b64, created_at FROM attachments WHERE request_id=? ORDER BY id ASC",
                (request_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def add_attachments(self, request_id: str, attachments: list[dict], now: float | None = None) -> list[dict]:
        now = time.time() if now is None else now
        added: list[dict] = []
        if not attachments:
            return added
        with self._lock, self.db:
            existing_count = self.db.execute(
                "SELECT COUNT(*) FROM attachments WHERE request_id=?", (request_id,)
            ).fetchone()[0]
            for idx, att in enumerate(attachments):
                att_id = f"att_{existing_count + idx + 1}_{uuid.uuid4().hex[:8]}"
                name = str(att.get("name") or f"file_{existing_count + idx + 1}")[:200]
                mime = str(att.get("mime_type") or att.get("type") or "application/octet-stream")[:120]
                b64 = str(att.get("data_base64") or att.get("data") or "")
                size_bytes = int(att.get("size_bytes") or (len(b64) * 3 // 4))
                self.db.execute(
                    """INSERT INTO attachments (id, request_id, name, mime_type, size_bytes, data_b64, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (att_id, request_id, name, mime, size_bytes, b64, now),
                )
                added.append({"id": att_id, "name": name, "mime_type": mime, "size_bytes": size_bytes})
        return added

    def add_reply_files(self, request_id: str, files: list[dict], now: float | None = None) -> bool:
        now = time.time() if now is None else now
        if not files:
            return False
        with self._lock, self.db:
            row = self.db.execute("SELECT files_json, reply_status FROM tasks WHERE request_id=?", (request_id,)).fetchone()
            if not row or row["reply_status"] == "cancelled":
                return False
            try:
                cur = json.loads(row["files_json"] or "[]")
            except ValueError:
                cur = []
            for f in files:
                if isinstance(f, dict) and f.get("name") and f.get("content") is not None:
                    cur.append({
                        "name": str(f["name"])[:200],
                        "content": str(f["content"])[:200000],
                        "mime_type": str(f.get("mime_type") or "text/plain")[:120],
                    })
            self.db.execute(
                "UPDATE tasks SET files_json=?, updated_at=? WHERE request_id=?",
                (json.dumps(cur, ensure_ascii=False), now, request_id),
            )
            self.db.execute(
                "INSERT INTO task_updates(request_id, kind, message, created_at) VALUES (?, 'artifact', ?, ?)",
                (request_id, f"Saved {len(files)} artifact file(s)", now),
            )
            return True

    def list_threads(self, limit: int = 30) -> list[dict]:
        lim = max(1, min(100, int(limit or 30)))
        with self._lock:
            rows = self.db.execute(
                """SELECT thread_id,
                          COUNT(*) AS turns,
                          MAX(updated_at) AS last_active,
                          MIN(created_at) AS first_created
                   FROM tasks
                   WHERE thread_id != ''
                   GROUP BY thread_id
                   ORDER BY last_active DESC
                   LIMIT ?""",
                (lim,),
            ).fetchall()
            out = []
            for r in rows:
                latest = self.db.execute(
                    "SELECT request_id, prompt, reply, reply_status FROM tasks WHERE thread_id=? ORDER BY created_at DESC LIMIT 1",
                    (r["thread_id"],),
                ).fetchone()
                out.append({
                    "thread_id": r["thread_id"],
                    "turns": int(r["turns"]),
                    "last_active": iso_utc(r["last_active"]),
                    "first_created": iso_utc(r["first_created"]),
                    "last_request_id": latest["request_id"] if latest else "",
                    "last_prompt": (latest["prompt"] or "")[:180] if latest else "",
                    "last_reply": (latest["reply"] or "")[:240] if latest else "",
                    "last_status": latest["reply_status"] if latest else "",
                })
            return out

    def get_thread_history(self, thread_id: str, limit: int = 12) -> list[dict]:
        tid = (thread_id or "").strip()
        if not tid:
            return []
        lim = max(1, min(50, int(limit or 12)))
        with self._lock:
            rows = self.db.execute(
                "SELECT * FROM tasks WHERE thread_id=? ORDER BY created_at DESC LIMIT ?",
                (tid, lim),
            ).fetchall()
            return [self._row_to_task(r) for r in reversed(rows)]

    def search_tasks(self, query: str, limit: int = 15) -> list[dict]:
        q = (query or "").strip().lower()
        if not q:
            return []
        lim = max(1, min(50, int(limit or 15)))
        like = f"%{q}%"
        with self._lock:
            rows = self.db.execute(
                """SELECT * FROM tasks
                   WHERE LOWER(prompt) LIKE ? OR LOWER(reply) LIKE ? OR LOWER(thread_id) LIKE ?
                   ORDER BY created_at DESC LIMIT ?""",
                (like, like, like, lim),
            ).fetchall()
            return [self._row_to_task(r) for r in rows]

    def prune_old_attachments(self, retention_days: int = 7, now: float | None = None) -> int:
        """Delete old base64 attachment blobs while keeping task text/replies intact so disk stays tiny."""
        if retention_days <= 0:
            return 0
        cutoff = (time.time() if now is None else now) - retention_days * 86400.0
        with self._lock, self.db:
            cur = self.db.execute("DELETE FROM attachments WHERE created_at < ?", (cutoff,))
            deleted = int(cur.rowcount or 0)
        if deleted > 0 and str(self.path) != ":memory:":
            with self._lock:
                self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        return deleted

    def stats(self) -> dict:
        with self._lock:
            tasks_total = self.db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
            threads_total = self.db.execute("SELECT COUNT(DISTINCT thread_id) FROM tasks WHERE thread_id != ''").fetchone()[0]
            att_row = self.db.execute("SELECT COUNT(*), COALESCE(SUM(size_bytes), 0) FROM attachments").fetchone()
            db_bytes = self.path.stat().st_size if str(self.path) != ":memory:" and self.path.exists() else 0
            return {
                "tasks_total": int(tasks_total),
                "threads_total": int(threads_total),
                "attachments_count": int(att_row[0]),
                "attachments_bytes": int(att_row[1]),
                "db_bytes": int(db_bytes),
            }

    def get_task(self, request_id: str) -> dict | None:
        with self._lock:
            row = self.db.execute("SELECT * FROM tasks WHERE request_id=?", (request_id,)).fetchone()
            if not row:
                return None
            task = self._row_to_task(row)
            updates = self.db.execute(
                "SELECT kind, message, created_at FROM task_updates WHERE request_id=? ORDER BY id ASC",
                (request_id,),
            ).fetchall()
            task["updates"] = [
                {"kind": u["kind"], "message": u["message"], "at": iso_utc(u["created_at"])} for u in updates
            ]
            return task

    def list_tasks(self, *, status: str | None = None, thread_id: str | None = None, limit: int = 50) -> list[dict]:
        query = "SELECT * FROM tasks"
        conds: list[str] = []
        args: list = []
        if status:
            conds.append("reply_status=?")
            args.append(status)
        if thread_id:
            conds.append("thread_id=?")
            args.append(thread_id)
        if conds:
            query += " WHERE " + " AND ".join(conds)
        query += " ORDER BY created_at DESC LIMIT ?"
        args.append(max(1, min(200, int(limit))))
        with self._lock:
            return [self._row_to_task(r) for r in self.db.execute(query, args).fetchall()]

    def set_delivery_status(self, request_id: str, delivery_status: str, note: str = "", now: float | None = None) -> None:
        now = time.time() if now is None else now
        with self._lock, self.db:
            self.db.execute(
                "UPDATE tasks SET delivery_status=?, updated_at=? WHERE request_id=?",
                (delivery_status, now, request_id),
            )
            if note:
                self.db.execute(
                    "INSERT INTO task_updates(request_id, kind, message, created_at) VALUES (?, 'delivery', ?, ?)",
                    (request_id, note, now),
                )

    def add_progress(self, request_id: str, message: str, status: str = "running", now: float | None = None) -> bool:
        now = time.time() if now is None else now
        with self._lock, self.db:
            row = self.db.execute("SELECT reply_status FROM tasks WHERE request_id=?", (request_id,)).fetchone()
            if not row or row["reply_status"] in ("replied", "cancelled"):
                return False
            self.db.execute(
                "UPDATE tasks SET progress_text=?, delivery_status=?, updated_at=? WHERE request_id=?",
                (message[:4000], status[:40], now, request_id),
            )
            self.db.execute(
                "INSERT INTO task_updates(request_id, kind, message, created_at) VALUES (?, 'progress', ?, ?)",
                (request_id, message[:4000], now),
            )
            return True

    def add_followup(self, request_id: str, message: str, now: float | None = None) -> bool:
        now = time.time() if now is None else now
        with self._lock, self.db:
            row = self.db.execute("SELECT prompt, reply_status FROM tasks WHERE request_id=?", (request_id,)).fetchone()
            if not row or row["reply_status"] == "cancelled":
                return False
            appended = row["prompt"] + "\n\n[Follow-up]\n" + message
            self.db.execute(
                "UPDATE tasks SET prompt=?, reply_status='pending', updated_at=? WHERE request_id=?",
                (appended[:60000], now, request_id),
            )
            self.db.execute(
                "INSERT INTO task_updates(request_id, kind, message, created_at) VALUES (?, 'followup', ?, ?)",
                (request_id, message[:4000], now),
            )
            return True

    def complete_task(self, request_id: str, reply: str, files: list[dict] | None = None, now: float | None = None) -> bool:
        now = time.time() if now is None else now
        with self._lock, self.db:
            row = self.db.execute("SELECT reply_status, files_json FROM tasks WHERE request_id=?", (request_id,)).fetchone()
            if not row:
                return False
            if row["reply_status"] == "cancelled":
                return False
            try:
                existing_files = json.loads(row["files_json"] or "[]")
            except ValueError:
                existing_files = []
            merged_files = list(existing_files)
            for f in files or []:
                if isinstance(f, dict) and f.get("name") and f.get("content") is not None:
                    merged_files.append({
                        "name": str(f["name"])[:200],
                        "content": str(f["content"])[:200000],
                        "mime_type": str(f.get("mime_type") or "text/plain")[:120],
                    })
            files_json = json.dumps(merged_files, ensure_ascii=False)
            self.db.execute(
                """UPDATE tasks
                   SET reply=?, reply_status='replied', delivery_status='delivered', files_json=?, updated_at=?
                   WHERE request_id=?""",
                (reply[:200000], files_json, now, request_id),
            )
            self.db.execute(
                "INSERT INTO task_updates(request_id, kind, message, created_at) VALUES (?, 'replied', ?, ?)",
                (request_id, f"Final reply received ({len(reply)} chars)", now),
            )
            return True

    def cancel_task(self, request_id: str, reason: str = "Cancelled by user", now: float | None = None) -> bool:
        now = time.time() if now is None else now
        with self._lock, self.db:
            cur = self.db.execute(
                """UPDATE tasks
                   SET reply_status='cancelled', delivery_status='cancelled', updated_at=?
                   WHERE request_id=? AND reply_status='pending'""",
                (now, request_id),
            )
            if cur.rowcount:
                self.db.execute(
                    "INSERT INTO task_updates(request_id, kind, message, created_at) VALUES (?, 'cancelled', ?, ?)",
                    (request_id, reason[:500], now),
                )
            return cur.rowcount > 0

    def _row_to_task(self, row: sqlite3.Row) -> dict:
        d = dict(row)
        try:
            d["files"] = json.loads(d.pop("files_json", "[]") or "[]")
        except ValueError:
            d["files"] = []
        d["attachments"] = self.list_attachments(d["request_id"])
        d["created_iso"] = iso_utc(d["created_at"])
        d["updated_iso"] = iso_utc(d["updated_at"])
        return d

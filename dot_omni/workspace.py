"""Safe opt-in read-only local workspace access for ChatGPT Dot.

Disabled by default (`workspace_roots: []`). Only when the owner explicitly adds
a directory via `dot-omni workspace add <dir>` can Dot inspect files inside those
roots. Strictly blocks path traversal, symlinks escaping roots, binary blobs,
and common secret/credential filenames.
"""
from __future__ import annotations

import os
from pathlib import Path

IGNORED_DIRS = {
    ".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv",
    ".mypy_cache", ".pytest_cache", ".ruff_cache", "dist", "build", ".next",
    ".nuxt", "target", ".idea", ".vs", "coverage",
}

BLOCKED_BASENAMES = {
    ".env", ".env.local", ".env.production", ".env.development", ".env.test",
    "id_rsa", "id_ed25519", "id_ecdsa", "id_dsa", "credentials.json",
    "secrets.json", "service-account.json", ".npmrc", ".pypirc", ".netrc",
    "dot.json", "config.json",
}

BLOCKED_EXTS = {
    ".pem", ".key", ".p12", ".pfx", ".jks", ".keystore", ".kdbx", ".sqlite",
    ".sqlite3", ".db", ".exe", ".dll", ".so", ".dylib", ".zip", ".tar",
    ".gz", ".7z", ".rar", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".ico",
    ".mp4", ".mp3", ".wav", ".pdf", ".woff", ".woff2", ".ttf",
}

BLOCKED_SUBSTRINGS = ("secret", "private_key", "privkey", "credential", "token.json")


def is_sensitive_path(path: Path) -> bool:
    name = path.name.lower()
    if name in BLOCKED_BASENAMES or name.startswith(".env."):
        return True
    if path.suffix.lower() in BLOCKED_EXTS:
        return True
    if any(tok in name for tok in BLOCKED_SUBSTRINGS):
        return True
    return False


class WorkspaceSandbox:
    def __init__(self, roots: list[str] | None = None):
        resolved: list[tuple[str, Path]] = []
        seen: set[Path] = set()
        for raw in roots or []:
            if not raw:
                continue
            p = Path(raw).expanduser().resolve()
            if p.is_dir() and p not in seen:
                seen.add(p)
                alias = p.name or str(p)
                if any(a == alias for a, _ in resolved):
                    alias = f"{alias}_{len(resolved) + 1}"
                resolved.append((alias, p))
        self.roots = resolved

    @property
    def enabled(self) -> bool:
        return bool(self.roots)

    def _resolve_target(self, rel_path: str) -> tuple[str, Path, Path]:
        if not self.roots:
            raise ValueError("Workspace access is disabled. Add a root with: dot-omni workspace add <dir>")
        cleaned = (rel_path or "").strip().replace("\\", "/").lstrip("/")
        if not cleaned:
            alias, root = self.roots[0]
            return alias, root, root
        parts = cleaned.split("/", 1)
        if len(self.roots) > 1:
            for alias, root in self.roots:
                if parts[0] == alias:
                    sub = parts[1] if len(parts) > 1 else ""
                    target = (root / sub).resolve()
                    if not target.is_relative_to(root):
                        raise ValueError("Path escapes allowed workspace root")
                    return alias, root, target
        alias, root = self.roots[0]
        if parts[0] == alias:
            sub = parts[1] if len(parts) > 1 else ""
        else:
            sub = cleaned
        target = (root / sub).resolve()
        if not target.is_relative_to(root):
            raise ValueError("Path escapes allowed workspace root")
        return alias, root, target

    def list_files(self, subpath: str = "", max_entries: int = 80) -> dict:
        max_entries = max(1, min(200, int(max_entries or 80)))
        if not subpath.strip() and len(self.roots) > 1:
            return {
                "roots": [alias for alias, _ in self.roots],
                "entries": [{"path": alias + "/", "type": "dir"} for alias, _ in self.roots],
            }
        alias, root, target = self._resolve_target(subpath)
        if not target.exists():
            raise ValueError(f"Path not found: {subpath}")
        if target.is_file():
            if is_sensitive_path(target):
                raise ValueError("Access to sensitive or binary file is blocked")
            rel = target.relative_to(root).as_posix()
            return {"root": alias, "entries": [{"path": f"{alias}/{rel}", "type": "file", "size_bytes": target.stat().st_size}]}

        entries: list[dict] = []
        truncated = False
        for dirpath, dirnames, filenames in os.walk(target):
            dirnames[:] = sorted(d for d in dirnames if d not in IGNORED_DIRS and not d.startswith("."))
            cur_dir = Path(dirpath)
            if not cur_dir.resolve().is_relative_to(root):
                dirnames.clear()
                continue
            for fn in sorted(filenames):
                fp = cur_dir / fn
                if is_sensitive_path(fp):
                    continue
                try:
                    rfp = fp.resolve()
                    if not rfp.is_relative_to(root):
                        continue
                    rel = rfp.relative_to(root).as_posix()
                    entries.append({"path": f"{alias}/{rel}", "type": "file", "size_bytes": rfp.stat().st_size})
                except OSError:
                    continue
                if len(entries) >= max_entries:
                    truncated = True
                    break
            if truncated:
                break
        return {"root": alias, "subpath": subpath, "count": len(entries), "truncated": truncated, "entries": entries}

    def read_file(self, rel_path: str, start_line: int = 1, end_line: int = 200) -> dict:
        alias, root, target = self._resolve_target(rel_path)
        if not target.is_file():
            raise ValueError(f"File not found: {rel_path}")
        if is_sensitive_path(target):
            raise ValueError("Reading sensitive or binary files is blocked by workspace sandbox")
        size = target.stat().st_size
        if size > 1_000_000:
            raise ValueError("File exceeds 1 MB workspace read limit")
        raw = target.read_bytes()
        if b"\x00" in raw[:4096]:
            raise ValueError("Binary file cannot be read as text")
        lines = raw.decode("utf-8", errors="replace").splitlines()
        start = max(1, int(start_line or 1))
        end = max(start, min(start + 399, int(end_line or (start + 199))))
        sliced = lines[start - 1 : end]
        numbered = "\n".join(f"{start + i}: {line}" for i, line in enumerate(sliced))
        return {
            "path": f"{alias}/{target.relative_to(root).as_posix()}",
            "total_lines": len(lines),
            "start_line": start,
            "end_line": min(end, len(lines)),
            "content": numbered[:40000],
        }

    def search_text(self, query: str, subpath: str = "", max_matches: int = 30) -> dict:
        needle = (query or "").strip().lower()
        if len(needle) < 2:
            raise ValueError("Query must be at least 2 characters")
        max_matches = max(1, min(60, int(max_matches or 30)))
        targets = [self._resolve_target(subpath)] if subpath.strip() else [(a, r, r) for a, r in self.roots]
        matches: list[dict] = []
        for alias, root, base in targets:
            for dirpath, dirnames, filenames in os.walk(base):
                dirnames[:] = sorted(d for d in dirnames if d not in IGNORED_DIRS and not d.startswith("."))
                cur_dir = Path(dirpath)
                for fn in sorted(filenames):
                    fp = cur_dir / fn
                    if is_sensitive_path(fp):
                        continue
                    try:
                        rfp = fp.resolve()
                        if not rfp.is_relative_to(root) or rfp.stat().st_size > 512_000:
                            continue
                        raw = rfp.read_bytes()
                        if b"\x00" in raw[:2048]:
                            continue
                        rel = f"{alias}/{rfp.relative_to(root).as_posix()}"
                        for idx, line in enumerate(raw.decode("utf-8", errors="replace").splitlines(), 1):
                            if needle in line.lower():
                                matches.append({"path": rel, "line": idx, "snippet": line.strip()[:220]})
                                if len(matches) >= max_matches:
                                    return {"query": query, "count": len(matches), "truncated": True, "matches": matches}
                    except OSError:
                        continue
        return {"query": query, "count": len(matches), "truncated": False, "matches": matches}

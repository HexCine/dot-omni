"""Safe opt-in read-only local workspace access for ChatGPT Dot.

Disabled by default (`workspace_roots: []`). Only when the owner explicitly adds
a directory via `dot-omni workspace add <dir>` (or the local Dashboard) can Dot
inspect files inside those roots. Supports directory-aware listing, glob filters,
paginated text/code reading, native MCP vision for images, and PDF/Office text
extraction. Strictly blocks path traversal, symlinks escaping roots, raw binaries,
databases, archives, and common secret/credential filenames.
"""
from __future__ import annotations

import base64
import fnmatch
import json
import mimetypes
import os
from pathlib import Path

from .attachments import extract_office_text, extract_pdf_content, maybe_optimize_image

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

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
OFFICE_EXTS = {".docx", ".xlsx", ".pptx", ".odt"}
PDF_EXTS = {".pdf"}

BLOCKED_EXTS = {
    ".pem", ".key", ".p12", ".pfx", ".jks", ".keystore", ".kdbx", ".sqlite",
    ".sqlite3", ".db", ".exe", ".dll", ".so", ".dylib", ".zip", ".tar",
    ".gz", ".7z", ".rar", ".ico", ".mp4", ".mp3", ".wav", ".woff", ".woff2",
    ".ttf",
}

BLOCKED_SUBSTRINGS = ("secret", "private_key", "privkey", "credential", "token.json")

MAX_TEXT_FILE_BYTES = 8 * 1024 * 1024
MAX_SEARCH_FILE_BYTES = 2 * 1024 * 1024
MAX_IMAGE_FILE_BYTES = 8 * 1024 * 1024
MAX_DOC_FILE_BYTES = 12 * 1024 * 1024


def classify_file(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in IMAGE_EXTS:
        return "image"
    if ext in PDF_EXTS:
        return "pdf"
    if ext in OFFICE_EXTS:
        return "office"
    return "text"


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

    @property
    def aliases(self) -> list[str]:
        return [alias for alias, _ in self.roots]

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

    @staticmethod
    def _matches_glob(name: str, rel: str, pattern: str) -> bool:
        if not pattern:
            return True
        pat = pattern.lower()
        return fnmatch.fnmatch(name.lower(), pat) or fnmatch.fnmatch(rel.lower(), pat)

    def list_files(self, subpath: str = "", max_entries: int = 80, max_depth: int | None = None, glob: str = "") -> dict:
        max_entries = max(1, min(200, int(max_entries or 80)))
        pat = (glob or "").strip()
        if max_depth is None:
            depth_limit = 6 if pat else 2
        else:
            depth_limit = max(1, min(8, int(max_depth)))

        if not subpath.strip() and len(self.roots) > 1 and not pat:
            return {
                "roots": [alias for alias, _ in self.roots],
                "entries": [{"path": alias + "/", "type": "dir"} for alias, _ in self.roots],
            }

        if not subpath.strip() and len(self.roots) > 1 and pat:
            targets = [(a, r, r) for a, r in self.roots]
        else:
            alias, root, target = self._resolve_target(subpath)
            if not target.exists():
                raise ValueError(f"Path not found: {subpath}")
            if target.is_file():
                if is_sensitive_path(target):
                    raise ValueError("Access to sensitive or binary file is blocked")
                rel = target.relative_to(root).as_posix()
                return {
                    "root": alias,
                    "entries": [
                        {
                            "path": f"{alias}/{rel}",
                            "type": "file",
                            "kind": classify_file(target),
                            "size_bytes": target.stat().st_size,
                        }
                    ],
                }
            targets = [(alias, root, target)]

        entries: list[dict] = []
        truncated = False
        for alias, root, base in targets:
            base_resolved = base.resolve()
            for dirpath, dirnames, filenames in os.walk(base_resolved):
                cur_dir = Path(dirpath).resolve()
                if not cur_dir.is_relative_to(root):
                    dirnames.clear()
                    continue
                rel_dir = cur_dir.relative_to(base_resolved)
                cur_depth = 0 if str(rel_dir) == "." else len(rel_dir.parts)
                clean_dirs = sorted(d for d in dirnames if d not in IGNORED_DIRS and not d.startswith("."))

                # Emit subdirectories at current depth (when not filtering by filename glob)
                if not pat:
                    for d in clean_dirs:
                        dp = (cur_dir / d).resolve()
                        if not dp.is_relative_to(root):
                            continue
                        rel_d = dp.relative_to(root).as_posix()
                        entries.append({"path": f"{alias}/{rel_d}/", "type": "dir"})
                        if len(entries) >= max_entries:
                            truncated = True
                            break
                    if truncated:
                        break

                if cur_depth + 1 >= depth_limit:
                    dirnames[:] = []
                else:
                    dirnames[:] = clean_dirs

                for fn in sorted(filenames):
                    fp = cur_dir / fn
                    if is_sensitive_path(fp):
                        continue
                    try:
                        rfp = fp.resolve()
                        if not rfp.is_relative_to(root):
                            continue
                        rel = rfp.relative_to(root).as_posix()
                        if pat and not self._matches_glob(fn, rel, pat):
                            continue
                        entries.append({
                            "path": f"{alias}/{rel}",
                            "type": "file",
                            "kind": classify_file(rfp),
                            "size_bytes": rfp.stat().st_size,
                        })
                    except OSError:
                        continue
                    if len(entries) >= max_entries:
                        truncated = True
                        break
                if truncated:
                    break
            if truncated:
                break

        res = {
            "subpath": subpath,
            "max_depth": depth_limit,
            "count": len(entries),
            "truncated": truncated,
            "entries": entries,
        }
        if len(targets) == 1:
            res["root"] = targets[0][0]
        else:
            res["roots"] = [a for a, _, _ in targets]
        if pat:
            res["glob"] = pat
        return res

    def read_file(self, rel_path: str, start_line: int = 1, end_line: int = 200) -> dict:
        alias, root, target = self._resolve_target(rel_path)
        if not target.is_file():
            raise ValueError(f"File not found: {rel_path}")
        if is_sensitive_path(target):
            raise ValueError("Reading sensitive or binary files is blocked by workspace sandbox")
        kind = classify_file(target)
        if kind != "text":
            raise ValueError(f"File '{rel_path}' is a {kind} document; use MCP multimodal workspace reader")
        size = target.stat().st_size
        if size > MAX_TEXT_FILE_BYTES:
            raise ValueError(f"File exceeds {MAX_TEXT_FILE_BYTES // (1024 * 1024)} MB workspace text read limit")
        with target.open("rb") as fh:
            head = fh.read(4096)
            if b"\x00" in head:
                raise ValueError("Binary file cannot be read as text")
        start = max(1, int(start_line or 1))
        end = max(start, min(start + 399, int(end_line or (start + 199))))
        sliced: list[str] = []
        total_lines = 0
        with target.open("r", encoding="utf-8", errors="replace") as fh:
            for idx, line in enumerate(fh, 1):
                total_lines = idx
                if start <= idx <= end:
                    sliced.append(f"{idx}: {line.rstrip(chr(10)).rstrip(chr(13))}")
        numbered = "\n".join(sliced)
        return {
            "path": f"{alias}/{target.relative_to(root).as_posix()}",
            "kind": "text",
            "total_lines": total_lines,
            "start_line": start,
            "end_line": min(end, total_lines),
            "has_more": end < total_lines,
            "content": numbered[:40000],
        }

    def read_file_mcp_content(self, rel_path: str, start_line: int = 1, end_line: int = 200) -> list[dict]:
        """Read a workspace file as native MCP content blocks (text, vision image, PDF, or Office doc)."""
        alias, root, target = self._resolve_target(rel_path)
        if not target.is_file():
            raise ValueError(f"File not found: {rel_path}")
        if is_sensitive_path(target):
            raise ValueError("Reading sensitive or binary files is blocked by workspace sandbox")

        kind = classify_file(target)
        rel = f"{alias}/{target.relative_to(root).as_posix()}"
        size = target.stat().st_size

        if kind == "text":
            data = self.read_file(rel_path, start_line, end_line)
            return [{"type": "text", "text": json.dumps(data, ensure_ascii=False, indent=2)}]

        if kind == "image":
            if size > MAX_IMAGE_FILE_BYTES:
                raise ValueError(f"Image exceeds {MAX_IMAGE_FILE_BYTES // (1024 * 1024)} MB workspace image limit")
            mime = mimetypes.guess_type(target.name)[0] or "image/png"
            raw = target.read_bytes()
            opt_raw, opt_mime, _ = maybe_optimize_image(raw, mime)
            meta = {"path": rel, "kind": "image", "mime_type": opt_mime, "size_bytes": len(opt_raw)}
            return [
                {"type": "text", "text": json.dumps(meta, ensure_ascii=False)},
                {"type": "image", "data": base64.b64encode(opt_raw).decode("ascii"), "mimeType": opt_mime},
            ]

        if size > MAX_DOC_FILE_BYTES:
            raise ValueError(f"Document exceeds {MAX_DOC_FILE_BYTES // (1024 * 1024)} MB workspace document limit")
        raw = target.read_bytes()
        if kind == "pdf":
            extracted, extra_images = extract_pdf_content(raw)
            meta = {
                "path": rel,
                "kind": "pdf",
                "size_bytes": size,
                "extracted_text": extracted or "(No digital text extracted; see attached page previews if available)",
            }
            blocks: list[dict] = [{"type": "text", "text": json.dumps(meta, ensure_ascii=False, indent=2)}]
            for img_bytes, img_mime in extra_images:
                blocks.append({"type": "image", "data": base64.b64encode(img_bytes).decode("ascii"), "mimeType": img_mime})
            return blocks

        # Office (.docx, .xlsx, .pptx, .odt)
        extracted = extract_office_text(target.name, raw)
        meta = {
            "path": rel,
            "kind": "office",
            "size_bytes": size,
            "extracted_text": extracted or "(No readable text extracted from Office document)",
        }
        return [{"type": "text", "text": json.dumps(meta, ensure_ascii=False, indent=2)}]

    def search_text(self, query: str, subpath: str = "", max_matches: int = 30, glob: str = "") -> dict:
        needle = (query or "").strip().lower()
        if len(needle) < 2:
            raise ValueError("Query must be at least 2 characters")
        max_matches = max(1, min(60, int(max_matches or 30)))
        pat = (glob or "").strip()
        targets = [self._resolve_target(subpath)] if subpath.strip() else [(a, r, r) for a, r in self.roots]
        matches: list[dict] = []
        for alias, root, base in targets:
            for dirpath, dirnames, filenames in os.walk(base):
                dirnames[:] = sorted(d for d in dirnames if d not in IGNORED_DIRS and not d.startswith("."))
                cur_dir = Path(dirpath)
                for fn in sorted(filenames):
                    fp = cur_dir / fn
                    if is_sensitive_path(fp) or classify_file(fp) != "text":
                        continue
                    try:
                        rfp = fp.resolve()
                        if not rfp.is_relative_to(root) or rfp.stat().st_size > MAX_SEARCH_FILE_BYTES:
                            continue
                        rel_inside = rfp.relative_to(root).as_posix()
                        if pat and not self._matches_glob(fn, rel_inside, pat):
                            continue
                        with rfp.open("rb") as fh:
                            if b"\x00" in fh.read(2048):
                                continue
                        rel = f"{alias}/{rel_inside}"
                        with rfp.open("r", encoding="utf-8", errors="replace") as fh:
                            for idx, line in enumerate(fh, 1):
                                if needle in line.lower():
                                    matches.append({"path": rel, "line": idx, "snippet": line.strip()[:220]})
                                    if len(matches) >= max_matches:
                                        return {"query": query, "count": len(matches), "truncated": True, "matches": matches}
                    except OSError:
                        continue
        return {"query": query, "count": len(matches), "truncated": False, "matches": matches}

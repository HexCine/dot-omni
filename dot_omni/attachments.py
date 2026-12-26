"""Attachment normalization and MCP multimodal content builders.

Zero required dependencies (uses Python stdlib for PNG/JPEG/WebP/GIF pass-through,
UTF-8 text/code, and .docx/.xlsx/.pptx/.odt extraction). Automatically uses Pillow
(image downscaling for large >1.2 MB screenshots) and PyMuPDF/pypdf (PDF text &
scanned-page rendering) when installed in the host Python environment.
"""
from __future__ import annotations

import base64
import binascii
import io
import json
import mimetypes
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

MAX_ATTACHMENTS = 5
MAX_TOTAL_ATTACHMENT_BYTES = 12 * 1024 * 1024
IMAGE_COMPRESS_THRESHOLD = 1_200_000  # 1.2 MB
IMAGE_MAX_EDGE = 1600
IMAGE_MIMES = ("image/png", "image/jpeg", "image/webp", "image/gif")
TEXT_EXTS = (
    ".txt", ".md", ".json", ".csv", ".tsv", ".css", ".html", ".htm", ".xml", ".svg",
    ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".py", ".yaml", ".yml", ".toml",
    ".ini", ".cfg", ".sh", ".ps1", ".cmd", ".bat", ".sql", ".log", ".rs", ".go",
    ".java", ".c", ".cpp", ".h", ".hpp", ".cs", ".rb", ".php",
)


def maybe_optimize_image(raw: bytes, mime: str) -> tuple[bytes, str, bool]:
    """Downscale large screenshots (>1.2 MB) via optional Pillow so MCP vision payloads stay fast & reliable."""
    if len(raw) <= IMAGE_COMPRESS_THRESHOLD or not mime.startswith("image/"):
        return raw, mime, False
    try:
        from PIL import Image  # type: ignore
    except ImportError:
        return raw, mime, False
    try:
        with Image.open(io.BytesIO(raw)) as img:
            if max(img.size) > IMAGE_MAX_EDGE:
                img.thumbnail((IMAGE_MAX_EDGE, IMAGE_MAX_EDGE), Image.Resampling.LANCZOS)
            if img.mode in ("RGBA", "LA", "P"):
                bg = Image.new("RGB", img.size, (255, 255, 255))
                if img.mode == "P":
                    img = img.convert("RGBA")
                bg.paste(img, mask=img.split()[-1] if img.mode in ("RGBA", "LA") else None)
                img = bg
            elif img.mode != "RGB":
                img = img.convert("RGB")
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=84, optimize=True)
            out = buf.getvalue()
            if len(out) < len(raw):
                return out, "image/jpeg", True
    except Exception:
        pass
    return raw, mime, False


def normalize_attachments(raw_items: list | None, file_paths: list | None = None) -> list[dict]:
    out: list[dict] = []
    total = 0

    def _add(name: str, mime: str, raw: bytes) -> None:
        nonlocal total
        if len(out) >= MAX_ATTACHMENTS:
            raise ValueError(f"At most {MAX_ATTACHMENTS} attachments are allowed per task")
        opt_raw, opt_mime, _ = maybe_optimize_image(raw, mime)
        total += len(opt_raw)
        if total > MAX_TOTAL_ATTACHMENT_BYTES:
            raise ValueError(f"Total attachments exceed {MAX_TOTAL_ATTACHMENT_BYTES // (1024 * 1024)} MB limit")
        out.append({
            "name": name,
            "mime_type": opt_mime,
            "size_bytes": len(opt_raw),
            "data_base64": base64.b64encode(opt_raw).decode("ascii"),
        })

    for item in raw_items or []:
        if not isinstance(item, dict):
            continue
        name = Path(str(item.get("name") or f"file_{len(out) + 1}")).name[:200] or f"file_{len(out) + 1}"
        mime = str(item.get("mime_type") or item.get("type") or "").strip().lower()
        if not mime:
            mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
        b64 = str(item.get("data_base64") or item.get("data") or "").strip()
        if b64.startswith("data:") and "," in b64:
            header, b64 = b64.split(",", 1)
            if ";base64" in header and not item.get("mime_type"):
                mime = header[5:].split(";", 1)[0].strip().lower() or mime
        try:
            raw = base64.b64decode(b64, validate=True)
        except (binascii.Error, ValueError):
            raise ValueError(f"Attachment '{name}' is not valid base64") from None
        _add(name, mime, raw)

    for fp in file_paths or []:
        p = Path(str(fp))
        if not p.is_file():
            raise ValueError(f"File not found: {fp}")
        mime = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        _add(p.name[:200], mime, p.read_bytes())

    return out


MAX_OFFICE_XML_ENTRY_BYTES = 16 * 1024 * 1024
MAX_OFFICE_XML_TOTAL_BYTES = 32 * 1024 * 1024


def extract_office_text(name: str, raw: bytes) -> str | None:
    """Zero-dependency stdlib extractor for .docx, .xlsx, .pptx, and .odt with zip-bomb bounds."""
    low = name.lower()
    if not low.endswith((".docx", ".xlsx", ".pptx", ".odt")):
        return None
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            names = set(zf.namelist())
            read_total = 0

            def _safe_xml(member: str) -> ET.Element | None:
                nonlocal read_total
                info = zf.getinfo(member)
                if info.file_size > MAX_OFFICE_XML_ENTRY_BYTES or (read_total + info.file_size) > MAX_OFFICE_XML_TOTAL_BYTES:
                    return None
                read_total += info.file_size
                return ET.fromstring(zf.read(member))

            chunks: list[str] = []
            if low.endswith(".docx") and "word/document.xml" in names:
                root = _safe_xml("word/document.xml")
                if root is not None:
                    for p in root.iter():
                        if p.tag.endswith("}p"):
                            txt = "".join(t.text or "" for t in p.iter() if t.tag.endswith("}t"))
                            if txt.strip():
                                chunks.append(txt)
            elif low.endswith(".odt") and "content.xml" in names:
                root = _safe_xml("content.xml")
                if root is not None:
                    chunks = [t.strip() for t in root.itertext() if t and t.strip()]
            elif low.endswith(".pptx"):
                slides = sorted(
                    (n for n in names if n.startswith("ppt/slides/slide") and n.endswith(".xml")),
                    key=lambda s: int("".join(ch for ch in s if ch.isdigit()) or "0"),
                )
                for idx, sn in enumerate(slides[:30], 1):
                    root = _safe_xml(sn)
                    if root is None:
                        break
                    texts = [t.text.strip() for t in root.iter() if t.tag.endswith("}t") and t.text and t.text.strip()]
                    if texts:
                        chunks.append(f"--- Slide {idx} ---\n" + " ".join(texts))
            elif low.endswith(".xlsx"):
                shared: list[str] = []
                if "xl/sharedStrings.xml" in names:
                    sroot = _safe_xml("xl/sharedStrings.xml")
                    if sroot is not None:
                        for si in sroot.iter():
                            if si.tag.endswith("}si"):
                                shared.append("".join(t.text or "" for t in si.iter() if t.tag.endswith("}t")))
                sheets = sorted(n for n in names if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
                for sn in sheets[:6]:
                    sroot = _safe_xml(sn)
                    if sroot is None:
                        break
                    chunks.append(f"--- {sn} ---")
                    for row in sroot.iter():
                        if row.tag.endswith("}row"):
                            vals = []
                            for c in row:
                                t = c.attrib.get("t", "")
                                v_el = next((ch for ch in c if ch.tag.endswith("}v")), None)
                                val = (v_el.text or "") if v_el is not None else ""
                                if t == "s" and val.isdigit() and int(val) < len(shared):
                                    val = shared[int(val)]
                                if val:
                                    vals.append(val)
                            if vals:
                                chunks.append(" | ".join(vals))
            if chunks:
                return "\n".join(chunks)[:40000]
    except Exception:
        return None
    return None


def extract_pdf_content(raw: bytes) -> tuple[str | None, list[tuple[bytes, str]]]:
    """Optional PyMuPDF / pypdf extraction. Returns (extracted_text, preview_images_for_scanned_pdf)."""
    try:
        import fitz  # type: ignore

        doc = fitz.open(stream=raw, filetype="pdf")
        try:
            pages = []
            for idx, page in enumerate(doc[:20], 1):
                txt = (page.get_text("text") or "").strip()
                if txt:
                    pages.append(f"--- Page {idx} ---\n{txt}")
            full_text = "\n\n".join(pages)[:40000] if pages else None
            images: list[tuple[bytes, str]] = []
            # If scanned PDF (little/no digital text), render first 2 pages as vision images for Dot!
            if not full_text or len(full_text) < 40:
                for page in doc[:2]:
                    pix = page.get_pixmap(dpi=130)
                    img_bytes, img_mime, _ = maybe_optimize_image(pix.tobytes("png"), "image/png")
                    images.append((img_bytes, img_mime))
            return full_text, images
        finally:
            doc.close()
    except ImportError:
        pass
    except Exception:
        pass

    try:
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(io.BytesIO(raw))
        pages = []
        for idx, page in enumerate(reader.pages[:20], 1):
            txt = (page.extract_text() or "").strip()
            if txt:
                pages.append(f"--- Page {idx} ---\n{txt}")
        return ("\n\n".join(pages)[:40000] if pages else None), []
    except Exception:
        return None, []


def attachment_to_mcp_content(att: dict) -> list[dict]:
    name = att["name"]
    mime = (att["mime_type"] or "application/octet-stream").lower()
    b64 = att["data_b64"]
    meta = {
        "id": att["id"],
        "request_id": att["request_id"],
        "name": name,
        "mime_type": mime,
        "size_bytes": att["size_bytes"],
    }
    if mime in IMAGE_MIMES or mime.startswith("image/"):
        return [
            {"type": "text", "text": json.dumps(meta, ensure_ascii=False)},
            {"type": "image", "data": b64, "mimeType": mime},
        ]
    try:
        raw = base64.b64decode(b64)
    except Exception:
        return [{"type": "text", "text": json.dumps({**meta, "error": "corrupt base64"}, ensure_ascii=False)}]

    if mime.startswith("text/") or mime in ("application/json", "application/xml", "application/javascript") or name.lower().endswith(TEXT_EXTS):
        text = raw.decode("utf-8", errors="replace")[:60000]
        return [{"type": "text", "text": json.dumps({**meta, "text": text}, ensure_ascii=False)}]

    extracted: str | None = None
    extra_images: list[tuple[bytes, str]] = []
    if mime == "application/pdf" or name.lower().endswith(".pdf"):
        extracted, extra_images = extract_pdf_content(raw)
    else:
        extracted = extract_office_text(name, raw)

    blocks: list[dict] = [
        {"type": "text", "text": json.dumps({**meta, **({"extracted_text": extracted} if extracted else {})}, ensure_ascii=False)}
    ]
    for img_bytes, img_mime in extra_images:
        blocks.append({"type": "image", "data": base64.b64encode(img_bytes).decode("ascii"), "mimeType": img_mime})
    if len(raw) <= 3 * 1024 * 1024 and not extra_images:
        blocks.append({
            "type": "resource",
            "resource": {
                "uri": f"dot-omni://attachments/{att['request_id']}/{att['id']}/{name}",
                "mimeType": mime,
                "blob": b64,
            },
        })
    return blocks

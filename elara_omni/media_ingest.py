"""Universal Multimodal Attachment Ingestor (MarkItDown-inspired, zero-dependency offline core).

Parses uploaded documents (PDF, DOCX, XLSX, PPTX, CSV, TXT, MD, JSON, code),
audio/voice messages, video files, and images into clean LLM-ready Markdown +
image frames for ChatGPT-style universal chat attachments.
"""

from __future__ import annotations

import base64
import io
import re
import uuid
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

from elara_omni.config import DATA_DIR

UPLOADS_DIR = DATA_DIR / "chat_uploads"
MAX_UPLOAD_BYTES = 32 * 1024 * 1024
MAX_EXTRACT_CHARS = 16_000

TEXT_EXTS = {
    ".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".jsonl", ".yaml", ".yml",
    ".xml", ".html", ".htm", ".css", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx",
    ".py", ".java", ".kt", ".go", ".rs", ".c", ".cpp", ".h", ".hpp", ".cs", ".sql",
    ".sh", ".bash", ".ps1", ".bat", ".ini", ".toml", ".cfg", ".log", ".env",
}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
AUDIO_EXTS = {".wav", ".mp3", ".m4a", ".ogg", ".oga", ".opus", ".flac", ".aac", ".webm"}
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".m4v", ".wmv"}
OFFICE_EXTS = {".docx", ".xlsx", ".pptx", ".pdf"}


def _safe_name(raw: str) -> str:
    base = Path(str(raw or "file.bin").replace("\\", "/")).name
    clean = re.sub(r"[^A-Za-z0-9\u4e00-\u9fff._\-() ]+", "_", base).strip(" .")
    return (clean or "attachment.bin")[:120]


def _tag_is(tag: str, local: str) -> bool:
    return tag == local or tag.endswith(f"}}{local}")


def _parse_docx(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        xml_bytes = zf.read("word/document.xml")
    root = ET.fromstring(xml_bytes)  # noqa: S314
    paras: list[str] = []
    for p in root.iter():
        if _tag_is(p.tag, "p"):
            chunks = [el.text for el in p.iter() if _tag_is(el.tag, "t") and el.text]
            line = "".join(chunks).strip()
            if line:
                paras.append(line)
    return "\n\n".join(paras)


def _parse_pptx(data: bytes) -> str:
    slides: list[str] = []
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        names = sorted(
            n for n in zf.namelist() if n.startswith("ppt/slides/slide") and n.endswith(".xml")
        )
        for idx, name in enumerate(names, 1):
            root = ET.fromstring(zf.read(name))  # noqa: S314
            texts = [el.text.strip() for el in root.iter() if _tag_is(el.tag, "t") and el.text]
            if texts:
                slides.append(f"### Slide {idx}\n" + "\n".join(texts))
    return "\n\n".join(slides)


def _parse_xlsx(data: bytes) -> str:
    sheets_out: list[str] = []
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            sroot = ET.fromstring(zf.read("xl/sharedStrings.xml"))  # noqa: S314
            for si in sroot.iter():
                if _tag_is(si.tag, "si"):
                    shared.append(
                        "".join(t.text for t in si.iter() if _tag_is(t.tag, "t") and t.text)
                    )
        sheet_names = sorted(
            n for n in zf.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")
        )
        for idx, sname in enumerate(sheet_names[:6], 1):
            root = ET.fromstring(zf.read(sname))  # noqa: S314
            rows_txt: list[str] = []
            for row in root.iter():
                if not _tag_is(row.tag, "row"):
                    continue
                vals: list[str] = []
                for c in row:
                    if not _tag_is(c.tag, "c"):
                        continue
                    ctype = c.attrib.get("t", "")
                    v_el = next((ch for ch in c if _tag_is(ch.tag, "v")), None)
                    val = (v_el.text or "") if v_el is not None else ""
                    if ctype == "s" and val.isdigit() and int(val) < len(shared):
                        val = shared[int(val)]
                    elif ctype == "inlineStr":
                        val = "".join(
                            t.text for t in c.iter() if _tag_is(t.tag, "t") and t.text
                        )
                    vals.append(val.replace("|", "/").strip())
                if any(vals):
                    rows_txt.append("| " + " | ".join(vals[:14]) + " |")
                if len(rows_txt) >= 80:
                    break
            if rows_txt:
                sheets_out.append(f"### Sheet {idx}\n" + "\n".join(rows_txt))
    return "\n\n".join(sheets_out)


def _parse_pdf(data: bytes) -> str:
    # Tier 1: PyMuPDF (fitz) or pypdf if installed in runtime
    try:
        import fitz  # type: ignore[import-not-found]

        doc = fitz.open(stream=data, filetype="pdf")
        pages = [f"--- 第 {i + 1} 页 ---\n{p.get_text('text').strip()}" for i, p in enumerate(doc)]
        return "\n\n".join(p for p in pages if p.strip())
    except Exception:  # noqa: BLE001
        pass
    try:
        from pypdf import PdfReader  # type: ignore[import-not-found]

        reader = PdfReader(io.BytesIO(data))
        pages = [
            f"--- 第 {i + 1} 页 ---\n{(p.extract_text() or '').strip()}"
            for i, p in enumerate(reader.pages[:40])
        ]
        return "\n\n".join(p for p in pages if p.strip())
    except Exception:  # noqa: BLE001
        pass
    # Tier 2: Pure-Python readable text stream fallback
    decoded = data.decode("latin-1", errors="ignore")
    chunks = re.findall(r"\(([^()]{3,200})\)\s*Tj", decoded)
    cleaned = " ".join(c.replace("\\n", " ").replace("\\r", " ") for c in chunks).strip()
    if cleaned:
        return cleaned
    return "（PDF 文件已保存；当前离线环境缺少 pypdf/PyMuPDF，若为扫描件可截图发图识图）"


def extract_document_text(filename: str, data: bytes) -> tuple[str, str]:
    """Return `(kind, extracted_markdown_text)` for any uploaded file."""
    ext = Path(filename).suffix.lower()
    if ext in IMAGE_EXTS:
        return "image", ""
    if ext in VIDEO_EXTS:
        return "video", ""
    if ext in AUDIO_EXTS:
        return "audio", ""
    try:
        if ext == ".docx":
            return "document", _parse_docx(data)[:MAX_EXTRACT_CHARS]
        if ext == ".xlsx":
            return "document", _parse_xlsx(data)[:MAX_EXTRACT_CHARS]
        if ext == ".pptx":
            return "document", _parse_pptx(data)[:MAX_EXTRACT_CHARS]
        if ext == ".pdf":
            return "document", _parse_pdf(data)[:MAX_EXTRACT_CHARS]
        if ext in TEXT_EXTS or len(data) <= 512_000:
            try:
                txt = data.decode("utf-8")
            except UnicodeDecodeError:
                txt = data.decode("gb18030", errors="replace")
            if "\x00" not in txt[:1024]:
                return "document", txt[:MAX_EXTRACT_CHARS]
    except Exception as exc:  # noqa: BLE001
        return "document", f"（文件解析提示：{exc}）"
    return "file", f"二进制文件：{filename}（{len(data)} 字节）"


def ingest_chat_attachment(
    *,
    filename: str,
    content_b64: str,
    mime: str = "",
    transcribe_audio_fn: Any = None,
) -> dict[str, Any]:
    """Decode, persist, and extract LLM-ready content for an uploaded chat file."""
    clean_name = _safe_name(filename)
    raw_b64 = str(content_b64 or "").strip()
    if raw_b64.startswith("data:") and "," in raw_b64:
        raw_b64 = raw_b64.split(",", 1)[1].strip()
    try:
        data = base64.b64decode(raw_b64, validate=False)
    except Exception as exc:  # noqa: BLE001
        raise ValueError("附件 Base64 数据无效。") from exc
    if not data:
        raise ValueError("上传的附件内容为空。")
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError("单个附件不能超过 32 MB。")

    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    att_id = f"att_{uuid.uuid4().hex[:10]}"
    ext = Path(clean_name).suffix.lower()
    saved_path = UPLOADS_DIR / f"{att_id}_{clean_name}"
    saved_path.write_bytes(data)

    kind, extracted = extract_document_text(clean_name, data)
    if mime.startswith("image/"):
        kind = "image"
    elif mime.startswith("video/"):
        kind = "video"
    elif mime.startswith("audio/"):
        kind = "audio"

    if kind == "audio" and transcribe_audio_fn is not None:
        ok_stt, txt_stt = transcribe_audio_fn(raw_b64, ext.lstrip(".") or "wav")
        extracted = (
            txt_stt
            if ok_stt and txt_stt
            else f"（语音文件已上传：{clean_name}；离线转写提示：{txt_stt or '暂不可用'}）"
        )

    preview = extracted[:240].replace("\n", " ").strip()
    return {
        "ok": True,
        "id": att_id,
        "filename": clean_name,
        "kind": kind,
        "size_bytes": len(data),
        "saved_path": str(saved_path),
        "text": extracted,
        "preview": preview or f"{clean_name}（{round(len(data) / 1024, 1)} KB）",
        "chars": len(extracted),
    }

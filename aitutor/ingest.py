"""PDF validation, text extraction (with page numbers and code blocks), figure extraction, OCR,
and indexing. PDFs are untrusted input: we only read text and images from them, never run
anything they contain, and sanitize the extracted text before storing it."""
from __future__ import annotations

import logging
import re
import shutil
import unicodedata
import uuid
from dataclasses import dataclass
from pathlib import Path

import pymupdf

from . import db
from .chunking import chunk_pages
from .config import Settings

log = logging.getLogger(__name__)

PDF_MAGIC = b"%PDF-"
ALLOWED_MIME = {"application/pdf", "application/x-pdf", "application/octet-stream", ""}
MIN_FIGURE_PX = 120
MAX_FIGURES_PER_DOC = 60
SCANNED_TEXT_THRESHOLD = 25

_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f​-‏‪-‮⁦-⁩]")


class UploadError(ValueError):
    pass


def sanitize_text(text: str) -> str:
    """Normalize and strip control / bidi-override characters from extracted text."""
    text = unicodedata.normalize("NFC", text)
    text = _CONTROL_RE.sub("", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def validate_pdf_bytes(data: bytes, filename: str, content_type: str | None, settings: Settings) -> None:
    if not filename.lower().endswith(".pdf"):
        raise UploadError(f"{filename}: only .pdf files are accepted")
    if (content_type or "").split(";")[0].strip().lower() not in ALLOWED_MIME:
        raise UploadError(f"{filename}: unexpected content type {content_type!r}")
    if len(data) == 0:
        raise UploadError(f"{filename}: file is empty")
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise UploadError(f"{filename}: larger than the {settings.max_upload_mb} MB limit")
    if not data[:1024].lstrip().startswith(PDF_MAGIC):
        raise UploadError(f"{filename}: not a PDF (missing %PDF header)")
    if settings.pdf_engine == "pdfium":
        from . import pdf_pdfium
        pdf_pdfium.check_document(data, filename, settings)
        return
    try:
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            if doc.needs_pass:
                raise UploadError(f"{filename}: password-protected PDFs are not supported")
            if doc.page_count == 0:
                raise UploadError(f"{filename}: PDF has no pages")
            if doc.page_count > settings.max_pages:
                raise UploadError(f"{filename}: {doc.page_count} pages exceeds the {settings.max_pages}-page limit")
    except UploadError:
        raise
    except Exception as exc:  # corrupt / unparseable
        raise UploadError(f"{filename}: could not be read as a PDF ({exc.__class__.__name__})") from exc


def store_upload(data: bytes, settings: Settings) -> str:
    """Write the upload under a random name (never the user's filename) and return that name."""
    name = f"{uuid.uuid4().hex}.pdf"
    (settings.files_dir / name).write_bytes(data)
    return name


# ---------------------------------------------------------------- extraction

def _is_mono(span: dict) -> bool:
    font = span.get("font", "").lower()
    return bool(span.get("flags", 0) & 8) or any(
        k in font for k in ("mono", "courier", "consol", "menlo", "inconsolata", "source code", "firacode", "dejavusansm")
    )


def _guess_lang(code: str) -> str:
    c = code
    if re.search(r"^\s*(def |import |from \w+ import|class \w+.*:\s*$)", c, re.M):
        return "python"
    if re.search(r"#include\s*<", c):
        return "cpp" if "std::" in c or "cout" in c else "c"
    if re.search(r"\b(public|private|protected)\s+(static\s+)?(class|void|int|String)\b", c):
        return "java"
    if re.search(r"\b(function|const|let|=>)\b", c):
        return "javascript"
    if re.search(r"^\s*(SELECT|INSERT|UPDATE|CREATE TABLE|DELETE)\b", c, re.M | re.I):
        return "sql"
    if re.search(r"\bfunc\s+\w+\(|package main", c):
        return "go"
    return ""


def extract_page_text(page) -> tuple[str, bool]:
    """Return (text, has_code). Monospace lines are grouped into fenced code blocks with their
    indentation reconstructed from x positions."""
    data = page.get_text("dict", sort=True)
    out: list[str] = []
    code_buf: list[tuple[float, float, str]] = []  # (x0, char_w, text)
    has_code = False

    def flush_code():
        nonlocal has_code
        if not code_buf:
            return
        min_x = min(x for x, _, _ in code_buf)
        lines = []
        for x, cw, t in code_buf:
            indent = int(round((x - min_x) / cw)) if cw > 0 else 0
            lines.append(" " * min(indent, 40) + t)
        code = "\n".join(lines)
        if len(code_buf) == 1 and len(code.strip()) < 25:
            out.append(f"`{code.strip()}`")  # short monospace fragment: inline code
        else:
            out.append(f"```{_guess_lang(code)}\n{code}\n```")
            has_code = True
        code_buf.clear()

    for block in data.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            spans = [s for s in line.get("spans", []) if s.get("text", "").strip() or s.get("text")]
            text = "".join(s.get("text", "") for s in spans).rstrip()
            if not text.strip():
                continue
            mono_chars = sum(len(s["text"]) for s in spans if _is_mono(s))
            if mono_chars >= 0.6 * max(1, len(text)):
                size = max((s.get("size", 10) for s in spans), default=10)
                code_buf.append((line["bbox"][0], size * 0.6, text.strip("\n")))
            else:
                flush_code()
                out.append(text)
        if not code_buf:  # paragraph break between text blocks; code may continue across blocks
            out.append("")
    flush_code()
    return sanitize_text("\n".join(out)), has_code


def ocr_available(settings: Settings | None = None) -> bool:
    if settings is not None and settings.pdf_engine == "pdfium":
        from . import pdf_pdfium
        return pdf_pdfium.ocr_available(settings)
    try:
        return bool(pymupdf.get_tessdata())
    except Exception:
        return False


def _ocr_page(page) -> str | None:
    try:
        tp = page.get_textpage_ocr(full=True, dpi=200, language="eng")
        return sanitize_text(page.get_text("text", textpage=tp))
    except Exception as exc:
        log.info("OCR unavailable or failed: %s", exc)
        return None


def _extract_figures(doc, page, page_number: int, out_dir: Path, budget: int) -> list[dict]:
    figures = []
    for img in page.get_images(full=True):
        if len(figures) >= budget:
            break
        xref = img[0]
        try:
            pix = pymupdf.Pixmap(doc, xref)
            if pix.width < MIN_FIGURE_PX or pix.height < MIN_FIGURE_PX:
                continue
            if pix.n - pix.alpha >= 4:  # CMYK etc. -> RGB
                pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
            name = f"{uuid.uuid4().hex}.png"
            pix.save(out_dir / name)  # re-encoded as PNG; original bytes are never served
            figures.append({"page_number": page_number, "filename": name, "width": pix.width, "height": pix.height})
        except Exception as exc:
            log.debug("skip image xref %s: %s", xref, exc)
    return figures


@dataclass
class ExtractResult:
    pages: list[dict]
    figures: list[dict]
    page_count: int
    scanned_pages: int
    ocr_used: bool
    needs_ocr: bool


def extract_document(path: Path, figures_dir: Path, try_ocr: bool = True,
                     settings: Settings | None = None) -> ExtractResult:
    if settings is not None and settings.pdf_engine == "pdfium":
        from . import pdf_pdfium
        return pdf_pdfium.extract_document(path, figures_dir, settings, try_ocr=try_ocr)
    figures_dir.mkdir(parents=True, exist_ok=True)
    pages, figures = [], []
    scanned = 0
    ocr_used = False
    needs_ocr = False
    can_ocr = try_ocr and ocr_available()
    with pymupdf.open(path) as doc:
        for i, page in enumerate(doc, start=1):
            text, has_code = extract_page_text(page)
            is_scanned = len(text) < SCANNED_TEXT_THRESHOLD and bool(page.get_images())
            if is_scanned:
                scanned += 1
                ocr_text = _ocr_page(page) if can_ocr else None
                if ocr_text:
                    text, ocr_used = ocr_text, True
                else:
                    needs_ocr = True
            else:
                figures.extend(_extract_figures(doc, page, i, figures_dir, MAX_FIGURES_PER_DOC - len(figures)))
            pages.append({"page_number": i, "text": text, "has_code": has_code, "is_scanned": is_scanned})
        page_count = doc.page_count
    return ExtractResult(pages, figures, page_count, scanned, ocr_used, needs_ocr)


# ---------------------------------------------------------------- pipeline

def clear_derived(conn, settings: Settings, document_id: int) -> None:
    for f in db.rows(conn.execute("SELECT filename FROM figures WHERE document_id=?", (document_id,))):
        (settings.figures_dir / f["filename"]).unlink(missing_ok=True)
    preview_dir = settings.figures_dir / f"preview_{document_id}"
    shutil.rmtree(preview_dir, ignore_errors=True)
    conn.execute("DELETE FROM figures WHERE document_id=?", (document_id,))
    conn.execute("DELETE FROM chunks WHERE document_id=?", (document_id,))
    conn.execute("DELETE FROM pages WHERE document_id=?", (document_id,))


def process_document(settings: Settings, document_id: int) -> None:
    """Extract, chunk and index one document. Errors are recorded on the document, never lost."""
    conn = db.connect(settings.db_path)
    try:
        doc = db.row(conn.execute("SELECT * FROM documents WHERE id=?", (document_id,)))
        if not doc:
            return
        conn.execute("UPDATE documents SET status='processing', error=NULL WHERE id=?", (document_id,))
        conn.commit()
        try:
            result = extract_document(settings.files_dir / doc["stored_name"], settings.figures_dir, settings=settings)
        except Exception as exc:
            log.exception("extraction failed for document %s", document_id)
            conn.execute("UPDATE documents SET status='failed', error=? WHERE id=?",
                         (f"Extraction failed: {exc.__class__.__name__}: {exc}"[:500], document_id))
            conn.commit()
            return

        clear_derived(conn, settings, document_id)
        conn.executemany(
            "INSERT INTO pages(document_id, page_number, text, has_code, is_scanned) VALUES (?,?,?,?,?)",
            [(document_id, p["page_number"], p["text"], int(p["has_code"]), int(p["is_scanned"])) for p in result.pages],
        )
        chunks = chunk_pages([(p["page_number"], p["text"]) for p in result.pages if p["text"]])
        conn.executemany(
            "INSERT INTO chunks(document_id, lecture_id, page_number, seq, text) VALUES (?,?,?,?,?)",
            [(document_id, doc["lecture_id"], c.page_number, c.seq, c.text) for c in chunks],
        )
        conn.executemany(
            "INSERT INTO figures(document_id, page_number, filename, width, height) VALUES (?,?,?,?,?)",
            [(document_id, f["page_number"], f["filename"], f["width"], f["height"]) for f in result.figures],
        )
        status = "needs_ocr" if result.needs_ocr else "ready"
        error = None
        if result.needs_ocr:
            error = (f"{result.scanned_pages} page(s) look scanned and have no text layer. Install Tesseract OCR "
                     "(and set TESSDATA_PREFIX), then click Re-process to read them.")
        conn.execute(
            "UPDATE documents SET status=?, error=?, page_count=?, scanned_pages=?, ocr_used=?, processed_at=? WHERE id=?",
            (status, error, result.page_count, result.scanned_pages, int(result.ocr_used), db.now_iso(), document_id),
        )
        conn.commit()
    finally:
        conn.close()


def render_page_png(settings: Settings, document: dict, page_number: int) -> Path:
    """Render a page preview (cached on disk) so citations can show the original slide."""
    out_dir = settings.figures_dir / f"preview_{document['id']}"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"p{int(page_number)}.png"
    if not out.exists() and settings.pdf_engine == "pdfium":
        from . import pdf_pdfium
        return pdf_pdfium.render_preview(settings.files_dir / document["stored_name"], int(page_number), out, settings)
    if not out.exists():
        with pymupdf.open(settings.files_dir / document["stored_name"]) as doc:
            if not 1 <= page_number <= doc.page_count:
                raise IndexError("page out of range")
            doc[page_number - 1].get_pixmap(dpi=110).save(out)
    return out

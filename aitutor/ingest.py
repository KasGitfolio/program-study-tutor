"""PDF upload validation and the ingestion pipeline: extract (text with page numbers and code blocks, figures,
optional OCR), chunk and index. The PDF work itself is done by the PDFium engine in `pdf_pdfium.py`.

PDFs are untrusted input: we only read text and images from them, never run anything they contain, and sanitize
the extracted text before storing it."""
from __future__ import annotations

import logging
import shutil
import uuid
from pathlib import Path

from . import db, pdf_pdfium
from .chunking import chunk_pages
from .config import Settings
from .pdf_common import (MAX_FIGURES_PER_DOC, MIN_FIGURE_PX, SCANNED_TEXT_THRESHOLD, ExtractResult,  # noqa: F401
                         UploadError, guess_lang, sanitize_text)

log = logging.getLogger(__name__)

PDF_MAGIC = b"%PDF-"
ALLOWED_MIME = {"application/pdf", "application/x-pdf", "application/octet-stream", ""}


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
    pdf_pdfium.check_document(data, filename, settings)  # encryption, damage, page count


def store_upload(data: bytes, settings: Settings) -> str:
    """Write the upload under a random name (never the user's filename) and return that name."""
    name = f"{uuid.uuid4().hex}.pdf"
    (settings.files_dir / name).write_bytes(data)
    return name


def ocr_available(settings: Settings) -> bool:
    """True when optional OCR (Tesseract via pytesseract) is usable."""
    return pdf_pdfium.ocr_available(settings)


def extract_document(path: Path, figures_dir: Path, try_ocr: bool = True, *, settings: Settings) -> ExtractResult:
    return pdf_pdfium.extract_document(path, figures_dir, settings, try_ocr=try_ocr)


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
                     "(see the README; set AITUTOR_TESSERACT_CMD if it is not found), then click Re-process.")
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
    if not out.exists():
        pdf_pdfium.render_preview(settings.files_dir / document["stored_name"], int(page_number), out, settings)
    return out

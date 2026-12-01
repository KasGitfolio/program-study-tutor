"""PDFium engine (AITUTOR_PDF_ENGINE=pdfium): validation, text layout, code blocks, figures, previews, encryption,
damaged files, scanned pages, optional OCR, thread safety, API wiring and parity with PyMuPDF.
All PDFs are synthetic and generated in the test."""
from __future__ import annotations

import importlib.util
import io
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import pypdfium2 as pdfium
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont
from reportlab.pdfbase.pdfmetrics import stringWidth

from aitutor import ingest, pdf_pdfium
from aitutor.app import create_app
from aitutor.config import Settings

from .fakes import BASE_URL, FakeLLM, make_pdf
from .pdf_fixtures import (cmyk_jpeg, damaged_variants, empty_page_tree_pdf, encrypted, half_transparent, image,
                           nested_forms_pdf, neutral_font_pdf, pdf, top, tounicode_pdf)

PROSE = "This page explains the architecture of the system."  # long enough that the page is not "scanned"


@pytest.fixture
def settings(tmp_path, monkeypatch):
    monkeypatch.setenv("TESSDATA_PREFIX", str(tmp_path / "no-tessdata"))
    pdf_pdfium._ocr_cache.clear()
    s = Settings(data_dir=tmp_path / "data", pdf_engine="pdfium", tesseract_cmd=str(tmp_path / "no-tesseract.exe"))
    s.ensure_dirs()
    return s


def extract(settings: Settings, data: bytes, name: str = "t.pdf"):
    path = settings.files_dir / name
    path.write_bytes(data)
    return ingest.extract_document(path, settings.figures_dir, settings=settings)


def text_of(settings, *pages) -> str:
    return extract(settings, pdf(*pages)).pages[0]["text"]


# ------------------------------------------------------------------ settings

def test_engine_setting_defaults_to_pymupdf_and_validates(monkeypatch):
    monkeypatch.delenv("AITUTOR_PDF_ENGINE", raising=False)
    assert Settings().pdf_engine == "pymupdf"
    assert Settings(pdf_engine=" PDFium ").pdf_engine == "pdfium"
    monkeypatch.setenv("AITUTOR_PDF_ENGINE", "pdfium")
    assert Settings().pdf_engine == "pdfium"
    with pytest.raises(ValueError, match="AITUTOR_PDF_ENGINE"):
        Settings(pdf_engine="ghostscript")


@pytest.mark.parametrize("raw", ["0", "-1", "abc", "2.5e7", "", "9999", "500000001", 0, -5, True])
def test_invalid_preview_pixel_limit_is_rejected(raw):
    with pytest.raises(ValueError, match="AITUTOR_MAX_PREVIEW_PIXELS must be a whole number"):
        Settings(max_preview_pixels=raw)


def test_preview_pixel_limit_from_the_environment(monkeypatch):
    monkeypatch.delenv("AITUTOR_MAX_PREVIEW_PIXELS", raising=False)
    assert Settings().max_preview_pixels == 25_000_000
    monkeypatch.setenv("AITUTOR_MAX_PREVIEW_PIXELS", " 1000000 ")
    assert Settings().max_preview_pixels == 1_000_000
    monkeypatch.setenv("AITUTOR_MAX_PREVIEW_PIXELS", "lots")
    with pytest.raises(ValueError, match="got 'lots'"):
        Settings()


# ------------------------------------------------------------------ text layout

def test_reading_order_and_paragraph_spacing(settings):
    def page(c):  # drawn bottom-up, so the file order is the reverse of the reading order
        c.setFont("Helvetica", 11)
        c.drawString(72, top(300), "Second paragraph, line two.")
        c.drawString(72, top(284), "Second paragraph, line one.")
        c.drawString(72, top(120), "First paragraph, line two.")
        c.drawString(72, top(104), "First paragraph, line one.")
        c.setFont("Helvetica-Bold", 16)
        c.drawString(72, top(72), "Software Testing")
    assert text_of(settings, page) == (
        "Software Testing\n\n"
        "First paragraph, line one.\nFirst paragraph, line two.\n\n"
        "Second paragraph, line one.\nSecond paragraph, line two.")


def test_two_columns_are_read_one_after_the_other(settings):
    def page(c):
        c.setFont("Helvetica", 11)
        for i, word in enumerate(("one", "two", "three")):  # right column drawn first, interleaved
            c.drawString(320, top(100 + 16 * i), f"Right {word}")
            c.drawString(72, top(100 + 16 * i), f"Left {word}")
    assert text_of(settings, page) == "Left one\nLeft two\nLeft three\n\nRight one\nRight two\nRight three"


def test_columns_with_several_paragraphs_are_read_column_by_column(settings):  # B2
    def page(c):
        c.setFont("Helvetica", 11)
        for i in range(8):
            c.drawString(330, top(100 + 16 * i), f"Right paragraph {i}")
        for i in range(3):
            c.drawString(72, top(100 + 16 * i), f"Left first paragraph {i}")
            c.drawString(72, top(180 + 16 * i), f"Left second paragraph {i}")
    left1 = "\n".join(f"Left first paragraph {i}" for i in range(3))
    left2 = "\n".join(f"Left second paragraph {i}" for i in range(3))
    right = "\n".join(f"Right paragraph {i}" for i in range(8))
    assert text_of(settings, page) == f"{left1}\n\n{left2}\n\n{right}"


def test_columns_with_aligned_paragraphs_are_read_column_by_column(settings):  # B2
    def page(c):
        c.setFont("Helvetica", 11)
        for side, x in (("Left", 72), ("Right", 330)):
            for p, y in ((1, 100), (2, 180)):
                for i in range(3):
                    c.drawString(x, top(y + 16 * i), f"{side} P{p} line {i}")
    expected = "\n\n".join("\n".join(f"{side} P{p} line {i}" for i in range(3))
                           for side in ("Left", "Right") for p in (1, 2))
    assert text_of(settings, page) == expected


def test_full_width_title_and_footer_around_two_columns(settings):  # B2
    def page(c):
        c.setFont("Helvetica", 11)
        for i in range(3):
            c.drawString(330, top(140 + 16 * i), f"Waterfall point {i}")
            c.drawString(72, top(140 + 16 * i), f"Agile point {i}")
        c.drawString(72, top(260), "Summary: both processes deliver software, but they plan and adapt very differently.")
        c.setFont("Helvetica-Bold", 16)
        c.drawString(72, top(90), "Comparing two software development processes side by side")
    agile = "\n".join(f"Agile point {i}" for i in range(3))
    waterfall = "\n".join(f"Waterfall point {i}" for i in range(3))
    assert text_of(settings, page) == (
        "Comparing two software development processes side by side\n\n"
        f"{agile}\n\n{waterfall}\n\n"
        "Summary: both processes deliver software, but they plan and adapt very differently.")


def test_spaced_out_table_is_read_row_by_row(settings):  # B2: single-line cells aligned in rows
    rows = [("Pattern", "Category", "Purpose"), ("Observer", "Behavioural", "Notify"),
            ("Factory", "Creational", "Create"), ("Adapter", "Structural", "Convert")]

    def page(c):
        c.setFont("Helvetica", 11)
        for r, cells in enumerate(rows):
            for x, cell in zip((72, 230, 390), cells):
                c.drawString(x, top(100 + 34 * r), cell)
    assert text_of(settings, page) == "\n\n".join("\n\n".join(cells) for cells in rows)


def test_narrow_gutter_separates_columns(settings):  # B3: 18 pt gutter at 10 pt (1.8 em)
    def page(c):
        c.setFont("Helvetica", 10)
        for i in range(4):
            left = f"Left column sentence number {i} continues here."
            c.drawString(72, top(100 + 14 * i), left)
            c.drawString(72 + stringWidth("Left column sentence number 0 continues here.", "Helvetica", 10) + 18,
                         top(100 + 14 * i), f"Right column sentence number {i} goes on.")
    left = "\n".join(f"Left column sentence number {i} continues here." for i in range(4))
    right = "\n".join(f"Right column sentence number {i} goes on." for i in range(4))
    assert text_of(settings, page) == f"{left}\n\n{right}"


def test_wide_word_gap_in_a_paragraph_is_not_a_column(settings):  # B3: a 2 em space that doesn't line up
    def page(c):
        c.setFont("Helvetica", 10)
        c.drawString(72, top(100), "The first line of an ordinary paragraph runs across the page.")
        c.drawString(72, top(114), "Justified")
        c.drawString(72 + stringWidth("Justified", "Helvetica", 10) + 20, top(114), "text can leave a wide space.")
        c.drawString(72, top(128), "The last line of the same paragraph also runs across the page.")
    assert text_of(settings, page) == (
        "The first line of an ordinary paragraph runs across the page.\n"
        "Justified text can leave a wide space.\n"
        "The last line of the same paragraph also runs across the page.")


def test_words_drawn_separately_get_spaces_but_split_words_do_not(settings):
    def page(c):
        c.setFont("Helvetica", 11)
        x = 72
        for word in ("Unit", "tests", "run", "fast."):
            c.drawString(x, top(100), word)
            x += stringWidth(word + " ", "Helvetica", 11)
        c.drawString(72, top(116), "Encap")  # one word drawn in two pieces, no gap (next line, same paragraph)
        c.drawString(72 + stringWidth("Encap", "Helvetica", 11), top(116), "sulation")
    assert text_of(settings, page) == "Unit tests run fast.\nEncapsulation"


# ------------------------------------------------------------------ characters outside the BMP (B1)

def test_emoji_and_math_symbols_outside_the_bmp_are_kept(settings):
    text = extract(settings, tounicode_pdf(b"Smile A and math B here",
                                           {b"41": b"D83DDE00", b"42": b"D835DC65"})).pages[0]["text"]
    assert text == "Smile \U0001F600 and math \U0001D465 here"
    text.encode("utf-8")  # storable in SQLite and sendable as JSON


def test_lone_surrogate_is_dropped_instead_of_breaking_the_document(settings):
    text = extract(settings, tounicode_pdf(b"Broken C glyph", {b"43": b"D83D"})).pages[0]["text"]
    text.encode("utf-8")
    assert text == "Broken glyph"


def test_document_with_emoji_is_processed_and_stored(tmp_path, monkeypatch):
    monkeypatch.setenv("TESSDATA_PREFIX", str(tmp_path / "none"))
    s = Settings(data_dir=tmp_path / "data", pdf_engine="pdfium", tesseract_cmd=str(tmp_path / "missing.exe"))
    data = tounicode_pdf(b"Smile A and math B here", {b"41": b"D83DDE00", b"42": b"D835DC65"})
    with TestClient(create_app(s, FakeLLM()), base_url=BASE_URL) as client:
        course = client.post("/api/courses", json={"name": "SE"}).json()
        lec = client.post("/api/lectures", json={"course_id": course["id"], "title": "Emoji", "number": 1}).json()
        doc_id = client.post(f"/api/lectures/{lec['id']}/documents",
                             files=[("files", ("emoji.pdf", data, "application/pdf"))]).json()["accepted"][0]["id"]
        end = time.time() + 20
        while (doc := client.get(f"/api/documents/{doc_id}").json())["status"] in ("queued", "processing"):
            assert time.time() < end
            time.sleep(0.05)
        assert doc["status"] == "ready", doc.get("error")
        pages = client.get(f"/api/documents/{doc_id}/pages").json()["pages"]
        assert pages[0]["text"] == "Smile \U0001F600 and math \U0001D465 here"


# ------------------------------------------------------------------ code blocks

CODE = [
    "def fib(n):",
    "    if n < 2:",
    "        return n      # base case",
    "    return fib(n - 1) + fib(n - 2)",
    "x      = 1      # aligned",
    "count  = 10     # columns",
]


def test_nested_code_indentation_and_aligned_spaces_are_preserved(settings):
    def page(c):
        c.setFont("Helvetica", 11)
        c.drawString(72, top(100), "Example in Python:")
        c.setFont("Courier", 10)  # standard Courier: detected by its name (PDFium reports no fixed-pitch flag for it)
        for i, line in enumerate(CODE):
            c.drawString(72, top(130 + 12 * i), line)  # leading and inner spaces are real space characters
    res = extract(settings, pdf(page))
    assert res.pages[0]["has_code"] is True
    assert res.pages[0]["text"] == "Example in Python:\n\n```python\n" + "\n".join(CODE) + "\n```"


def test_indentation_from_positions_without_space_characters(settings):
    def page(c):
        c.setFont("Helvetica", 11)
        c.drawString(72, top(100), PROSE)
        c.setFont("Courier", 11)
        for i, line in enumerate(["public class Demo {", "    void run() {", "        go();", "    }", "}"]):
            indent = (len(line) - len(line.lstrip(" "))) * 6.6  # indentation by position only (like tests/fakes.py)
            c.drawString(72 + indent, top(130 + 14 * i), line.lstrip(" "))
    text = text_of(settings, page)
    assert "```java\npublic class Demo {\n    void run() {\n        go();\n    }\n}\n```" in text


def test_short_monospace_fragment_becomes_inline_code(settings):
    def page(c):
        c.setFont("Helvetica", 11)
        c.drawString(72, top(100), "Call this function:")
        c.setFont("Courier", 11)
        c.drawString(72, top(140), "fib(10)")
    assert text_of(settings, page) == "Call this function:\n\n`fib(10)`"


DEF_SHOW = b"BT /F1 10 Tf 72 700 Td (def show\\(n\\):) Tj 24 -12 Td (return n) Tj ET"


def test_monospaced_font_with_a_neutral_name_is_code(settings):
    res = extract(settings, neutral_font_pdf(DEF_SHOW, flags=33))  # FixedPitch flag, equal widths, name "CodeFace"
    assert res.pages[0]["text"] == "```python\ndef show(n):\n    return n\n```"
    assert res.pages[0]["has_code"] is True


def test_fixed_pitch_flag_alone_marks_code(settings):
    res = extract(settings, neutral_font_pdf(DEF_SHOW, flags=33, proportional=True))  # flag only, varying widths
    assert res.pages[0]["has_code"] is True and res.pages[0]["text"].startswith("```python\ndef show(n):")


def test_proportional_font_with_neutral_name_is_not_code(settings):
    res = extract(settings, neutral_font_pdf(DEF_SHOW, flags=32, proportional=True))  # Nonsymbolic only
    assert res.pages[0]["has_code"] is False and "```" not in res.pages[0]["text"]
    assert "def show(n):" in res.pages[0]["text"]


# ------------------------------------------------------------------ figures

def _png(settings, fig) -> Image.Image:
    img = Image.open(settings.figures_dir / fig["filename"])
    assert img.format == "PNG"
    return img


def test_figures_size_threshold_and_duplicate_placements(settings):
    diagram, icon = image(400, 300), image(60, 60, (200, 50, 50))

    def page1(c):
        c.drawString(72, top(72), PROSE)
        c.drawImage(diagram, 72, top(400), 200, 150)
        c.drawImage(diagram, 300, top(400), 200, 150)   # the same image placed twice on one page
        c.drawImage(icon, 72, top(500), 40, 40)          # below the 120 px figure threshold

    def page2(c):
        c.drawString(72, top(72), PROSE)
        c.drawImage(diagram, 72, top(400), 200, 150)   # reused on another page: listed for that page too

    res = extract(settings, pdf(page1, page2))
    assert [(f["page_number"], f["width"], f["height"]) for f in res.figures] == [(1, 400, 300), (2, 400, 300)]
    assert _png(settings, res.figures[0]).getpixel((10, 10))[:3] == (70, 130, 180)


def test_cmyk_image_is_converted_to_rgb(settings):
    def page(c):
        c.drawString(72, top(72), PROSE)
        c.drawImage(cmyk_jpeg(200, 150), 72, top(400), 200, 150)
    (fig,) = extract(settings, pdf(page)).figures
    img = _png(settings, fig)
    assert img.mode == "RGB"
    r, g, b = img.getpixel((100, 75))
    assert r > g + 60 and b > g + 60  # magenta stays magenta (not inverted, not left as CMYK)


def test_transparency_is_kept(settings):
    def page(c):
        c.drawString(72, top(72), PROSE)
        c.drawImage(half_transparent(), 72, top(400), 100, 80, mask="auto")  # placed at half size
    (fig,) = extract(settings, pdf(page)).figures
    img = _png(settings, fig)
    assert img.mode == "RGBA" and img.size == (200, 160)  # native size, not the placement size
    assert img.getpixel((10, 10)) == (255, 0, 0, 255) and img.getpixel((190, 10))[3] == 0


def test_figure_count_limit(settings, monkeypatch):
    monkeypatch.setattr(pdf_pdfium, "MAX_FIGURES_PER_DOC", 2)

    def page(c):
        c.drawString(72, top(72), PROSE)
        for i, color in enumerate([(255, 0, 0), (0, 255, 0), (0, 0, 255)]):
            c.drawImage(image(150, 150, color), 72 + 160 * i, top(300), 150, 150)
    assert len(extract(settings, pdf(page)).figures) == 2


def test_image_reused_through_nested_forms_is_saved_once(settings):  # R1
    res = extract(settings, nested_forms_pdf(depth=4))  # 4**4 = 256 placements of one 150 x 150 image
    assert [(f["width"], f["height"]) for f in res.figures] == [(150, 150)]


def test_image_search_in_deeply_nested_forms_is_bounded(settings):  # R1
    # 4**9 = 262,144 placements if fully expanded. Our image search stops at MAX_FORM_DEPTH / MAX_OBJECT_VISITS.
    # (PDFium's own page loading still grows with nesting; that is outside these limits -- see TECHNICAL_DECISIONS.)
    data = nested_forms_pdf(depth=9)
    doc = pdfium.PdfDocument(data)
    page = doc[0]
    try:
        start = time.perf_counter()
        found = sum(1 for _ in pdf_pdfium._iter_images(page))
        assert time.perf_counter() - start < 2 and found == 0  # the image sits deeper than MAX_FORM_DEPTH
    finally:
        page.close()
        doc.close()
    res = extract(settings, data)
    assert res.pages[0]["text"] == "Nested forms reuse one image many times." and res.figures == []


def test_object_visit_limit_stops_the_search(settings, monkeypatch):  # R1
    monkeypatch.setattr(pdf_pdfium, "MAX_OBJECT_VISITS", 500)
    start = time.perf_counter()
    res = extract(settings, nested_forms_pdf(depth=7))  # 4**7 = 16,384 placements within MAX_FORM_DEPTH
    assert time.perf_counter() - start < 15
    assert len(res.figures) <= 1


def test_figure_candidate_and_data_budgets_per_page(settings, monkeypatch):  # R1
    def page(c):
        c.drawString(72, top(72), PROSE)
        for i, color in enumerate([(255, 0, 0), (0, 255, 0), (0, 0, 255)]):
            c.drawImage(image(150, 150, color), 72 + 160 * i, top(300), 150, 150)
    data = pdf(page)
    monkeypatch.setattr(pdf_pdfium, "MAX_IMAGE_CANDIDATES_PER_PAGE", 2)
    assert len(extract(settings, data, "a.pdf").figures) == 2
    monkeypatch.setattr(pdf_pdfium, "MAX_IMAGE_CANDIDATES_PER_PAGE", 100)
    monkeypatch.setattr(pdf_pdfium, "MAX_HASH_BYTES_PER_PAGE", 1)
    assert extract(settings, data, "b.pdf").figures == []


def test_images_over_the_pixel_limit_are_skipped(settings):
    settings.max_preview_pixels = 100_000

    def page(c):
        c.drawString(72, top(72), PROSE)
        c.drawImage(image(400, 300), 72, top(400), 200, 150)  # 120,000 px > limit
    assert extract(settings, pdf(page)).figures == []


# ------------------------------------------------------------------ previews

def _preview(settings, data: bytes, page: int = 1) -> Image.Image:
    (settings.files_dir / "p.pdf").write_bytes(data)
    path = ingest.render_page_png(settings, {"id": 1, "stored_name": "p.pdf"}, page)
    return Image.open(path)


def test_preview_is_rendered_at_110_dpi(settings):
    img = _preview(settings, pdf(lambda c: c.drawString(72, top(72), "Preview me")))
    assert abs(img.width - 595 * 110 / 72) <= 1 and abs(img.height - 842 * 110 / 72) <= 1


def test_oversized_page_preview_is_capped(settings):
    huge = pdf(lambda c: c.drawString(200, 14000, "Huge poster page"), pagesize=(14400, 14400))
    img = _preview(settings, huge)  # 22,000 x 22,000 px at 110 dpi would need about 1.4 GB
    assert img.width == img.height and img.width * img.height <= settings.max_preview_pixels


def test_preview_limit_is_configurable(settings):
    settings.max_preview_pixels = 200_000
    img = _preview(settings, pdf(lambda c: c.drawString(72, top(72), "Small limit")))
    assert img.width * img.height <= 200_000 and img.height > img.width  # portrait page stays portrait


def test_preview_kept_when_another_request_is_serving_it(settings, monkeypatch):  # B4
    (settings.files_dir / "p.pdf").write_bytes(pdf(lambda c: c.drawString(72, top(72), "Shared page")))
    out = settings.figures_dir / "preview_1" / "p1.png"
    real_render, handles = pdf_pdfium._render, []

    def render_while_another_request_finishes(page, dpi, max_pixels):
        img = real_render(page, dpi, max_pixels)
        out.write_bytes(b"preview written by the other request")
        handles.append(open(out, "rb"))  # that request is still streaming the file
        return img

    monkeypatch.setattr(pdf_pdfium, "_render", render_while_another_request_finishes)
    try:
        assert ingest.render_page_png(settings, {"id": 1, "stored_name": "p.pdf"}, 1) == out
    finally:
        for h in handles:
            h.close()
    assert out.exists() and list(out.parent.glob("*.tmp")) == []
    if os.name == "nt":  # Windows can't replace a file that is open: the other request's preview is kept
        assert out.read_bytes() == b"preview written by the other request"


def test_preview_temp_file_removed_when_saving_fails(settings, monkeypatch):  # B4
    (settings.files_dir / "p.pdf").write_bytes(pdf(lambda c: c.drawString(72, top(72), "Disk full")))

    class FailingImage:
        def save(self, path, format=None):
            with open(path, "wb") as f:
                f.write(b"half a PNG")
            raise OSError("disk full")

    monkeypatch.setattr(pdf_pdfium, "_render", lambda page, dpi, max_pixels: FailingImage())
    with pytest.raises(OSError, match="disk full"):
        ingest.render_page_png(settings, {"id": 2, "stored_name": "p.pdf"}, 1)
    folder = settings.figures_dir / "preview_2"
    assert list(folder.glob("*.tmp")) == [] and not (folder / "p1.png").exists()


def test_preview_page_out_of_range(settings):
    with pytest.raises(IndexError):
        _preview(settings, pdf(lambda c: c.drawString(72, top(72), "one page")), page=2)


# ------------------------------------------------------------------ validation: encryption and damaged files

def test_password_protected_pdf_is_rejected(settings):
    with pytest.raises(ingest.UploadError, match="password-protected"):
        ingest.validate_pdf_bytes(encrypted("user-pw"), "secret.pdf", "application/pdf", settings)


def test_owner_password_only_pdf_is_accepted_and_readable(settings):
    data = encrypted("")  # permissions password only: opens without a password
    ingest.validate_pdf_bytes(data, "open.pdf", "application/pdf", settings)
    assert extract(settings, data).pages[0]["text"] == "Encrypted lecture notes"


@pytest.mark.parametrize("variant", ["header_only", "truncated", "garbage", "no_xref"])
def test_damaged_pdfs_are_rejected_with_a_friendly_message(settings, variant):
    data = damaged_variants(make_pdf([{"text": "A page of notes."}]))[variant]
    with pytest.raises(ingest.UploadError, match="could not be read as a PDF; it may be damaged"):
        ingest.validate_pdf_bytes(data, "broken.pdf", "application/pdf", settings)


def test_pdf_without_pages_is_rejected(settings):
    # PDFium refuses to load an empty page tree, so this is reported as unreadable rather than "no pages".
    with pytest.raises(ingest.UploadError, match="no pages|could not be read as a PDF"):
        ingest.validate_pdf_bytes(empty_page_tree_pdf(), "empty.pdf", "application/pdf", settings)


def test_page_limit_is_enforced(settings):
    settings.max_pages = 1
    with pytest.raises(ingest.UploadError, match="page limit"):
        ingest.validate_pdf_bytes(make_pdf([{"text": "a"}, {"text": "b"}]), "long.pdf", "application/pdf", settings)


# ------------------------------------------------------------------ scanned pages and OCR

def test_scanned_page_is_flagged_when_ocr_is_unavailable(settings):
    res = extract(settings, make_pdf([{"text": PROSE}, {"image": True}]))
    assert [p["is_scanned"] for p in res.pages] == [False, True]
    assert res.scanned_pages == 1 and res.needs_ocr is True and res.ocr_used is False
    assert res.figures == []  # images on a scanned page are the page itself, not figures


def test_ocr_unavailable_when_tesseract_is_missing(settings):
    assert pdf_pdfium.tesseract_path(settings) is None
    assert ingest.ocr_available(settings) is False


def test_ocr_unavailable_when_pytesseract_is_not_installed(settings, monkeypatch):
    settings.tesseract_cmd = sys.executable  # an existing file, so only the missing module can stop it
    monkeypatch.setitem(sys.modules, "pytesseract", None)
    assert pdf_pdfium.ocr_available(settings) is False


def test_ocr_unavailable_when_the_executable_is_not_tesseract(settings):
    settings.tesseract_cmd = sys.executable  # runs, but is not Tesseract: must report False, not crash
    assert pdf_pdfium.ocr_available(settings) is False


def test_ocr_reads_a_scanned_page(tmp_path):
    # Checked at run time (not at collection), with a temporary data folder.
    s = Settings(data_dir=tmp_path / "data", pdf_engine="pdfium")
    if not pdf_pdfium.ocr_available(s):
        pytest.skip("Tesseract OCR is not installed (OCR is optional)")
    s.ensure_dirs()
    img = Image.new("RGB", (1600, 400), "white")
    ImageDraw.Draw(img).text((60, 120), "HELLO OCR 2026", fill="black", font=ImageFont.load_default(size=120))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    buf.seek(0)
    from reportlab.lib.utils import ImageReader
    res = extract(s, pdf(lambda c: c.drawImage(ImageReader(buf), 40, top(300), 515, 129)))
    assert res.ocr_used is True and "HELLO" in res.pages[0]["text"].upper()


# ------------------------------------------------------------------ thread safety

def test_concurrent_previews_and_extraction_do_not_crash(settings):
    data = make_pdf([{"text": PROSE, "code": "def f():\n    return 1"}, {"text": PROSE, "image": True}] * 3)
    (settings.files_dir / "c.pdf").write_bytes(data)
    doc = {"id": 7, "stored_name": "c.pdf"}

    def preview(n):
        out = settings.figures_dir / "preview_7" / f"p{n}.png"
        out.unlink(missing_ok=True)
        return ingest.render_page_png(settings, doc, n).exists()

    def extraction(_):
        return ingest.extract_document(settings.files_dir / "c.pdf", settings.figures_dir, settings=settings).page_count

    with ThreadPoolExecutor(max_workers=6) as pool:
        jobs = [pool.submit(preview, n) for n in range(1, 7) for _ in range(2)]
        jobs += [pool.submit(extraction, i) for i in range(4)]
        results = [j.result(timeout=60) for j in jobs]
    assert results[:12] == [True] * 12 and results[12:] == [6] * 4


# ------------------------------------------------------------------ API wiring

LECTURE = [
    {"text": "Lecture 1: Software Testing\nWhy we test software."},
    {"text": "Mocks replace real dependencies such as databases.",
     "code": "def test_add():\n    assert add(2, 3) == 5\n    assert add(-1, 1) == 0"},
    {"image": True},
]


def test_api_end_to_end_with_pdfium_engine(tmp_path, monkeypatch):
    monkeypatch.setenv("TESSDATA_PREFIX", str(tmp_path / "none"))
    s = Settings(data_dir=tmp_path / "data", pdf_engine="pdfium", tesseract_cmd=str(tmp_path / "missing.exe"))
    with TestClient(create_app(s, FakeLLM()), base_url=BASE_URL) as client:
        health = client.get("/api/health").json()
        assert health["pdf_engine"] == "pdfium" and health["ocr"] is False
        course = client.post("/api/courses", json={"name": "SE"}).json()
        lec = client.post("/api/lectures", json={"course_id": course["id"], "title": "Testing", "number": 1}).json()
        files = [("files", ("lecture.pdf", make_pdf(LECTURE), "application/pdf")),
                 ("files", ("locked.pdf", encrypted("pw"), "application/pdf")),
                 ("files", ("broken.pdf", damaged_variants(make_pdf(LECTURE))["truncated"], "application/pdf"))]
        r = client.post(f"/api/lectures/{lec['id']}/documents", files=files)
        assert r.status_code == 201
        body = r.json()
        assert [a["name"] for a in body["accepted"]] == ["lecture.pdf"]
        errors = {x["name"]: x["error"] for x in body["rejected"]}
        assert "password-protected" in errors["locked.pdf"] and "may be damaged" in errors["broken.pdf"]

        doc_id = body["accepted"][0]["id"]
        end = time.time() + 20
        while (doc := client.get(f"/api/documents/{doc_id}").json())["status"] in ("queued", "processing"):
            assert time.time() < end
            time.sleep(0.05)
        assert doc["status"] == "needs_ocr" and doc["page_count"] == 3 and doc["scanned_pages"] == 1
        pages = client.get(f"/api/documents/{doc_id}/pages").json()["pages"]
        assert "```python\ndef test_add():\n    assert add(2, 3) == 5" in pages[1]["text"]
        img = client.get(f"/api/lectures/{lec['id']}/page-image", params={"page": 2})
        assert img.status_code == 200 and img.headers["content-type"] == "image/png"
        assert Image.open(io.BytesIO(img.content)).size in ((909, 1286), (910, 1287))


# ------------------------------------------------------------------ parity with the current PyMuPDF engine

PARITY_FIXTURES = {
    "integration_lecture": [
        {"text": "Lecture 1: Software Testing\nWhy we test software."},
        {"text": "Unit tests verify a single unit in isolation.\nThey should be fast and deterministic."},
        {"text": "Mocks replace real dependencies such as databases.",
         "code": "def test_add():\n    assert add(2, 3) == 5\n    assert add(-1, 1) == 0"},
        {"image": True},
    ],
    "patterns": [
        {"text": "Lecture 2: Design Patterns\nAgenda"},
        {"text": "The Observer pattern lets subjects notify observers about state changes."},
        {"text": "Diagram of the Strategy pattern", "image": True},
    ],
    "nested_code": [
        {"text": "Recursion", "code": "def fib(n):\n    if n < 2:\n        return n\n    return fib(n - 1) + fib(n - 2)"},
    ],
}


@pytest.mark.skipif(importlib.util.find_spec("pymupdf") is None, reason="PyMuPDF not installed")
@pytest.mark.parametrize("name", sorted(PARITY_FIXTURES))
def test_same_output_as_pymupdf(settings, tmp_path, name):
    path = settings.files_dir / f"{name}.pdf"
    path.write_bytes(make_pdf(PARITY_FIXTURES[name]))
    old = ingest.extract_document(path, tmp_path / "old_figs", try_ocr=False)  # current default engine
    new = ingest.extract_document(path, tmp_path / "new_figs", try_ocr=False, settings=settings)
    assert [(p["text"], p["has_code"], p["is_scanned"]) for p in new.pages] == \
           [(p["text"], p["has_code"], p["is_scanned"]) for p in old.pages]
    assert [(f["page_number"], f["width"], f["height"]) for f in new.figures] == \
           [(f["page_number"], f["width"], f["height"]) for f in old.figures]
    assert (new.page_count, new.scanned_pages, new.needs_ocr) == (old.page_count, old.scanned_pages, old.needs_ocr)

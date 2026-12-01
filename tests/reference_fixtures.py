"""Synthetic PDFs whose PyMuPDF extraction results are preserved in tests/reference/pymupdf_reference.json, so the
PDFium engine can still be compared with PyMuPDF after PyMuPDF is removed.

Every fixture is generated in code (ReportLab in invariant mode, or hand-written PDF objects): no PDF files are stored
and no real documents are used. `identical=True` means PDFium must reproduce PyMuPDF's output exactly. `identical=False`
marks a deliberate improvement where only the reading order / line splitting differs; the test then checks that no
text is lost or added and that every other result matches."""
from __future__ import annotations

import base64
import hashlib
import re
import zlib
from dataclasses import dataclass
from typing import Callable

from reportlab.pdfbase.pdfmetrics import stringWidth

from .fakes import make_pdf
from .pdf_fixtures import cmyk_jpeg, encrypted, image, neutral_font_pdf, pdf, top, tounicode_pdf


_STREAM = re.compile(rb"stream\r?\n(.*?)endstream", re.S)


def content_digest(data: bytes) -> str | None:
    """SHA-256 of the decoded contents of every stream in the PDF. Unlike the raw bytes, this does not depend on the
    zlib build of the Python that generated the fixture (Python 3.12 and 3.15 compress differently). None for
    encrypted PDFs, whose streams can't be decoded without decrypting them."""
    if b"/Encrypt" in data:
        return None
    h = hashlib.sha256()
    for m in _STREAM.finditer(data):
        head = data[max(0, m.start() - 400):m.start()]
        head = head[head.rfind(b" obj"):]  # the dictionary of this stream object
        raw = m.group(1).rstrip(b"\r\n")
        if b"/ASCII85Decode" in head:
            raw = base64.a85decode(raw.strip().removesuffix(b"~>"))
        if b"/FlateDecode" in head:
            raw = zlib.decompress(raw)
        h.update(len(raw).to_bytes(8, "big") + raw)
    return h.hexdigest()


@dataclass(frozen=True)
class Fixture:
    build: Callable[[], bytes]
    identical: bool
    note: str = ""


PROSE = "This page explains the architecture of the system."
CODE = ["def fib(n):", "    if n < 2:", "        return n      # base case",
        "    return fib(n - 1) + fib(n - 2)", "x      = 1      # aligned", "count  = 10     # columns"]


def _code_and_figures() -> bytes:
    def page1(c):
        c.setFont("Helvetica-Bold", 16)
        c.drawString(72, top(72), "Lecture 3: Recursion")
        c.setFont("Helvetica", 11)
        c.drawString(72, top(104), PROSE)
        c.drawString(72, top(120), "Example in Python:")
        c.setFont("Courier", 10)
        for i, line in enumerate(CODE):
            c.drawString(72, top(146 + 12 * i), line)
        c.drawImage(image(400, 300), 72, top(520), 300, 225)
        c.drawImage(image(60, 60, (200, 50, 50)), 420, top(520), 40, 40)  # icon below the figure threshold

    def page2(c):
        c.setFont("Helvetica", 11)
        c.drawString(72, top(72), "Page 2 has a CMYK JPEG diagram of the call stack.")
        c.drawImage(cmyk_jpeg(320, 240, (0, 200, 0, 30)), 72, top(400), 320, 240)

    def page3(c):  # scanned-looking: one full-page image, no text layer
        c.drawImage(image(800, 1000, (240, 240, 240)), 0, 0, 595, 842)

    return pdf(page1, page2, page3)


def _multi_page_notes() -> bytes:
    pages = []
    for n in range(12):
        def page(c, n=n):
            c.setFont("Helvetica-Bold", 14)
            c.drawString(72, top(72), f"Section {n + 1}: Software maintenance")
            c.setFont("Helvetica", 11)
            for j in range(10):
                c.drawString(72, top(100 + 16 * j), f"Line {j} of section {n + 1}: refactoring keeps behaviour unchanged.")
            c.setFont("Courier", 10)
            for j, line in enumerate(["def refactor(code):", "    return simplify(code)"]):
                c.drawString(72, top(290 + 12 * j), line)
        pages.append(page)
    return pdf(*pages)


def _letter_spaced_heading() -> bytes:
    def page(c):
        t = c.beginText(72, top(100))
        t.setFont("Helvetica-Bold", 16)
        t.setCharSpace(3)
        t.textLine("ARCHITECTURE")
        c.drawText(t)
        c.setFont("Helvetica", 11)
        c.drawString(72, top(130), PROSE)
    return pdf(page)


def _columns_with_several_paragraphs() -> bytes:
    def page(c):
        c.setFont("Helvetica", 11)
        for i in range(8):
            c.drawString(330, top(100 + 16 * i), f"Right paragraph line {i}")
        for i in range(3):
            c.drawString(72, top(100 + 16 * i), f"Left first paragraph {i}")
            c.drawString(72, top(180 + 16 * i), f"Left second paragraph {i}")
    return pdf(page)


def _narrow_gutter_columns() -> bytes:
    left_width = stringWidth("Left column sentence number 0 continues here.", "Helvetica", 10)

    def page(c):
        c.setFont("Helvetica", 10)
        for i in range(4):
            c.drawString(72, top(100 + 14 * i), f"Left column sentence number {i} continues here.")
            c.drawString(72 + left_width + 18, top(100 + 14 * i), f"Right column sentence number {i} goes on.")
    return pdf(page)


def _spaced_table() -> bytes:
    rows = [("Pattern", "Category", "Purpose"), ("Observer", "Behavioural", "Notify"),
            ("Factory", "Creational", "Create"), ("Adapter", "Structural", "Convert")]

    def page(c):
        c.setFont("Helvetica", 11)
        for r, cells in enumerate(rows):
            for x, cell in zip((72, 230, 390), cells):
                c.drawString(x, top(100 + 34 * r), cell)
    return pdf(page)


FIXTURES: dict[str, Fixture] = {
    "lecture_with_scanned_page": Fixture(lambda: make_pdf([
        {"text": "Lecture 1: Software Testing\nWhy we test software."},
        {"text": "Unit tests verify a single unit in isolation.\nThey should be fast and deterministic."},
        {"text": "Mocks replace real dependencies such as databases.",
         "code": "def test_add():\n    assert add(2, 3) == 5\n    assert add(-1, 1) == 0"},
        {"image": True},
    ]), identical=True),
    "patterns_with_figure_page": Fixture(lambda: make_pdf([
        {"text": "Lecture 2: Design Patterns\nAgenda"},
        {"text": "The Observer pattern lets subjects notify observers about state changes."},
        {"text": "Diagram of the Strategy pattern", "image": True},
    ]), identical=True),
    "nested_code": Fixture(lambda: make_pdf([
        {"text": "Recursion", "code": "def fib(n):\n    if n < 2:\n        return n\n    return fib(n - 1) + fib(n - 2)"},
    ]), identical=True),
    "code_aligned_and_figures": Fixture(_code_and_figures, identical=True),
    "owner_password_only": Fixture(lambda: encrypted(""), identical=True),
    "emoji_and_math_symbols": Fixture(lambda: tounicode_pdf(b"Smile A and math B here",
                                                            {b"41": b"D83DDE00", b"42": b"D835DC65"}), identical=True),
    "multi_page_notes": Fixture(_multi_page_notes, identical=True),
    "letter_spaced_heading": Fixture(_letter_spaced_heading, identical=True),
    "monospaced_font_with_neutral_name": Fixture(lambda: neutral_font_pdf(
        b"BT /F1 10 Tf 72 700 Td (def show\\(n\\):) Tj 24 -12 Td (return n) Tj ET", flags=33), identical=True),
    "columns_with_several_paragraphs": Fixture(
        _columns_with_several_paragraphs, identical=False,
        note="Same order (left column, then right). PyMuPDF makes every left-column line its own paragraph; "
             "PDFium keeps each paragraph's lines together."),
    "narrow_gutter_columns": Fixture(
        _narrow_gutter_columns, identical=False,
        note="PyMuPDF interleaves left and right lines; PDFium reads the left column, then the right (B3 fix)."),
    "spaced_table": Fixture(
        _spaced_table, identical=False,
        note="Both read row by row. PyMuPDF keeps a row's cells together; PDFium puts a blank line between cells "
             "(cosmetic; possible later improvement)."),
}

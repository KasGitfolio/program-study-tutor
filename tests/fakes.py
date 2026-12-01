"""Test doubles and PDF builders. Test PDFs are synthetic and built with ReportLab (a test-only dependency),
so the fixtures don't depend on either PDF engine under test."""
from __future__ import annotations

import io

from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from aitutor.llm import LLMError, Usage


class FakeLLM:
    def __init__(self, answer: str = "Unit tests check one unit in isolation [Lecture 1: Testing, p. 2].",
                 cards: list[dict] | None = None, fail: LLMError | None = None):
        self.answer = answer
        self.cards = cards if cards is not None else [
            {"front": "What is a unit test?", "back": "A test of one unit in isolation.", "source_page": 2},
            {"front": "What does a mock replace?", "back": "A real dependency.", "source_page": 3},
        ]
        self.fail = fail
        self.calls: list[dict] = []

    def stream(self, system, messages, max_tokens=16000):
        self.calls.append({"system": system, "messages": messages})
        if self.fail:
            raise self.fail
        for word in self.answer.split(" "):
            yield word + " "
        yield Usage(model="claude-opus-5-5", input_tokens=1000, output_tokens=50, cache_read_tokens=500)

    def complete_json(self, system, messages, schema, max_tokens=16000):
        self.calls.append({"system": system, "messages": messages, "schema": schema})
        if self.fail:
            raise self.fail
        return {"cards": self.cards}, Usage(model="claude-opus-5-5", input_tokens=2000, output_tokens=300)


PAGE_W, PAGE_H = 595, 842  # A4 in points


def make_pdf(pages: list[dict]) -> bytes:
    """pages: [{"text": str, "code": str|None, "image": bool}]. Same layout as the original PyMuPDF builder:
    Helvetica 11 text lines 16 pt apart from y=72 (measured from the top), Courier 11 code with 6.6 pt per indent
    space, and a 400x300 grey image in the box (50, 50)-(550, 450)."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(PAGE_W, PAGE_H), invariant=True)
    for p in pages:
        y = 72
        if p.get("text"):
            c.setFont("Helvetica", 11)
            for line in p["text"].splitlines():
                c.drawString(72, PAGE_H - y, line)
                y += 16
        if p.get("code"):
            y += 10
            c.setFont("Courier", 11)
            for line in p["code"].splitlines():
                indent = (len(line) - len(line.lstrip(" "))) * 6.6
                c.drawString(72 + indent, PAGE_H - y, line.lstrip(" "))
                y += 14
        if p.get("image"):
            img = ImageReader(Image.new("RGB", (400, 300), (180, 180, 180)))
            c.drawImage(img, 50, PAGE_H - 450, 500, 400, preserveAspectRatio=True, anchor="c")
        c.showPage()
    c.save()
    return buf.getvalue()


BASE_URL = "http://127.0.0.1:8765"  # the app only accepts requests addressed to localhost

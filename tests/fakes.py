"""Test doubles and PDF builders."""
from __future__ import annotations

import pymupdf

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


def make_pdf(pages: list[dict]) -> bytes:
    """pages: [{"text": str, "code": str|None, "image": bool}]"""
    doc = pymupdf.open()
    for p in pages:
        page = doc.new_page()
        y = 72
        if p.get("text"):
            for line in p["text"].splitlines():
                page.insert_text((72, y), line, fontname="helv", fontsize=11)
                y += 16
        if p.get("code"):
            y += 10
            for line in p["code"].splitlines():
                indent = (len(line) - len(line.lstrip(" "))) * 6.6
                page.insert_text((72 + indent, y), line.lstrip(" "), fontname="cour", fontsize=11)
                y += 14
        if p.get("image"):
            pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 400, 300), 0)
            pix.clear_with(180)
            page.insert_image(pymupdf.Rect(50, 50, 550, 450), pixmap=pix)
    data = doc.tobytes()
    doc.close()
    return data


BASE_URL = "http://127.0.0.1:8765"  # the app only accepts requests addressed to localhost

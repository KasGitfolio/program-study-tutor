"""Shared pieces of PDF ingestion: limits, result type, upload error, text cleanup and code-language guessing.
Pure Python; no PDF library is imported here."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

MIN_FIGURE_PX = 120           # embedded images smaller than this (either side) are not saved as figures
MAX_FIGURES_PER_DOC = 60
SCANNED_TEXT_THRESHOLD = 25   # a page with images and fewer text characters than this looks scanned

# C0 controls (except tab/newline/CR), DEL, zero-width and bidi-override characters
_CONTROL_RE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f​-‏‪-‮⁦-⁩]")


class UploadError(ValueError):
    pass


@dataclass
class ExtractResult:
    pages: list[dict]
    figures: list[dict]
    page_count: int
    scanned_pages: int
    ocr_used: bool
    needs_ocr: bool


def sanitize_text(text: str) -> str:
    """Normalize and strip control / bidi-override characters from extracted text."""
    text = unicodedata.normalize("NFC", text)
    text = _CONTROL_RE.sub("", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def guess_lang(code: str) -> str:
    """A best-effort language tag for a fenced code block (used for syntax highlighting)."""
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

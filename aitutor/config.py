"""Runtime configuration. Everything comes from environment variables; nothing secret is stored here.

The Anthropic API key is read by the SDK itself from ANTHROPIC_API_KEY (or an `ant auth login`
profile). It is never written to disk or the database by this app.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


# USD per million tokens. Cache writes are billed at 1.25x input (5-minute TTL).
PRICING = {
    "claude-opus-5-5": {"input": 4.00, "output": 20.00, "cache_read": 0.20, "cache_write": 5.00},
    "claude-sonnet-5-5": {"input": 2.00, "output": 10.00, "cache_read": 0.10, "cache_write": 2.50},
    "claude-haiku-5-5": {"input": 0.10, "output": 0.50, "cache_read": 0.01, "cache_write": 0.125},
}


PDF_ENGINES = ("pymupdf", "pdfium")  # PyMuPDF is the default; PDFium (pypdfium2) is the permissive-licence engine
PREVIEW_PIXELS_RANGE = (10_000, 500_000_000)  # valid AITUTOR_MAX_PREVIEW_PIXELS values (inclusive)


def _preview_pixels(raw) -> int:
    """Strictly parse AITUTOR_MAX_PREVIEW_PIXELS (text from the environment, or an int)."""
    lo, hi = PREVIEW_PIXELS_RANGE
    message = (f"AITUTOR_MAX_PREVIEW_PIXELS must be a whole number of pixels from {lo:,} to {hi:,} "
               f"(got {raw!r})")
    if isinstance(raw, bool):
        raise ValueError(message)
    try:
        value = raw if isinstance(raw, int) else int(str(raw).strip())
    except ValueError:
        raise ValueError(message) from None
    if not lo <= value <= hi:
        raise ValueError(message)
    return value


@dataclass
class Settings:
    data_dir: Path = field(default_factory=lambda: Path(os.environ.get("AITUTOR_DATA_DIR", "data")).resolve())
    model: str = field(default_factory=lambda: os.environ.get("AITUTOR_MODEL", "claude-sonnet-5-5"))
    effort: str = field(default_factory=lambda: os.environ.get("AITUTOR_EFFORT", "medium"))
    max_upload_mb: int = field(default_factory=lambda: _env_int("AITUTOR_MAX_UPLOAD_MB", 50))
    max_pages: int = field(default_factory=lambda: _env_int("AITUTOR_MAX_PAGES", 600))
    max_files_per_upload: int = field(default_factory=lambda: _env_int("AITUTOR_MAX_FILES", 20))
    # Defaults for budget caps; the user can change them in the app (stored in the settings table).
    monthly_budget_usd: float = field(default_factory=lambda: _env_float("AITUTOR_MONTHLY_BUDGET_USD", 20.0))
    session_budget_usd: float = field(default_factory=lambda: _env_float("AITUTOR_SESSION_BUDGET_USD", 2.0))
    # A lecture whose text fits under this many (estimated) tokens is sent whole and prompt-cached.
    full_context_token_limit: int = field(default_factory=lambda: _env_int("AITUTOR_FULL_CONTEXT_TOKENS", 120_000))
    # Cap on lecture text sent for one flashcard generation (cost control); longer lectures use the first pages
    # unless a page range or topics are chosen.
    cardgen_max_tokens: int = field(default_factory=lambda: _env_int("AITUTOR_CARDGEN_MAX_TOKENS", 60_000))
    # PDF engine: "pymupdf" (default) or "pdfium". See TECHNICAL_DECISIONS.md (PDF engine migration).
    pdf_engine: str = field(default_factory=lambda: os.environ.get("AITUTOR_PDF_ENGINE", "pymupdf"))
    # PDFium engine only: path to tesseract.exe for optional OCR. Empty = look on PATH and in the default
    # Windows install folder. OCR is optional; the app works without Tesseract.
    tesseract_cmd: str = field(default_factory=lambda: os.environ.get("AITUTOR_TESSERACT_CMD", ""))
    # PDFium engine only: largest bitmap (in pixels) rendered for a page preview or OCR, or decoded for a figure.
    # Larger pages are rendered at a lower resolution instead; larger embedded images are skipped.
    # Read as text and validated strictly in __post_init__ (an invalid value is an error, not silently replaced).
    max_preview_pixels: int = field(default_factory=lambda: os.environ.get("AITUTOR_MAX_PREVIEW_PIXELS", "25000000"))

    def __post_init__(self) -> None:
        self.pdf_engine = (self.pdf_engine or "pymupdf").strip().lower()
        if self.pdf_engine not in PDF_ENGINES:
            raise ValueError(f"AITUTOR_PDF_ENGINE must be one of: {', '.join(PDF_ENGINES)} (got {self.pdf_engine!r})")
        self.tesseract_cmd = (self.tesseract_cmd or "").strip()
        self.max_preview_pixels = _preview_pixels(self.max_preview_pixels)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "aitutor.db"

    @property
    def files_dir(self) -> Path:
        return self.data_dir / "files"

    @property
    def figures_dir(self) -> Path:
        return self.data_dir / "figures"

    def ensure_dirs(self) -> None:
        for d in (self.data_dir, self.files_dir, self.figures_dir):
            d.mkdir(parents=True, exist_ok=True)


def price_for(model: str) -> dict:
    return PRICING.get(model, PRICING["claude-sonnet-5-5"])

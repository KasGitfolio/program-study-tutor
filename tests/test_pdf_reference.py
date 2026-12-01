"""Compare the PDFium engine with extraction results recorded from PyMuPDF (tests/reference/pymupdf_reference.json).
Does not need PyMuPDF, so the comparison keeps working after PyMuPDF is removed. Synthetic fixtures only."""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest
from PIL import Image

from aitutor import ingest
from aitutor.config import Settings

from .reference_fixtures import FIXTURES, content_digest

REFERENCE = json.loads((Path(__file__).parent / "reference" / "pymupdf_reference.json").read_text(encoding="utf-8"))
RECORDED = REFERENCE["fixtures"]


@pytest.fixture
def settings(tmp_path):
    s = Settings(data_dir=tmp_path / "data", tesseract_cmd=str(tmp_path / "no-tesseract.exe"))
    s.ensure_dirs()
    return s


def run_pdfium(settings: Settings, name: str):
    data = FIXTURES[name].build()
    path = settings.files_dir / f"{name}.pdf"
    path.write_bytes(data)
    res = ingest.extract_document(path, settings.figures_dir / name, try_ocr=False, settings=settings)
    return data, path, res


def test_reference_covers_every_fixture():
    assert set(RECORDED) == set(FIXTURES)
    assert REFERENCE["generator"].startswith("PyMuPDF")
    for name, fx in FIXTURES.items():
        assert RECORDED[name]["identical"] == fx.identical, f"{name}: regenerate the reference"


@pytest.mark.parametrize("name", sorted(FIXTURES))
def test_fixture_content_is_unchanged(name):
    # The recorded results belong to this fixture content. A change (e.g. a ReportLab upgrade) is reported here, so a
    # failure elsewhere can be told apart from an engine regression. Compares decoded stream contents, because the raw
    # bytes depend on the Python build's zlib (3.12 and 3.15 differ). Encrypted fixtures have no content digest; the
    # exact-match test below still checks them in full.
    expected = RECORDED[name]["content_sha256"]
    if expected is None:
        pytest.skip("encrypted fixture: covered by the exact-match test")
    assert content_digest(FIXTURES[name].build()) == expected, (
        f"{name}: the synthetic fixture changed since the PyMuPDF reference was recorded")


@pytest.mark.parametrize("name", sorted(n for n, f in FIXTURES.items() if f.identical))
def test_pdfium_matches_pymupdf_exactly(settings, name):
    ref = RECORDED[name]
    _, _, res = run_pdfium(settings, name)
    assert [{"text": p["text"], "has_code": p["has_code"], "is_scanned": p["is_scanned"]} for p in res.pages] \
        == ref["pages"]
    assert [[f["page_number"], f["width"], f["height"]] for f in res.figures] == ref["figures"]
    assert (res.page_count, res.scanned_pages, res.needs_ocr) == (ref["page_count"], ref["scanned_pages"],
                                                                  ref["needs_ocr"])


@pytest.mark.parametrize("name", sorted(n for n, f in FIXTURES.items() if not f.identical))
def test_pdfium_keeps_all_content_where_layout_differs(settings, name):
    """Deliberate reading-order / line-splitting improvements: same words, flags and figures; order may differ."""
    ref = RECORDED[name]
    _, _, res = run_pdfium(settings, name)
    assert res.page_count == ref["page_count"] and res.scanned_pages == ref["scanned_pages"]
    for got, want in zip(res.pages, ref["pages"]):
        assert Counter(got["text"].split()) == Counter(want["text"].split())
        assert (got["has_code"], got["is_scanned"]) == (want["has_code"], want["is_scanned"])
    assert [[f["page_number"], f["width"], f["height"]] for f in res.figures] == ref["figures"]


@pytest.mark.parametrize("name", sorted(FIXTURES))
def test_preview_sizes_match_pymupdf(settings, name):
    _, path, res = run_pdfium(settings, name)
    for page, (w, h) in enumerate(RECORDED[name]["previews_110dpi"], start=1):
        img = Image.open(ingest.render_page_png(settings, {"id": name, "stored_name": path.name}, page))
        assert abs(img.width - w) <= 1 and abs(img.height - h) <= 1, f"{name} page {page}"

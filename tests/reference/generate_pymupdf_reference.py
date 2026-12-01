"""Record PyMuPDF's extraction results for the synthetic fixtures in tests/reference_fixtures.py.

Needs PyMuPDF installed, so it can only be re-run before PyMuPDF is removed. Writes tests/reference/
pymupdf_reference.json. Uses temporary folders only; never touches the real data folder.

    .venv\\Scripts\\python.exe -m tests.reference.generate_pymupdf_reference
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
from datetime import date
from pathlib import Path

import pymupdf

from aitutor import ingest
from tests.reference_fixtures import FIXTURES

OUT = Path(__file__).with_name("pymupdf_reference.json")


def record(data: bytes, work: Path) -> dict:
    path = work / "fixture.pdf"
    path.write_bytes(data)
    res = ingest.extract_document(path, work / "figures", try_ocr=False)  # no settings: the PyMuPDF engine
    with pymupdf.open(path) as doc:
        previews = [list(doc[i].get_pixmap(dpi=110).irect[2:]) for i in range(doc.page_count)]
    return {
        "sha256": hashlib.sha256(data).hexdigest(),
        "page_count": res.page_count,
        "scanned_pages": res.scanned_pages,
        "needs_ocr": res.needs_ocr,
        "pages": [{"text": p["text"], "has_code": p["has_code"], "is_scanned": p["is_scanned"]} for p in res.pages],
        "figures": [[f["page_number"], f["width"], f["height"]] for f in res.figures],
        "previews_110dpi": previews,
    }


def main() -> None:
    if os.environ.get("AITUTOR_PDF_ENGINE", "pymupdf").strip().lower() != "pymupdf":
        sys.exit("Unset AITUTOR_PDF_ENGINE: the reference must come from PyMuPDF.")
    out = {"generator": "PyMuPDF " + pymupdf.VersionBind, "generated": date.today().isoformat(),
           "note": "Synthetic fixtures only (tests/reference_fixtures.py). Do not edit by hand.", "fixtures": {}}
    with tempfile.TemporaryDirectory(prefix="pymupdf-reference-") as tmp:
        for name, fx in FIXTURES.items():
            work = Path(tmp) / name
            work.mkdir()
            out["fixtures"][name] = {"identical": fx.identical, "note": fx.note, **record(fx.build(), work)}
    OUT.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {OUT} ({len(out['fixtures'])} fixtures, {out['generator']})")


if __name__ == "__main__":
    main()

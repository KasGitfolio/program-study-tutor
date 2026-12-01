"""Synthetic PDF builders for the PDF-engine tests. Everything is generated locally; no real documents are used.
ReportLab is a test-only dependency; `raw_pdf` writes minimal PDFs by hand for cases ReportLab can't express."""
from __future__ import annotations

import io
from typing import Callable

from PIL import Image
from reportlab.lib.pdfencrypt import StandardEncryption
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

A4 = (595, 842)


def pdf(*pages: Callable[[canvas.Canvas], None], pagesize=A4, encrypt: StandardEncryption | None = None) -> bytes:
    """Build a PDF with one page per drawing function. Coordinates are ReportLab's (origin bottom-left)."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=pagesize, invariant=True, encrypt=encrypt)
    for draw in pages:
        draw(c)
        c.showPage()
    c.save()
    return buf.getvalue()


def top(y: float, pagesize=A4) -> float:
    """Convert a distance from the top of the page to ReportLab's bottom-left y."""
    return pagesize[1] - y


def image(w: int, h: int, color=(70, 130, 180), mode: str = "RGB") -> ImageReader:
    return ImageReader(Image.new(mode, (w, h), color))


def cmyk_jpeg(w: int, h: int, cmyk=(0, 255, 0, 0)) -> ImageReader:
    buf = io.BytesIO()
    Image.new("CMYK", (w, h), cmyk).save(buf, "JPEG", quality=95)
    buf.seek(0)
    return ImageReader(buf)


def half_transparent(w: int = 200, h: int = 160) -> ImageReader:
    """Left half opaque red, right half fully transparent."""
    img = Image.new("RGBA", (w, h), (255, 0, 0, 255))
    img.paste((0, 0, 255, 0), (w // 2, 0, w, h))
    return ImageReader(img)


def encrypted(user_password: str, owner_password: str = "owner-pw", text: str = "Encrypted lecture notes") -> bytes:
    def page(c):
        c.setFont("Helvetica", 12)
        c.drawString(72, top(100), text)
    return pdf(page, encrypt=StandardEncryption(user_password, ownerPassword=owner_password, strength=128))


def raw_pdf(objects: list[bytes]) -> bytes:
    """A minimal, valid PDF from object bodies (object 1 must be the catalog), with a correct xref table."""
    out = io.BytesIO()
    out.write(b"%PDF-1.7\n")
    offsets = []
    for i, body in enumerate(objects, 1):
        offsets.append(out.tell())
        out.write(f"{i} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for off in offsets:
        out.write(f"{off:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()


def neutral_font_pdf(content: bytes, flags: int, proportional: bool = False) -> bytes:
    """One page using a non-embedded font named 'CodeFace' (no 'mono'/'courier' in its name) with the given
    font-descriptor flags (1 = FixedPitch, 32 = Nonsymbolic). Widths are all 600 units (a monospaced font) unless
    `proportional`, in which case they vary like a normal text font (PDFium infers fixed pitch from equal widths)."""
    widths = [278 if code == 32 else 450 + (code * 37) % 300 for code in range(32, 127)] if proportional \
        else [600] * 95
    return raw_pdf([
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> "
        b"/Contents 6 0 R >>",
        b"<< /Type /Font /Subtype /TrueType /BaseFont /CodeFace /FirstChar 32 /LastChar 126 /Widths ["
        + b" ".join(str(w).encode() for w in widths) + b"] /FontDescriptor 5 0 R >>",
        b"<< /Type /FontDescriptor /FontName /CodeFace /Flags %d /FontBBox [0 -200 600 800] /ItalicAngle 0 "
        b"/Ascent 800 /Descent -200 /CapHeight 700 /StemV 80 >>" % flags,
        b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
    ])


def tounicode_pdf(text: bytes, mapping: dict[bytes, bytes]) -> bytes:
    """One line of Helvetica text whose glyph codes are mapped to Unicode through a ToUnicode CMap, e.g.
    {b"41": b"D83DDE00"} makes every 'A' read as U+1F600 (UTF-16BE surrogate pair). Unmapped codes keep their
    normal meaning."""
    pairs = b" ".join(b"<%s> <%s>" % (code, uni) for code, uni in mapping.items())
    cmap = (b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CIDSystemInfo << /Registry (Adobe) "
            b"/Ordering (UCS) /Supplement 0 >> def /CMapName /Adobe-Identity-UCS def /CMapType 2 def "
            b"1 begincodespacerange <00> <FF> endcodespacerange %d beginbfchar " % len(mapping) + pairs +
            b" endbfchar endcmap CMapName currentdict /CMap defineresource pop end end")
    content = b"BT /F1 14 Tf 72 700 Td (" + text + b") Tj ET"
    return raw_pdf([
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> "
        b"/Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /ToUnicode 6 0 R >>",
        b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
        b"<< /Length %d >>\nstream\n" % len(cmap) + cmap + b"\nendstream",
    ])


def nested_forms_pdf(depth: int, fanout: int = 4, image_px: int = 150) -> bytes:
    """One grey image reused through `depth` levels of nested Form XObjects, each level drawing the one below
    `fanout` times: fanout**depth placements of the same image. A line of text keeps the page from looking scanned."""
    n = image_px * image_px * 3
    objs: list[bytes | None] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        None,  # the page, filled in below
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceRGB /BitsPerComponent 8 "
        b"/Length %d >>\nstream\n" % (image_px, image_px, n) + bytes([90]) * n + b"\nendstream",
    ]
    child, child_id = b"/I", 5
    for _ in range(depth):
        body = b"q 1 0 0 1 0 0 cm %s Do Q\n" % child * fanout
        objs.append(b"<< /Type /XObject /Subtype /Form /BBox [0 0 600 600] /Resources << /XObject << %s %d 0 R >> >> "
                    b"/Length %d >>\nstream\n" % (child, child_id, len(body)) + body + b"\nendstream")
        child, child_id = b"/F", len(objs)
    content = b"BT /T 11 Tf 72 780 Td (Nested forms reuse one image many times.) Tj ET q 100 0 0 100 72 400 cm %s Do Q" \
        % child
    objs.append(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
    objs[2] = (b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /T 4 0 R >> "
               b"/XObject << %s %d 0 R >> >> /Contents %d 0 R >>" % (child, child_id, len(objs)))
    return raw_pdf(objs)


def empty_page_tree_pdf() -> bytes:
    """Structurally valid, but with zero pages."""
    return raw_pdf([b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [] /Count 0 >>"])


def damaged_variants(good: bytes) -> dict[str, bytes]:
    return {
        "header_only": b"%PDF-1.4\n%%EOF\n",
        "truncated": good[: len(good) // 2],
        "garbage": b"%PDF-1.7\n" + bytes(range(256)) * 40,
        "no_xref": good.split(b"xref")[0] + b"%%EOF\n",
    }

"""The PDF engine (pypdfium2 + Pillow): validation, per-page text with fenced code blocks, figures re-encoded as PNG,
scanned-page detection, optional OCR and page previews. Licences: pypdfium2 Apache-2.0/BSD-3-Clause, PDFium
BSD-style, Pillow MIT-CMU, pytesseract Apache-2.0 (optional) -- all permissive (see THIRD_PARTY_NOTICES.md).
It replaced PyMuPDF (AGPL) in 2026-12; tests/reference/ keeps PyMuPDF's results for comparison.

PDFs are untrusted input. PDFium is not thread-safe, so every call into it is made while holding _LOCK and every
PDFium object is closed explicitly inside the lock (never left to the garbage collector on another thread). The lock
is taken per page, so page previews can still be served while a long document is being processed.
"""
from __future__ import annotations

import ctypes
import hashlib
import logging
import math
import os
import re
import shutil
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from PIL import Image

from .config import Settings
from .pdf_common import (MAX_FIGURES_PER_DOC, MIN_FIGURE_PX, SCANNED_TEXT_THRESHOLD, ExtractResult, UploadError,
                         guess_lang, sanitize_text)

log = logging.getLogger(__name__)

_LOCK = threading.RLock()

PREVIEW_DPI = 110
OCR_DPI = 200
MONO_FONT_KEYS = ("mono", "courier", "consol", "menlo", "inconsolata", "source code", "firacode", "dejavusansm")
FIXED_PITCH_FLAG = 1          # PDF font descriptor flag bit 1
SAME_LINE = 0.5               # baselines closer than this many font sizes are one line (sub/superscripts included)
COLUMN_GAP = 3.0              # a horizontal gap wider than this many font sizes splits a row into separate lines
GUTTER_GAP = 1.0              # a narrower gap (> this many font sizes) splits a row only if a neighbouring row has
                              # whitespace at the same x with text on both sides (a column gutter, not a wide space)
PARAGRAPH_GAP = 0.9           # a vertical gap wider than this many font sizes starts a new paragraph (block)
WORD_GAP = 0.15               # a gap wider than this many font sizes between glyphs is a space
DEFAULT_MONO_ADVANCE = 0.6    # monospace character width in font sizes, used when it can't be measured
# Limits that keep a crafted PDF (e.g. one image reused through deeply nested forms, 4**depth placements) from causing
# unbounded work or memory. Real lecture slides stay far below them.
MAX_FORM_DEPTH = 8                     # nesting levels of Form XObjects searched for images
MAX_OBJECT_VISITS = 50_000             # page objects visited per page when looking for images
MAX_IMAGE_CANDIDATES_PER_PAGE = 100    # figure-sized image placements examined per page
MAX_HASH_BYTES_PER_PAGE = 128 * 2**20  # raw image bytes read for duplicate detection per page
_SURROGATES = re.compile("[\ud800-\udfff]")
_WINDOWS_TESSERACT = (Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe"),
                      Path(r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"))
_OCR_CACHE_SECONDS = 60
_ocr_cache: dict[tuple[str, str], tuple[float, bool]] = {}


# ---------------------------------------------------------------- validation

def check_document(data: bytes, filename: str, settings: Settings) -> None:
    """Open the PDF with PDFium; reject encrypted, damaged, empty or over-long documents with a friendly message."""
    with _LOCK:
        try:
            doc = pdfium.PdfDocument(data)
        except pdfium.PdfiumError as exc:
            code = getattr(exc, "err_code", None)
            if code == pdfium_c.FPDF_ERR_PASSWORD:
                raise UploadError(f"{filename}: password-protected PDFs are not supported") from None
            if code == pdfium_c.FPDF_ERR_SECURITY:
                raise UploadError(f"{filename}: this PDF uses an unsupported encryption method") from None
            raise UploadError(f"{filename}: could not be read as a PDF; it may be damaged or incomplete "
                              "(PdfiumError)") from None
        except Exception as exc:  # anything unexpected from the parser
            raise UploadError(f"{filename}: could not be read as a PDF ({exc.__class__.__name__})") from None
        try:
            page_count = len(doc)
        finally:
            doc.close()
    if page_count == 0:
        raise UploadError(f"{filename}: PDF has no pages")
    if page_count > settings.max_pages:
        raise UploadError(f"{filename}: {page_count} pages exceeds the {settings.max_pages}-page limit")


# ---------------------------------------------------------------- text

@dataclass(slots=True)
class _Char:
    ch: str
    ox: float       # pen origin x (exact column positions for monospace code)
    base: float     # baseline, top-down (only differences matter)
    x0: float       # loose box (font ascent/descent, glyph advance)
    x1: float
    top: float
    bottom: float
    size: float
    mono: bool


class _Line:
    __slots__ = ("chars", "x0", "x1", "top", "bottom", "size")

    def __init__(self, chars: list[_Char]):
        self.chars = chars
        self.x0 = min(c.x0 for c in chars)
        self.x1 = max(c.x1 for c in chars)
        self.top = min(c.top for c in chars)
        self.bottom = max(c.bottom for c in chars)
        self.size = max(c.size for c in chars)


def _is_mono(font_name: str, flags: int) -> bool:
    if flags & FIXED_PITCH_FLAG:
        return True
    name = font_name.lower()
    if len(name) > 7 and name[6] == "+":  # subset prefix, e.g. "ABCDEF+CourierNew"
        name = name[7:]
    return any(k in name for k in MONO_FONT_KEYS)


def _read_chars(textpage) -> list[_Char]:
    """Every real (not PDFium-generated) printable character with position, size and monospace flag.

    Characters outside the Basic Multilingual Plane (emoji, mathematical alphanumerics) arrive from PDFium as two
    UTF-16 surrogate halves at consecutive indices on platforms where wchar_t is 16-bit (Windows). They are joined
    back into one character here (box = union of both halves); a lone half is dropped. Reading per index (not one
    whole-page string) keeps index-to-position alignment exact on every platform."""
    n = pdfium_c.FPDFText_CountChars(textpage)
    ox, oy = ctypes.c_double(), ctypes.c_double()
    rect, rect2 = pdfium_c.FS_RECTF(), pdfium_c.FS_RECTF()
    name_buf = ctypes.create_string_buffer(256)
    flags = ctypes.c_int()
    mono_by_object: dict[int, bool] = {}
    out: list[_Char] = []
    i = 0
    while i < n:
        idx, i = i, i + 1
        if pdfium_c.FPDFText_IsGenerated(textpage, idx) == 1:
            continue  # spaces/newlines PDFium inferred; we infer our own from geometry
        u = pdfium_c.FPDFText_GetUnicode(textpage, idx)
        last = idx  # index of the last code unit of this character
        if 0xD800 <= u <= 0xDBFF:  # high surrogate: join with the following low surrogate
            low = pdfium_c.FPDFText_GetUnicode(textpage, i) if i < n else 0
            if not 0xDC00 <= low <= 0xDFFF:
                continue  # lone high surrogate: not a character
            u = 0x10000 + ((u - 0xD800) << 10) + (low - 0xDC00)
            last, i = i, i + 1
        elif 0xDC00 <= u <= 0xDFFF:
            continue  # lone low surrogate
        if u in (0, 0xFFFE, 0xFFFF) or (u < 32 and u != 9):
            continue
        ch = " " if u == 9 else chr(u)
        if not pdfium_c.FPDFText_GetLooseCharBox(textpage, idx, ctypes.byref(rect)):
            continue
        left, right, top, bottom = rect.left, rect.right, rect.top, rect.bottom
        if last != idx and pdfium_c.FPDFText_GetLooseCharBox(textpage, last, ctypes.byref(rect2)):
            left, right = min(left, rect2.left), max(right, rect2.right)
            top, bottom = max(top, rect2.top), min(bottom, rect2.bottom)
        pdfium_c.FPDFText_GetCharOrigin(textpage, idx, ctypes.byref(ox), ctypes.byref(oy))
        size = pdfium_c.FPDFText_GetFontSize(textpage, idx)
        box_h = top - bottom
        if size < 2 and box_h > 0:  # font set to 1pt and scaled by the text matrix
            size = box_h
        if size <= 0:
            continue
        obj = pdfium_c.FPDFText_GetTextObject(textpage, idx)
        key = ctypes.cast(obj, ctypes.c_void_p).value or 0
        mono = mono_by_object.get(key) if key else None
        if mono is None:
            pdfium_c.FPDFText_GetFontInfo(textpage, idx, name_buf, len(name_buf), ctypes.byref(flags))
            mono = _is_mono(name_buf.value.decode("latin-1", "replace"), flags.value)
            if key:
                mono_by_object[key] = mono
        out.append(_Char(ch, ox.value, -oy.value, left, right, -top, -bottom, size, mono))
    return out


def _is_gutter(row: list[_Char], x: float) -> bool:
    """True if `row` has whitespace at x with text on both sides (the row continues across a column gutter)."""
    left = right = False
    for c in row:
        if c.x0 < x < c.x1:
            return False
        if c.x1 <= x:
            left = True
        else:
            right = True
    return left and right


def _group_lines(chars: list[_Char]) -> list[_Line]:
    """Rows by baseline, then split rows into separate lines at column gutters: always at gaps wider than
    COLUMN_GAP, and at gaps wider than GUTTER_GAP when the row directly above or below has whitespace at the same x
    (a gutter lines up vertically; an unusually wide word space does not). Monospace runs are never split."""
    rows: list[list[_Char]] = []
    for c in sorted(chars, key=lambda c: (c.base, c.ox)):
        if rows and abs(c.base - rows[-1][0].base) <= SAME_LINE * max(c.size, rows[-1][0].size):
            rows[-1].append(c)
        else:
            rows.append([c])
    for row in rows:
        row.sort(key=lambda c: c.ox)

    def neighbours(r: int, size: float):
        for j in (r - 1, r + 1):
            if 0 <= j < len(rows) and abs(rows[j][0].base - rows[r][0].base) <= 2.5 * size:
                yield rows[j]

    lines: list[_Line] = []
    for r, row in enumerate(rows):
        seg = [row[0]]
        for prev, c in zip(row, row[1:]):
            gap, size = c.x0 - prev.x1, max(prev.size, c.size)
            split = False
            if not (prev.mono and c.mono):
                if gap > COLUMN_GAP * size:
                    split = True
                elif gap > GUTTER_GAP * size:
                    mid = (prev.x1 + c.x0) / 2
                    split = any(_is_gutter(other, mid) for other in neighbours(r, size))
            if split:
                lines.append(_Line(seg))
                seg = [c]
            else:
                seg.append(c)
        lines.append(_Line(seg))
    return lines


def _group_blocks(lines: list[_Line]) -> list[list[_Line]]:
    """Paragraph blocks: a line joins the block whose last line sits just above it and overlaps it horizontally.
    Blocks are then put in reading order by `_reading_order`."""
    blocks: list[list[_Line]] = []
    for ln in sorted(lines, key=lambda l: (l.top, l.x0)):
        for block in reversed(blocks):
            last = block[-1]
            gap = ln.top - last.bottom
            if -0.5 * ln.size <= gap <= PARAGRAPH_GAP * max(ln.size, last.size) and ln.x0 < last.x1 and ln.x1 > last.x0:
                block.append(ln)
                break
        else:
            blocks.append([ln])
    return _reading_order(blocks)


class _Box:
    __slots__ = ("block", "x0", "x1", "top", "bottom", "size", "single_line")

    def __init__(self, block: list[_Line]):
        self.block = block
        self.x0, self.x1 = min(l.x0 for l in block), max(l.x1 for l in block)
        self.top, self.bottom = min(l.top for l in block), max(l.bottom for l in block)
        self.size = max(l.size for l in block)
        self.single_line = len(block) == 1


def _split(boxes: list[_Box], vertical: bool) -> list[list[_Box]]:
    """Partition boxes at gaps no box crosses: side by side (vertical=True: columns) or stacked (bands)."""
    lo, hi = ("x0", "x1") if vertical else ("top", "bottom")
    groups: list[list[_Box]] = []
    end = None
    for b in sorted(boxes, key=lambda b: getattr(b, lo)):
        if groups and getattr(b, lo) < end:
            groups[-1].append(b)
            end = max(end, getattr(b, hi))
        else:
            groups.append([b])
            end = getattr(b, hi)
    return groups


def _looks_like_table(columns: list[list[_Box]]) -> bool:
    """Single-line cells whose tops line up across columns read row by row, not column by column."""
    boxes = [b for col in columns for b in col]
    if sum(b.single_line for b in boxes) < 0.8 * len(boxes):
        return False
    first, others = columns[0], [b for col in columns[1:] for b in col]
    aligned = sum(any(abs(b.top - o.top) <= 0.5 * max(b.size, o.size) for o in others) for b in first)
    return aligned >= 0.6 * len(first)


def _xy_cut(boxes: list[_Box]) -> list[_Box]:
    """Recursive XY-cut: split into columns first (so each column is read top to bottom), else into horizontal
    bands (so a full-width title, columns and footer stay in order). Tables of single-line cells read by rows."""
    if len(boxes) <= 1:
        return boxes
    columns = _split(boxes, vertical=True)
    if len(columns) > 1 and not _looks_like_table(columns):
        return [b for col in columns for b in _xy_cut(col)]
    bands = _split(boxes, vertical=False)
    if len(bands) > 1:
        return [b for band in bands for b in _xy_cut(band)]
    if len(columns) > 1:
        return [b for col in columns for b in _xy_cut(col)]
    return sorted(boxes, key=lambda b: (b.top, b.x0))  # overlapping in both directions: plain top-to-bottom


def _reading_order(blocks: list[list[_Line]]) -> list[list[_Line]]:
    return [b.block for b in _xy_cut([_Box(block) for block in blocks])]


def _prose_text(chars: list[_Char]) -> str:
    parts: list[str] = []
    prev: _Char | None = None
    for c in chars:
        if c.ch == " ":
            if prev is None or prev.ch == " ":
                continue  # collapse runs of spaces in prose
        elif prev is not None and prev.ch != " " and c.x0 - prev.x1 > WORD_GAP * max(c.size, prev.size):
            parts.append(" ")
        parts.append(c.ch)
        prev = c
    return "".join(parts).rstrip()


def _code_text(chars: list[_Char]) -> tuple[float, float, str]:
    """(x of first glyph, character width, text). PDFium merges runs of spaces, so aligned spacing is rebuilt from
    geometry: the gap after each glyph, divided by the character width, is the number of spaces. Counting from the
    previous glyph's end (not from column 0) keeps words intact even if a font flagged fixed-pitch isn't."""
    vis = [c for c in chars if c.ch.strip()]
    size = max(c.size for c in vis)
    steps = [b.ox - a.ox for a, b in zip(vis, vis[1:]) if b.ox - a.ox > 0.25 * size]
    cw = min(steps) if steps else DEFAULT_MONO_ADVANCE * size
    if cw > 0.75 * size:  # every glyph separated by spaces: can't measure, use the usual width
        cw = DEFAULT_MONO_ADVANCE * size
    parts, prev = [vis[0].ch], vis[0]
    for c in vis[1:]:
        gap = c.x0 - prev.x1
        parts.append(" " * (int(round(gap / cw)) if gap > 0 else 0) + c.ch)
        prev = c
    return vis[0].ox, cw, "".join(parts)


def page_text(page) -> tuple[str, bool]:
    """Return (text, has_code) for one page. Monospace lines become fenced code blocks (short single fragments become
    inline code); paragraph blocks are separated by blank lines."""
    textpage = page.get_textpage()
    try:
        chars = _read_chars(textpage)
    finally:
        textpage.close()
    if not chars:
        return "", False
    out: list[str] = []
    code_buf: list[tuple[float, float, str]] = []  # (x0, char width, text)
    has_code = False

    def flush_code():
        nonlocal has_code
        if not code_buf:
            return
        min_x = min(x for x, _, _ in code_buf)
        code = "\n".join(" " * min(int(round((x - min_x) / cw)) if cw > 0 else 0, 40) + t for x, cw, t in code_buf)
        if len(code_buf) == 1 and len(code.strip()) < 25:
            out.append(f"`{code.strip()}`")  # short monospace fragment: inline code
        else:
            out.append(f"```{guess_lang(code)}\n{code}\n```")
            has_code = True
        code_buf.clear()

    for block in _group_blocks(_group_lines(chars)):
        for ln in block:
            vis = [c for c in ln.chars if c.ch.strip()]
            if not vis:
                continue
            if sum(c.mono for c in vis) >= 0.6 * len(vis):
                code_buf.append(_code_text(ln.chars))
            else:
                flush_code()
                out.append(_prose_text(ln.chars))
        if not code_buf:  # paragraph break between blocks; code may continue across blocks
            out.append("")
    flush_code()
    # Safety net: never let a lone surrogate through (it cannot be stored as UTF-8 in SQLite or sent as JSON).
    return sanitize_text(_SURROGATES.sub("", "\n".join(out))), has_code


# ---------------------------------------------------------------- images and rendering

def _iter_images(page):
    """Image objects on the page, including inside Form XObjects, lazily and with bounded work: at most
    MAX_FORM_DEPTH levels of nesting and MAX_OBJECT_VISITS objects visited (of any type) per page."""
    objects = page.get_objects(filter=None, max_depth=MAX_FORM_DEPTH)  # lazy; yields each object as it is visited
    try:
        for visited, obj in enumerate(objects, 1):
            if visited > MAX_OBJECT_VISITS:
                log.info("page has more than %d objects; not looking further for images", MAX_OBJECT_VISITS)
                return
            if obj.type == pdfium_c.FPDF_PAGEOBJ_IMAGE:
                yield obj
    finally:
        objects.close()


def _has_image(page) -> bool:
    images = _iter_images(page)
    try:
        return next(images, None) is not None
    finally:
        images.close()


def _image_bitmap(obj, w: int, h: int) -> Image.Image:
    """Decode an embedded image at its native size, upright, with its transparency mask applied."""
    matrix = obj.get_matrix()
    try:
        obj.set_matrix(pdfium.PdfMatrix(w, 0, 0, h, 0, 0))  # temporarily: one image pixel per device pixel
        bitmap = obj.get_bitmap(render=True)
    except Exception:
        bitmap = obj.get_bitmap(render=False)  # raw decode as a fallback (no mask)
    finally:
        obj.set_matrix(matrix)
    try:
        img = bitmap.to_pil().copy()  # own the pixels before the bitmap goes away
    finally:
        # This bitmap was allocated by PDFium ("foreign"); pypdfium2 frees it through its finalizer. Dropping the
        # last reference runs that finalizer here and now (CPython reference counting), i.e. still inside _LOCK.
        del bitmap
    if img.mode == "RGBA":
        if img.getchannel("A").getextrema() == (255, 255):
            img = img.convert("RGB")  # fully opaque: drop the useless alpha channel
    elif img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    return img


def _extract_figures(page, page_number: int, out_dir: Path, budget: int, max_pixels: int) -> list[dict]:
    """Embedded images >= MIN_FIGURE_PX on both sides, re-encoded as PNG. An image placed several times on the same
    page is saved once (like PyMuPDF's per-page image list); images above the pixel limit are skipped. Work is
    bounded: at most MAX_IMAGE_CANDIDATES_PER_PAGE figure-sized placements are examined and at most
    MAX_HASH_BYTES_PER_PAGE raw bytes are read for duplicate detection (sizes are checked before reading)."""
    figures, seen = [], set()
    candidates = hashed = 0
    images = _iter_images(page)
    try:
        for obj in images:
            if len(figures) >= budget:
                break
            try:
                w, h = obj.get_px_size()
                if w < MIN_FIGURE_PX or h < MIN_FIGURE_PX:
                    continue
                if w * h > max_pixels:
                    log.info("skipping a %dx%d image on page %d (over the pixel limit)", w, h, page_number)
                    continue
                candidates += 1
                if candidates > MAX_IMAGE_CANDIDATES_PER_PAGE:
                    log.info("page %d has more than %d figure-sized images; skipping the rest",
                             page_number, MAX_IMAGE_CANDIDATES_PER_PAGE)
                    break
                n_bytes = pdfium_c.FPDFImageObj_GetImageDataRaw(obj, None, 0)  # size only, nothing copied
                if hashed + n_bytes > MAX_HASH_BYTES_PER_PAGE:
                    log.info("page %d: image data budget reached; skipping the remaining images", page_number)
                    break
                hashed += n_bytes
                key = (w, h, hashlib.sha256(obj.get_data(decode_simple=False)).hexdigest()) if n_bytes else None
                if key is not None:
                    if key in seen:
                        continue
                    seen.add(key)
                img = _image_bitmap(obj, w, h)
                name = f"{uuid.uuid4().hex}.png"
                img.save(out_dir / name, format="PNG")  # re-encoded; original bytes are never served
                figures.append({"page_number": page_number, "filename": name, "width": img.width,
                                "height": img.height})
            except Exception as exc:
                log.debug("skip image on page %d: %s", page_number, exc.__class__.__name__)
    finally:
        images.close()
    return figures


def _render(page, dpi: int, max_pixels: int) -> Image.Image:
    """Render a page; pages that would exceed max_pixels are rendered at a proportionally lower resolution."""
    w, h = page.get_size()
    scale = dpi / 72
    pixels = (w * scale) * (h * scale)
    if pixels > max_pixels:
        scale *= math.sqrt(max_pixels / pixels) * 0.99
        log.info("page is very large; rendering at %.0f dpi instead of %d dpi", scale * 72, dpi)
    bitmap = page.render(scale=scale)
    try:
        return bitmap.to_pil().copy()
    finally:
        bitmap.close()


def render_preview(pdf_path: Path, page_number: int, out: Path, settings: Settings) -> Path:
    """Render and cache a page preview. Safe when several requests ask for the same uncached page at once."""
    with _LOCK:
        if out.exists():  # another request rendered this page while we were waiting for the lock
            return out
        doc = pdfium.PdfDocument(str(pdf_path))
        try:
            if not 1 <= page_number <= len(doc):
                raise IndexError("page out of range")
            page = doc[page_number - 1]
            try:
                img = _render(page, PREVIEW_DPI, settings.max_preview_pixels)
            finally:
                page.close()
        finally:
            doc.close()
    tmp = out.with_name(f"{out.stem}.{uuid.uuid4().hex}.tmp")
    try:
        img.save(tmp, format="PNG")
        try:
            os.replace(tmp, out)  # atomic: a concurrent request never sees a half-written file
        except PermissionError:
            # Windows refuses to replace a file that another request is serving right now. That file is the same
            # page rendered the same way, so keep it.
            if not out.exists():
                raise
    finally:
        try:
            tmp.unlink(missing_ok=True)  # already gone after a successful replace
        except OSError:
            log.info("could not remove temporary preview file %s", tmp.name)
    return out


# ---------------------------------------------------------------- OCR (optional)

def tesseract_path(settings: Settings) -> str | None:
    """The configured tesseract executable, else one on PATH, else the default Windows install location."""
    if settings.tesseract_cmd:
        p = Path(settings.tesseract_cmd)
        return str(p) if p.is_file() else None
    found = shutil.which("tesseract")
    if found:
        return found
    for p in _WINDOWS_TESSERACT:
        if p.is_file():
            return str(p)
    return None


def ocr_available(settings: Settings) -> bool:
    """True when pytesseract is installed, Tesseract runs and has English language data. Never raises."""
    cmd = tesseract_path(settings)
    if not cmd:
        return False
    try:
        import pytesseract
    except ImportError:
        return False
    key = (cmd, os.environ.get("TESSDATA_PREFIX", ""))
    now = time.monotonic()
    hit = _ocr_cache.get(key)
    if hit and now - hit[0] < _OCR_CACHE_SECONDS:
        return hit[1]
    try:
        pytesseract.pytesseract.tesseract_cmd = cmd
        ok = "eng" in pytesseract.get_languages(config="")
    except Exception as exc:
        log.info("Tesseract not usable (%s)", exc.__class__.__name__)
        ok = False
    _ocr_cache[key] = (now, ok)
    return ok


def _ocr_image(img: Image.Image, settings: Settings) -> str | None:
    try:
        import pytesseract
        pytesseract.pytesseract.tesseract_cmd = tesseract_path(settings) or "tesseract"
        return sanitize_text(pytesseract.image_to_string(img, lang="eng", timeout=120))
    except Exception as exc:
        log.info("OCR failed: %s", exc.__class__.__name__)
        return None


# ---------------------------------------------------------------- whole document

def extract_document(path: Path, figures_dir: Path, settings: Settings, try_ocr: bool = True) -> ExtractResult:
    figures_dir.mkdir(parents=True, exist_ok=True)
    can_ocr = try_ocr and ocr_available(settings)
    pages, figures = [], []
    scanned, ocr_used, needs_ocr = 0, False, False
    with _LOCK:
        doc = pdfium.PdfDocument(str(path))
        page_count = len(doc)
    try:
        for i in range(page_count):
            ocr_img = None
            with _LOCK:  # per page, so previews can be served in between
                page = doc[i]
                try:
                    text, has_code = page_text(page)
                    is_scanned = len(text) < SCANNED_TEXT_THRESHOLD and _has_image(page)
                    if is_scanned:
                        if can_ocr:
                            ocr_img = _render(page, OCR_DPI, settings.max_preview_pixels)
                    else:
                        figures.extend(_extract_figures(page, i + 1, figures_dir, MAX_FIGURES_PER_DOC - len(figures),
                                                        settings.max_preview_pixels))
                finally:
                    page.close()
            if is_scanned:
                scanned += 1
                ocr_text = _ocr_image(ocr_img, settings) if ocr_img is not None else None  # outside the lock
                if ocr_text:
                    text, ocr_used = ocr_text, True
                else:
                    needs_ocr = True
            pages.append({"page_number": i + 1, "text": text, "has_code": has_code, "is_scanned": is_scanned})
    finally:
        with _LOCK:
            doc.close()
    return ExtractResult(pages, figures, page_count, scanned, ocr_used, needs_ocr)

"""Split page text into retrieval chunks. Chunks never span pages (so every chunk has an exact
page citation) and never cut through a fenced code block unless the block alone is too large."""
from __future__ import annotations

import re
from dataclasses import dataclass

DEFAULT_MAX_CHARS = 1500
DEFAULT_OVERLAP = 200

_FENCE_RE = re.compile(r"```.*?```", re.S)


@dataclass
class Chunk:
    page_number: int
    seq: int
    text: str


def _segments(text: str) -> list[tuple[str, bool]]:
    """Split text into (segment, is_code) keeping code fences intact."""
    out: list[tuple[str, bool]] = []
    pos = 0
    for m in _FENCE_RE.finditer(text):
        if m.start() > pos:
            out.append((text[pos:m.start()], False))
        out.append((m.group(0), True))
        pos = m.end()
    if pos < len(text):
        out.append((text[pos:], False))
    return out


def _split_prose(text: str, max_chars: int) -> list[str]:
    """Split prose on paragraph, then sentence, then hard boundaries."""
    pieces: list[str] = []
    for para in re.split(r"\n\s*\n", text):
        para = para.strip()
        if not para:
            continue
        if len(para) <= max_chars:
            pieces.append(para)
            continue
        for sent in re.split(r"(?<=[.!?])\s+|\n", para):
            sent = sent.strip()
            while len(sent) > max_chars:
                pieces.append(sent[:max_chars])
                sent = sent[max_chars:]
            if sent:
                pieces.append(sent)
    return pieces


def chunk_page(text: str, page_number: int, max_chars: int = DEFAULT_MAX_CHARS,
               overlap: int = DEFAULT_OVERLAP, start_seq: int = 0) -> list[Chunk]:
    units: list[str] = []
    for seg, is_code in _segments(text):
        if is_code:
            if len(seg) <= max_chars:
                units.append(seg)
            else:  # oversize code block: split on lines, re-fence each part
                body = seg.strip("`")
                lang, _, body = body.partition("\n")
                buf = ""
                for line in body.splitlines(keepends=True):
                    if len(buf) + len(line) > max_chars - 20 and buf:
                        units.append(f"```{lang}\n{buf}```")
                        buf = ""
                    buf += line[: max_chars - 20]
                if buf.strip():
                    units.append(f"```{lang}\n{buf}```")
        else:
            units.extend(_split_prose(seg, max_chars))

    chunks: list[Chunk] = []
    current = ""
    seq = start_seq
    for unit in units:
        candidate = f"{current}\n\n{unit}" if current else unit
        if len(candidate) <= max_chars:
            current = candidate
            continue
        if current:
            chunks.append(Chunk(page_number, seq, current))
            seq += 1
            # carry overlap from the tail of the previous chunk (prose only, never half a code fence)
            tail = current[-overlap:] if overlap and "```" not in current[-overlap:] else ""
            tail = tail[tail.find(" ") + 1:] if " " in tail else tail
            current = f"{tail}\n\n{unit}" if tail and len(tail) + len(unit) + 2 <= max_chars else unit
        else:
            current = unit
    if current.strip():
        chunks.append(Chunk(page_number, seq, current))
    return chunks


def chunk_pages(pages: list[tuple[int, str]], **kw) -> list[Chunk]:
    out: list[Chunk] = []
    for page_number, text in pages:
        out.extend(chunk_page(text, page_number, start_seq=len(out), **kw))
    return out

"""Keyword retrieval over the FTS5 index and assembly of grounded context for the tutor."""
from __future__ import annotations

import re

from . import db

STOPWORDS = set("""a an and are as at be but by can do does for from how i if in into is it its me my of on or
so that the their then there these this to was what when where which who why will with you your about
explain tell show give please lecture slide page""".split())


def fts_query(text: str) -> str | None:
    words = [w.lower() for w in re.findall(r"[A-Za-z0-9_]{2,}", text)]
    terms = [w for w in dict.fromkeys(words) if w not in STOPWORDS][:16]
    if not terms:
        return None
    return " OR ".join(f'"{t}"' for t in terms)  # quoted: no FTS syntax injection


def lecture_label(lec: dict) -> str:
    return f"Lecture {lec['number']}: {lec['title']}" if lec.get("number") is not None else lec["title"]


def search_chunks(conn, query: str, scope_type: str = "library", scope_id: int | None = None,
                  tag: str | None = None, limit: int = 8) -> list[dict]:
    q = fts_query(query)
    if not q:
        return []
    sql = ("SELECT c.id, c.text, c.page_number, c.document_id, c.lecture_id, l.title lecture_title, l.number "
           "lecture_number, l.course_id, co.name course_name, bm25(chunks_fts) score, "
           "snippet(chunks_fts, 0, '[[', ']]', ' … ', 18) snippet "
           "FROM chunks_fts JOIN chunks c ON c.id = chunks_fts.rowid "
           "JOIN lectures l ON l.id = c.lecture_id JOIN courses co ON co.id = l.course_id "
           "WHERE chunks_fts MATCH ?")
    params: list = [q]
    if scope_type == "lecture":
        sql += " AND c.lecture_id = ?"
        params.append(scope_id)
    elif scope_type == "course":
        sql += " AND l.course_id = ?"
        params.append(scope_id)
    if tag:
        sql += " AND c.lecture_id IN (SELECT lecture_id FROM lecture_tags WHERE tag = ?)"
        params.append(tag)
    sql += " ORDER BY score LIMIT ?"
    params.append(limit)
    return db.rows(conn.execute(sql, params))


def lecture_pages(conn, lecture_id: int) -> list[dict]:
    return db.rows(conn.execute(
        "SELECT p.page_number, p.text, d.id document_id, d.original_name FROM pages p "
        "JOIN documents d ON d.id = p.document_id WHERE d.lecture_id = ? AND d.status IN ('ready','needs_ocr') "
        "ORDER BY d.id, p.page_number", (lecture_id,)))


def format_full_lecture(lec: dict, pages: list[dict]) -> str:
    label = lecture_label(lec)
    multi_doc = len({p["document_id"] for p in pages}) > 1
    parts = [f'<lecture title="{label}">']
    for p in pages:
        if not p["text"].strip():
            continue
        src = f' file="{p["original_name"]}"' if multi_doc else ""
        parts.append(f'<page lecture="{label}" page="{p["page_number"]}"{src}>\n{p["text"]}\n</page>')
    parts.append("</lecture>")
    return "\n".join(parts)


def format_chunks(chunks: list[dict]) -> str:
    parts = []
    for c in chunks:
        label = lecture_label({"number": c["lecture_number"], "title": c["lecture_title"]})
        parts.append(f'<excerpt lecture="{label}" course="{c["course_name"]}" page="{c["page_number"]}">\n'
                     f'{c["text"]}\n</excerpt>')
    return "\n".join(parts)


def estimate_tokens(text: str) -> int:
    return len(text) // 4 + 1

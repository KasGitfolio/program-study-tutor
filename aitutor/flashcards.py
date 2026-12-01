"""Flashcard service: decks, card queries, duplicate-safe create/accept, reject, and generation."""
from __future__ import annotations

from . import db
from .cards import CARD_TYPES, find_duplicate, norm_key

CARD_SELECT = ("SELECT k.*, l.title lecture_title, l.number lecture_number, l.course_id, c.name course_name "
               "FROM cards k JOIN lectures l ON l.id=k.lecture_id JOIN courses c ON c.id=l.course_id")


def deck_filter(lecture_id=None, course_id=None, tag=None) -> tuple[str, list]:
    sql, params = "1=1", []
    if lecture_id:
        sql += " AND k.lecture_id=?"
        params.append(lecture_id)
    if course_id:
        sql += " AND l.course_id=?"
        params.append(course_id)
    if tag:
        sql += " AND k.lecture_id IN (SELECT lecture_id FROM lecture_tags WHERE tag=?)"
        params.append(tag)
    return sql, params


def list_decks(conn, q: str | None = None, course_id: int | None = None) -> list[dict]:
    """One deck per lecture (decks without cards included so they can be filled), with card counts."""
    now = db.now_iso()
    sql = (
        "SELECT l.id lecture_id, l.title, l.number, l.course_id, c.name course_name, l.last_studied_at, "
        "(SELECT GROUP_CONCAT(tag, ',') FROM lecture_tags t WHERE t.lecture_id=l.id) tags, "
        "COALESCE(SUM(k.status='active'), 0) total, "
        "COALESCE(SUM(k.status='active' AND k.due_at <= ?), 0) due, "
        "COALESCE(SUM(k.status='active' AND k.last_reviewed_at IS NULL), 0) new, "
        "COALESCE(SUM(k.status='draft'), 0) drafts, "
        "MAX(k.last_reviewed_at) last_reviewed_at, "
        "(SELECT COUNT(*) FROM documents d WHERE d.lecture_id=l.id AND d.status IN ('ready','needs_ocr')) ready_docs "
        "FROM lectures l JOIN courses c ON c.id=l.course_id LEFT JOIN cards k ON k.lecture_id=l.id WHERE 1=1")
    params: list = [now]
    if course_id:
        sql += " AND l.course_id=?"
        params.append(course_id)
    if q:
        sql += (" AND (l.title LIKE ? OR c.name LIKE ? OR l.id IN (SELECT lecture_id FROM lecture_tags WHERE tag LIKE ?)"
                " OR l.id IN (SELECT lecture_id FROM cards WHERE front LIKE ? OR back LIKE ?))")
        params += [f"%{q}%"] * 5
    sql += " GROUP BY l.id ORDER BY c.name COLLATE NOCASE, COALESCE(l.number, 1e9), l.title COLLATE NOCASE"
    decks = db.rows(conn.execute(sql, params))
    for d in decks:
        d["tags"] = [t for t in (d["tags"] or "").split(",") if t]
    return decks


def list_cards(conn, lecture_id=None, course_id=None, tag=None, status=None, state=None, q=None) -> list[dict]:
    """state: new (never reviewed) | due | learning (reviewed, not due) — applies to active cards."""
    sql, params = deck_filter(lecture_id, course_id, tag)
    if status:
        sql += " AND k.status=?"
        params.append(status)
    if state == "new":
        sql += " AND k.status='active' AND k.last_reviewed_at IS NULL"
    elif state == "due":
        sql += " AND k.status='active' AND k.due_at <= ?"
        params.append(db.now_iso())
    elif state == "learning":
        sql += " AND k.status='active' AND k.last_reviewed_at IS NOT NULL AND k.due_at > ?"
        params.append(db.now_iso())
    if q:
        sql += " AND (k.front LIKE ? OR k.back LIKE ? OR k.topic LIKE ?)"
        params += [f"%{q}%"] * 3
    return db.rows(conn.execute(f"{CARD_SELECT} WHERE {sql} ORDER BY k.status DESC, k.id", params))


def get_card(conn, card_id: int) -> dict | None:
    return db.row(conn.execute(f"{CARD_SELECT} WHERE k.id=?", (card_id,)))


def existing_keys(conn, lecture_id: int, statuses=("active",), exclude_id: int | None = None) -> list[tuple[int, str]]:
    marks = ",".join("?" * len(statuses))
    rows = conn.execute(f"SELECT id, norm_key, front FROM cards WHERE lecture_id=? AND status IN ({marks})",
                        (lecture_id, *statuses)).fetchall()
    return [(r[0], r[1] or norm_key(r[2])) for r in rows if r[0] != exclude_id]


def rejected_keys(conn, lecture_id: int) -> list[tuple[int, str]]:
    return [(r[0], r[1]) for r in conn.execute(
        "SELECT id, norm_key FROM card_rejections WHERE lecture_id=?", (lecture_id,)).fetchall()]


def find_card_duplicate(conn, lecture_id: int, front: str, exclude_id: int | None = None,
                        statuses=("active", "draft")) -> dict | None:
    dup = find_duplicate(norm_key(front), existing_keys(conn, lecture_id, statuses, exclude_id))
    return get_card(conn, dup) if dup else None


def insert_card(conn, lecture_id: int, front: str, back: str, *, status: str, origin: str,
                source_page=None, document_id=None, card_type=None, topic=None) -> int:
    now = db.now_iso()
    cur = conn.execute(
        "INSERT INTO cards(lecture_id, document_id, front, back, source_page, status, origin, card_type, topic, "
        "norm_key, due_at, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (lecture_id, document_id, front, back, source_page, status, origin, card_type, topic, norm_key(front),
         now if status == "active" else None, now, now))
    return cur.lastrowid


def update_card_text(conn, card_id: int, fields: dict) -> None:
    """Edit content only. Scheduling fields (ease, interval, due, repetitions) and review history are untouched."""
    sets, params = [], []
    for key in ("front", "back", "source_page", "topic"):
        if key in fields:
            sets.append(f"{key}=?")
            params.append(fields[key].strip() if isinstance(fields[key], str) else fields[key])
    if "front" in fields:
        sets.append("norm_key=?")
        params.append(norm_key(fields["front"]))
    if not sets:
        return
    sets.append("updated_at=?")
    params += [db.now_iso(), card_id]
    conn.execute(f"UPDATE cards SET {', '.join(sets)} WHERE id=?", params)


def accept_drafts(conn, ids: list[int], allow_duplicates: bool = False) -> dict:
    """Activate drafts. Drafts that duplicate an active card (or another draft accepted in the same batch)
    are skipped unless allow_duplicates is set."""
    accepted, skipped = [], []
    now = db.now_iso()
    known: dict[int, list[tuple[int, str]]] = {}
    for cid in dict.fromkeys(ids):
        c = db.row(conn.execute("SELECT id, lecture_id, front, norm_key FROM cards WHERE id=? AND status='draft'", (cid,)))
        if not c:
            continue
        keys = known.setdefault(c["lecture_id"], existing_keys(conn, c["lecture_id"], ("active",)))
        key = c["norm_key"] or norm_key(c["front"])
        dup = None if allow_duplicates else find_duplicate(key, keys)
        if dup:
            skipped.append({"id": cid, "duplicate_of": dup})
            continue
        conn.execute("UPDATE cards SET status='active', due_at=?, updated_at=? WHERE id=?", (now, now, cid))
        keys.append((cid, key))
        accepted.append(cid)
    conn.commit()
    return {"accepted": accepted, "skipped": skipped}


def reject_drafts(conn, ids: list[int]) -> int:
    """Delete drafts and remember their questions so they are not suggested again for that lecture."""
    n = 0
    for cid in dict.fromkeys(ids):
        c = db.row(conn.execute("SELECT id, lecture_id, front, norm_key FROM cards WHERE id=? AND status='draft'", (cid,)))
        if not c:
            continue
        conn.execute("INSERT INTO card_rejections(lecture_id, front, norm_key, created_at) VALUES (?,?,?,?)",
                     (c["lecture_id"], c["front"][:500], c["norm_key"] or norm_key(c["front"]), db.now_iso()))
        conn.execute("DELETE FROM cards WHERE id=?", (cid,))
        n += 1
    conn.commit()
    return n


def drafts_with_duplicates(conn, lecture_id: int | None = None) -> list[dict]:
    """Drafts annotated with duplicate_of (an active card they repeat) for the review-before-saving screen."""
    drafts = list_cards(conn, lecture_id=lecture_id, status="draft")
    cache: dict[int, list[tuple[int, str]]] = {}
    for d in drafts:
        keys = cache.setdefault(d["lecture_id"], existing_keys(conn, d["lecture_id"], ("active",)))
        dup = find_duplicate(d["norm_key"] or norm_key(d["front"]), keys)
        d["duplicate_of"] = get_card(conn, dup) if dup else None
    return drafts


# ---------------------------------------------------------------- generation

GEN_MAX_COUNT = 40
_SETTING_DEFAULTS = {"cards_auto_generate": "0", "cards_auto_count": "10", "cards_auto_difficulty": "intermediate"}


class NothingToGenerate(ValueError):
    pass


def select_pages(conn, lecture_id: int, *, document_id=None, page_from=None, page_to=None,
                 topics: list[str] | None = None) -> list[dict]:
    """Pick only the pages a generation needs: one document, a page range, or pages matching the topics."""
    from .retrieval import lecture_pages, search_chunks

    pages = lecture_pages(conn, lecture_id)
    if document_id:
        pages = [p for p in pages if p["document_id"] == document_id]
    if page_from or page_to:
        lo, hi = page_from or 1, page_to or 10_000
        pages = [p for p in pages if lo <= p["page_number"] <= hi]
    if topics and pages:
        hits = search_chunks(conn, " ".join(topics), "lecture", lecture_id, limit=25)
        wanted = {(h["document_id"], h["page_number"]) for h in hits}
        matched = [p for p in pages if (p["document_id"], p["page_number"]) in wanted]
        if matched:  # no keyword match -> fall back to the selected pages and let the model filter by topic
            pages = matched
    return pages


def generate(conn, settings, llm, lecture: dict, *, count: int = 12, difficulty: str = "intermediate",
             topics: list[str] | None = None, page_from: int | None = None, page_to: int | None = None,
             document_id: int | None = None, session_id: str | None = None, purpose: str = "flashcards") -> dict:
    """Ask the model for cards from the selected pages of ONE lecture and save the new ones as drafts."""
    from . import tutor, usage

    topics = [t.strip() for t in (topics or []) if t.strip()]
    count = max(1, min(GEN_MAX_COUNT, count))
    pages = select_pages(conn, lecture["id"], document_id=document_id, page_from=page_from, page_to=page_to,
                         topics=topics)
    material, truncated, used = tutor.pages_material(lecture, pages, settings.cardgen_max_tokens)
    if not used:
        raise NothingToGenerate("There is no processed lecture text for that selection. Upload a PDF, wait for it "
                                "to finish processing, or widen the page range.")
    usage.check_budget(conn, settings, session_id)

    existing = conn.execute("SELECT front FROM cards WHERE lecture_id=? AND status IN ('active','draft') "
                            "ORDER BY id DESC", (lecture["id"],)).fetchall()
    existing += conn.execute("SELECT front FROM card_rejections WHERE lecture_id=? ORDER BY id DESC",
                             (lecture["id"],)).fetchall()
    system, messages = tutor.generation_request(material, count, difficulty, topics, [r[0] for r in existing])
    data, u = llm.complete_json(system, messages, tutor.CARD_SCHEMA)
    info = usage.record(conn, settings, u, purpose, session_id)

    # Re-read keys now (another generation may have finished meanwhile) and drop near-duplicates.
    known = existing_keys(conn, lecture["id"], ("active", "draft")) + rejected_keys(conn, lecture["id"])
    valid_pages = {p["page_number"]: p["document_id"] for p in used}
    ids, skipped = [], 0
    for c in (data.get("cards") or [])[:count]:
        front, back = str(c.get("front", "")).strip()[:4000], str(c.get("back", "")).strip()[:8000]
        if not front or not back:
            continue
        key = norm_key(front)
        if find_duplicate(key, known):
            skipped += 1
            continue
        page = c.get("source_page") if isinstance(c.get("source_page"), int) else None
        if page not in valid_pages:
            page = None  # never show a citation to a page that wasn't in the material
        ctype = c.get("card_type") if c.get("card_type") in CARD_TYPES else None
        topic = str(c.get("topic") or "").strip()[:120] or None
        cid = insert_card(conn, lecture["id"], front, back, status="draft", origin="generated", source_page=page,
                          document_id=valid_pages.get(page, document_id or (used[0]["document_id"] if used else None)),
                          card_type=ctype, topic=topic)
        known.append((cid, key))
        ids.append(cid)
    conn.commit()
    drafts = [get_card(conn, i) for i in ids]
    return {"drafts": drafts, "skipped_duplicates": skipped, "usage": info, "truncated": truncated,
            "pages_used": len(used)}


def get_settings(conn) -> dict:
    vals = {r[0]: r[1] for r in conn.execute("SELECT key, value FROM settings WHERE key LIKE 'cards_%'")}
    merged = {**_SETTING_DEFAULTS, **vals}
    return {"auto_generate": merged["cards_auto_generate"] == "1",
            "auto_count": int(merged["cards_auto_count"]),
            "auto_difficulty": merged["cards_auto_difficulty"]}


def save_settings(conn, auto_generate=None, auto_count=None, auto_difficulty=None) -> dict:
    updates = {"cards_auto_generate": None if auto_generate is None else ("1" if auto_generate else "0"),
               "cards_auto_count": None if auto_count is None else str(max(1, min(GEN_MAX_COUNT, auto_count))),
               "cards_auto_difficulty": auto_difficulty}
    for key, val in updates.items():
        if val is not None:
            conn.execute("INSERT INTO settings(key, value) VALUES (?, ?) "
                         "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, val))
    conn.commit()
    return get_settings(conn)


def auto_generate_for_document(conn, settings, llm, document_id: int) -> None:
    """Run the one-time automatic generation for a newly uploaded document (autogen_status='pending').
    Re-processing never resets the status, so cards are not generated twice."""
    from .llm import LLMError

    doc = db.row(conn.execute("SELECT * FROM documents WHERE id=?", (document_id,)))
    if not doc or doc["autogen_status"] != "pending" or doc["status"] not in ("ready", "needs_ocr"):
        return
    claimed = conn.execute("UPDATE documents SET autogen_status='running' WHERE id=? AND autogen_status='pending'",
                           (document_id,)).rowcount
    conn.commit()
    if not claimed:
        return
    cfg = get_settings(conn)
    lec = db.row(conn.execute("SELECT * FROM lectures WHERE id=?", (doc["lecture_id"],)))
    status, error = "done", None
    try:
        generate(conn, settings, llm, lec, count=cfg["auto_count"], difficulty=cfg["auto_difficulty"],
                 document_id=document_id, purpose="flashcards-auto")
    except NothingToGenerate:
        status, error = "skipped", "No text to make cards from."
    except LLMError as exc:
        status, error = "failed", str(exc)
    except Exception as exc:  # never lose a failure silently
        status, error = "failed", f"Unexpected error: {exc.__class__.__name__}"
    conn.execute("UPDATE documents SET autogen_status=?, autogen_error=?, autogen_at=? WHERE id=?",
                 (status, error, db.now_iso(), document_id))
    conn.commit()


def summary(conn) -> dict:
    now = db.now_iso()
    r = db.row(conn.execute(
        "SELECT COALESCE(SUM(status='active'),0) total, COALESCE(SUM(status='active' AND due_at <= ?),0) due, "
        "COALESCE(SUM(status='active' AND last_reviewed_at IS NULL),0) new, COALESCE(SUM(status='draft'),0) drafts, "
        "COUNT(DISTINCT CASE WHEN status='active' THEN lecture_id END) decks FROM cards", (now,)))
    return r

"""SQLite storage (local-first). One connection per request/thread."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS courses (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS lectures (
    id INTEGER PRIMARY KEY,
    course_id INTEGER NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    number INTEGER,
    created_at TEXT NOT NULL,
    last_studied_at TEXT,
    recap_reviewed_at TEXT
);

CREATE TABLE IF NOT EXISTS lecture_tags (
    lecture_id INTEGER NOT NULL REFERENCES lectures(id) ON DELETE CASCADE,
    tag TEXT NOT NULL,
    PRIMARY KEY (lecture_id, tag)
);

CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY,
    lecture_id INTEGER NOT NULL REFERENCES lectures(id) ON DELETE CASCADE,
    original_name TEXT NOT NULL,
    stored_name TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    page_count INTEGER,
    status TEXT NOT NULL DEFAULT 'queued',   -- queued | processing | ready | needs_ocr | failed
    error TEXT,
    ocr_used INTEGER NOT NULL DEFAULT 0,
    scanned_pages INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    processed_at TEXT
);

CREATE TABLE IF NOT EXISTS pages (
    id INTEGER PRIMARY KEY,
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page_number INTEGER NOT NULL,
    text TEXT NOT NULL,
    has_code INTEGER NOT NULL DEFAULT 0,
    is_scanned INTEGER NOT NULL DEFAULT 0,
    UNIQUE (document_id, page_number)
);

CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY,
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    lecture_id INTEGER NOT NULL REFERENCES lectures(id) ON DELETE CASCADE,
    page_number INTEGER NOT NULL,
    seq INTEGER NOT NULL,
    text TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chunks_lecture ON chunks(lecture_id);

CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
    text, content='chunks', content_rowid='id', tokenize='porter unicode61'
);
CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
    INSERT INTO chunks_fts(rowid, text) VALUES (new.id, new.text);
END;
CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
    INSERT INTO chunks_fts(chunks_fts, rowid, text) VALUES ('delete', old.id, old.text);
END;

CREATE TABLE IF NOT EXISTS figures (
    id INTEGER PRIMARY KEY,
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page_number INTEGER NOT NULL,
    filename TEXT NOT NULL,
    width INTEGER, height INTEGER
);

CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY,
    scope_type TEXT NOT NULL,          -- lecture | course | library
    scope_id INTEGER,                  -- NULL for library
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY,
    conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role TEXT NOT NULL,                -- user | assistant
    content TEXT NOT NULL,
    mode TEXT, depth TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cards (
    id INTEGER PRIMARY KEY,
    lecture_id INTEGER NOT NULL REFERENCES lectures(id) ON DELETE CASCADE,
    document_id INTEGER REFERENCES documents(id) ON DELETE CASCADE,
    front TEXT NOT NULL,
    back TEXT NOT NULL,
    source_page INTEGER,
    status TEXT NOT NULL DEFAULT 'active',   -- draft | active
    origin TEXT NOT NULL DEFAULT 'manual',   -- manual | generated
    ease REAL NOT NULL DEFAULT 2.5,
    interval_days REAL NOT NULL DEFAULT 0,
    repetitions INTEGER NOT NULL DEFAULT 0,
    lapses INTEGER NOT NULL DEFAULT 0,
    due_at TEXT,
    last_reviewed_at TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cards_due ON cards(status, due_at);

CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY,
    card_id INTEGER NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
    rating TEXT NOT NULL,              -- again | hard | good | easy
    reviewed_at TEXT NOT NULL,
    duration_ms INTEGER NOT NULL DEFAULT 0,
    prev_interval REAL, new_interval REAL,
    extra_practice INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS recaps (
    id INTEGER PRIMARY KEY,
    lecture_id INTEGER NOT NULL REFERENCES lectures(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,                -- recap | further
    depth TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS usage (
    id INTEGER PRIMARY KEY,
    session_id TEXT,
    purpose TEXT NOT NULL,
    model TEXT NOT NULL,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    cache_read_tokens INTEGER NOT NULL DEFAULT 0,
    cache_write_tokens INTEGER NOT NULL DEFAULT 0,
    cost_usd REAL NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS activity (
    day TEXT PRIMARY KEY,
    seconds INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def _columns(conn, table: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def _add_column(conn, table: str, column: str, decl: str) -> None:
    if column not in _columns(conn, table):
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")


def _migrate_v1(conn) -> None:
    """Flashcard upgrade: card types/topics, duplicate keys, rejected-draft memory, auto-generation state."""
    from .cards import norm_key  # local import: cards.py has no db dependency

    _add_column(conn, "cards", "card_type", "TEXT")
    _add_column(conn, "cards", "topic", "TEXT")
    _add_column(conn, "cards", "norm_key", "TEXT")
    _add_column(conn, "cards", "updated_at", "TEXT")
    _add_column(conn, "documents", "autogen_status", "TEXT")   # NULL | pending | running | done | failed | skipped
    _add_column(conn, "documents", "autogen_at", "TEXT")
    _add_column(conn, "documents", "autogen_error", "TEXT")
    conn.execute("""CREATE TABLE IF NOT EXISTS card_rejections (
        id INTEGER PRIMARY KEY,
        lecture_id INTEGER NOT NULL REFERENCES lectures(id) ON DELETE CASCADE,
        front TEXT NOT NULL,
        norm_key TEXT NOT NULL,
        created_at TEXT NOT NULL)""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_cards_lecture_status ON cards(lecture_id, status)")
    for cid, front in conn.execute("SELECT id, front FROM cards WHERE norm_key IS NULL").fetchall():
        conn.execute("UPDATE cards SET norm_key=? WHERE id=?", (norm_key(front), cid))


MIGRATIONS = [_migrate_v1]  # index i upgrades user_version i -> i+1. Additive only: never drop or rewrite data.
SCHEMA_VERSION = len(MIGRATIONS)


def backup_db(db_path: Path, label: str) -> Path:
    backup_dir = db_path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = backup_dir / f"{db_path.stem}-{label}-{stamp}.db"
    src = sqlite3.connect(db_path)
    try:
        with sqlite3.connect(dest) as dst:
            src.backup(dst)
    finally:
        src.close()
    return dest


def init_db(db_path: Path) -> None:
    existed = db_path.exists()
    conn = connect(db_path)
    try:
        had_tables = existed and conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='courses'").fetchone() is not None
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if had_tables and version < SCHEMA_VERSION:
            conn.close()
            backup_db(db_path, f"pre-v{SCHEMA_VERSION}")  # safety copy before upgrading an existing database
            conn = connect(db_path)
        conn.executescript(SCHEMA)
        for i in range(version, SCHEMA_VERSION):
            MIGRATIONS[i](conn)
            conn.execute(f"PRAGMA user_version = {i + 1}")
            conn.commit()
        conn.commit()
    finally:
        conn.close()


def rows(cur) -> list[dict]:
    return [dict(r) for r in cur.fetchall()]


def row(cur) -> dict | None:
    r = cur.fetchone()
    return dict(r) if r else None

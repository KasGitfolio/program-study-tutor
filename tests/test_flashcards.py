"""Flashcard management: migration safety, decks, duplicates, accept/reject, edits keep history."""
import sqlite3

import pytest
from fastapi.testclient import TestClient

from aitutor import db
from aitutor.app import create_app
from aitutor.cards import is_duplicate, norm_key
from aitutor.config import Settings

from .fakes import BASE_URL, FakeLLM


# ---------------------------------------------------------------- pure helpers

def test_norm_key_ignores_filler_case_and_punctuation():
    assert norm_key("What is a *unit test*?") == norm_key("unit tests")
    assert norm_key("Explain the Observer pattern.") == "observer pattern"


@pytest.mark.parametrize("a,b,dup", [
    ("What is a unit test?", "Define unit test.", True),
    ("What is the difference between a stub and a mock?", "Difference between stubs and mocks?", True),
    ("What does the Observer pattern decouple?", "What does the Strategy pattern encapsulate?", False),
    ("What is TCP?", "What is UDP?", False),
    ("What does the Strategy pattern encapsulate?", "What does the Strategy pattern encapsulate behind one interface?", True),
    ("What is TCP?", "What is the TCP three-way handshake?", False),
    ("Big-O of binary search on a sorted array", "Big-O of linear search on a sorted array", False),
])
def test_is_duplicate(a, b, dup):
    assert is_duplicate(norm_key(a), norm_key(b)) is dup


# ---------------------------------------------------------------- migration

def test_migration_preserves_data_and_backs_up(tmp_path):
    path = tmp_path / "aitutor.db"
    conn = sqlite3.connect(path)
    conn.executescript(db.SCHEMA)  # a v0 database as created by the first release
    conn.execute("INSERT INTO courses(id, name, created_at) VALUES (1, 'SE', 'x')")
    conn.execute("INSERT INTO lectures(id, course_id, title, created_at) VALUES (1, 1, 'Testing', 'x')")
    conn.execute("INSERT INTO cards(id, lecture_id, front, back, created_at, ease, interval_days, repetitions, due_at) "
                 "VALUES (1, 1, 'What is a mock?', 'A fake dependency', 'x', 2.36, 6, 2, '2030-01-01T00:00:00+00:00')")
    conn.execute("INSERT INTO reviews(card_id, rating, reviewed_at) VALUES (1, 'good', 'x')")
    conn.commit()
    conn.close()

    db.init_db(path)
    backups = list((tmp_path / "backups").iterdir())
    assert len(backups) == 1 and backups[0].name.startswith("aitutor-pre-v1-")

    conn = db.connect(path)
    card = db.row(conn.execute("SELECT * FROM cards WHERE id=1"))
    assert card["norm_key"] == "mock" and card["ease"] == 2.36 and card["interval_days"] == 6
    assert conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] == 1
    assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION
    conn.close()

    db.init_db(path)  # idempotent, no second backup
    assert len(list((tmp_path / "backups").iterdir())) == 1


def test_fresh_database_needs_no_backup(tmp_path):
    db.init_db(tmp_path / "new.db")
    assert not (tmp_path / "backups").exists()


# ---------------------------------------------------------------- API

@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(data_dir=tmp_path / "data"), FakeLLM())
    with TestClient(app, base_url=BASE_URL) as c:
        yield c


def make_lecture(client, title="Testing", course="SE 101"):
    course = client.post("/api/courses", json={"name": course}).json()
    return client.post("/api/lectures", json={"course_id": course["id"], "title": title, "number": 1}).json()


def add_card(client, lecture_id, front, back="answer", **kw):
    return client.post("/api/cards", json={"lecture_id": lecture_id, "front": front, "back": back, **kw})


def test_manual_duplicate_is_rejected_unless_allowed(client):
    lec = make_lecture(client)
    assert add_card(client, lec["id"], "What is a unit test?").status_code == 201
    r = add_card(client, lec["id"], "Define unit tests")
    assert r.status_code == 409 and r.json()["duplicate_of"]["front"] == "What is a unit test?"
    assert add_card(client, lec["id"], "Define unit tests", allow_duplicate=True).status_code == 201
    # same question in a different lecture is fine
    other = make_lecture(client, "Other", "Other course")
    assert add_card(client, other["id"], "What is a unit test?").status_code == 201


def _insert_drafts(client, lecture_id, fronts):
    """Insert drafts directly (generation itself is covered elsewhere)."""
    from aitutor import flashcards
    conn = db.connect(client.app.state.settings.db_path)
    ids = [flashcards.insert_card(conn, lecture_id, f, "back", status="draft", origin="generated") for f in fronts]
    conn.commit()
    conn.close()
    return ids


def test_accept_skips_duplicates_and_reject_is_remembered(client):
    lec = make_lecture(client)
    add_card(client, lec["id"], "What is a unit test?")
    ids = _insert_drafts(client, lec["id"], ["Define unit tests", "What is a mock object?", "What is a stub?",
                                             "Define mock objects."])
    drafts = client.get("/api/drafts", params={"lecture_id": lec["id"]}).json()
    assert drafts[0]["duplicate_of"]["front"] == "What is a unit test?"
    assert drafts[1]["duplicate_of"] is None

    r = client.post("/api/cards/accept", json={"ids": [ids[0], ids[1], ids[3]]}).json()
    assert r["accepted"] == [ids[1]]
    assert {s["id"] for s in r["skipped"]} == {ids[0], ids[3]}  # ids[3] duplicates ids[1] accepted in same batch

    assert client.post("/api/cards/reject", json={"ids": [ids[2], ids[1]]}).json() == {"rejected": 1}  # only drafts
    cards = client.get("/api/cards", params={"lecture_id": lec["id"]}).json()
    assert ids[2] not in [c["id"] for c in cards]
    conn = db.connect(client.app.state.settings.db_path)
    assert conn.execute("SELECT norm_key FROM card_rejections").fetchone()[0] == "stub"
    conn.close()


def test_edit_keeps_schedule_and_review_history(client):
    lec = make_lecture(client)
    card = add_card(client, lec["id"], "What is a mock?").json()
    client.post(f"/api/review/{card['id']}", json={"rating": "good"})
    before = client.get("/api/cards", params={"lecture_id": lec["id"]}).json()[0]
    after = client.patch(f"/api/cards/{card['id']}", json={"front": "What does a mock replace?", "back": "A dependency"}).json()
    for k in ("ease", "interval_days", "repetitions", "lapses", "due_at", "last_reviewed_at"):
        assert after[k] == before[k]
    assert after["norm_key"] == "mock replace" and after["updated_at"]
    dash = client.get("/api/dashboard").json()
    assert dash["reviews_today"] == 1


def test_decks_and_card_filters(client):
    lec = make_lecture(client)
    empty = make_lecture(client, "Empty lecture", "Course B")
    c1 = add_card(client, lec["id"], "What is a mock?").json()
    add_card(client, lec["id"], "What is a stub?", topic="Test doubles")
    _insert_drafts(client, lec["id"], ["What is a spy?"])
    client.post(f"/api/review/{c1['id']}", json={"rating": "good"})

    body = client.get("/api/decks").json()
    decks = {d["lecture_id"]: d for d in body["decks"]}
    d = decks[lec["id"]]
    assert (d["total"], d["due"], d["new"], d["drafts"]) == (2, 1, 1, 1)
    assert d["course_name"] == "SE 101" and d["last_reviewed_at"]
    assert decks[empty["id"]]["total"] == 0
    assert body["summary"] == {"total": 2, "due": 1, "new": 1, "drafts": 1, "decks": 1}

    assert [x["lecture_id"] for x in client.get("/api/decks", params={"q": "stub"}).json()["decks"]] == [lec["id"]]
    assert [x["lecture_id"] for x in client.get("/api/decks", params={"q": "Course B"}).json()["decks"]] == [empty["id"]]

    q = lambda **p: [c["front"] for c in client.get("/api/cards", params={"lecture_id": lec["id"], **p}).json()]
    assert q(state="new") == ["What is a stub?"]
    assert q(state="due") == ["What is a stub?"]
    assert q(state="learning") == ["What is a mock?"]
    assert q(q="doubles") == ["What is a stub?"]
    assert q(status="draft") == ["What is a spy?"]


def test_dashboard_flashcard_summary_and_resume(client):
    lec = make_lecture(client)
    c = add_card(client, lec["id"], "What is a mock?").json()
    add_card(client, lec["id"], "What is a stub?")
    _insert_drafts(client, lec["id"], ["What is a spy?"])
    client.post(f"/api/review/{c['id']}", json={"rating": "good"})
    d = client.get("/api/dashboard").json()
    assert d["flashcards"] == {"total": 2, "due": 1, "new": 1, "drafts": 1, "decks": 1}
    assert d["recent"][0]["id"] == lec["id"] and d["recent"][0]["due"] == 1

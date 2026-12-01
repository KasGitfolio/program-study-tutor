"""Upload -> extract/index -> tutor answer, plus flashcards, review, budget and validation."""
import json
import time

import pytest
from fastapi.testclient import TestClient

from aitutor.app import create_app
from aitutor.config import Settings
from aitutor.llm import LLMError

from .fakes import BASE_URL, FakeLLM, make_pdf

LECTURE_PDF = [
    {"text": "Lecture 1: Software Testing\nWhy we test software."},
    {"text": "Unit tests verify a single unit in isolation.\nThey should be fast and deterministic."},
    {"text": "Mocks replace real dependencies such as databases.", "code":
        "def test_add():\n    assert add(2, 3) == 5\n    assert add(-1, 1) == 0"},
    {"image": True},  # scanned-looking page: image only, no text layer
]


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("AITUTOR_TESSERACT_CMD", str(tmp_path / "no-tesseract.exe"))  # force "no OCR" deterministically
    settings = Settings(data_dir=tmp_path / "data")
    llm = FakeLLM()
    app = create_app(settings, llm)
    with TestClient(app, base_url=BASE_URL) as client:
        client.headers["X-Study-Session"] = "sess-1"
        yield client, llm, settings


def wait_ready(client, doc_id, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        d = client.get(f"/api/documents/{doc_id}").json()
        if d["status"] not in ("queued", "processing"):
            return d
        time.sleep(0.1)
    raise AssertionError("document never finished processing")


def setup_lecture(client):
    course = client.post("/api/courses", json={"name": "SE 101"}).json()
    lec = client.post("/api/lectures", json={"course_id": course["id"], "title": "Testing", "number": 1,
                                             "tags": ["Testing", " testing ", "QA"]}).json()
    return course, lec


def upload(client, lecture_id, data, name="l1.pdf", ctype="application/pdf"):
    return client.post(f"/api/lectures/{lecture_id}/documents", files=[("files", (name, data, ctype))])


def read_stream(resp):
    return [json.loads(line) for line in resp.text.splitlines() if line.strip()]


def test_upload_index_and_grounded_answer(env):
    client, llm, settings = env
    course, lec = setup_lecture(client)
    assert lec["tags"] == ["qa", "testing"]

    r = upload(client, lec["id"], make_pdf(LECTURE_PDF))
    assert r.status_code == 201 and len(r.json()["accepted"]) == 1
    doc = wait_ready(client, r.json()["accepted"][0]["id"])
    assert doc["page_count"] == 4
    assert doc["status"] == "needs_ocr" and doc["scanned_pages"] == 1  # flagged, not silently skipped
    assert "stored_name" not in doc

    pages = client.get(f"/api/documents/{doc['id']}/pages").json()["pages"]
    assert pages[1]["page_number"] == 2 and "single unit" in pages[1]["text"]
    code_page = pages[2]
    assert code_page["has_code"] and "```python" in code_page["text"]
    assert "    assert add(2, 3) == 5" in code_page["text"]  # indentation reconstructed

    # keyword search returns page-level hits
    hits = client.get("/api/search", params={"q": "mocks databases"}).json()["hits"]
    assert hits and hits[0]["page_number"] == 3

    # tutor answer, lecture scope: whole lecture goes into a cached system block with page tags
    r = client.post("/api/chat/stream", json={"scope_type": "lecture", "scope_id": lec["id"],
                                              "message": "What is a unit test?", "mode": "socratic"})
    events = read_stream(r)
    assert events[0] == {"type": "start", "context": "full_lecture", "sources": []}
    text = "".join(e["text"] for e in events if e["type"] == "text")
    assert "[Lecture 1: Testing, p. 2]" in text
    done = events[-1]
    assert done["type"] == "done" and done["usage"]["cost_usd"] > 0
    system = llm.calls[-1]["system"]
    assert system[1]["cache_control"] == {"type": "ephemeral"}
    assert '<page lecture="Lecture 1: Testing" page="2">' in system[1]["text"]
    assert "Socratic" in llm.calls[-1]["messages"][-1]["content"]

    history = client.get("/api/chat", params={"scope_type": "lecture", "scope_id": lec["id"]}).json()
    assert [m["role"] for m in history] == ["user", "assistant"]

    # course scope uses retrieval with excerpts carrying page numbers
    r = client.post("/api/chat/stream", json={"scope_type": "course", "scope_id": course["id"],
                                              "message": "How do mocks replace databases?"})
    events = read_stream(r)
    assert events[0]["context"] == "retrieval" and events[0]["sources"][0]["page"] == 3
    assert 'page="3"' in llm.calls[-1]["messages"][-1]["content"]

    usage = client.get("/api/usage").json()
    assert usage["session"]["calls"] == 2 and usage["month_spend_usd"] > 0

    # page preview for citations
    img = client.get(f"/api/lectures/{lec['id']}/page-image", params={"page": 2})
    assert img.status_code == 200 and img.headers["content-type"] == "image/png"


def test_llm_failure_reported_and_not_saved(env):
    client, llm, _ = env
    _, lec = setup_lecture(client)
    llm.fail = LLMError("Rate limited by the API. Wait a moment and try again.", retryable=True)
    events = read_stream(client.post("/api/chat/stream", json={"scope_type": "lecture", "scope_id": lec["id"],
                                                               "message": "hi"}))
    assert events[-1]["type"] == "error" and events[-1]["retryable"] is True
    assert client.get("/api/chat", params={"scope_type": "lecture", "scope_id": lec["id"]}).json() == []


def test_budget_cap_blocks_calls(env):
    client, _, _ = env
    _, lec = setup_lecture(client)
    client.put("/api/usage/budgets", json={"session_budget_usd": 0.000001})
    upload(client, lec["id"], make_pdf(LECTURE_PDF[:2]))
    client.post("/api/chat/stream", json={"scope_type": "library", "message": "unit tests"})  # spends > cap
    events = read_stream(client.post("/api/chat/stream", json={"scope_type": "library", "message": "again"}))
    assert events[-1]["type"] == "error" and "budget" in events[-1]["message"].lower()


def test_flashcards_generate_accept_review(env):
    client, llm, _ = env
    _, lec = setup_lecture(client)
    doc_id = upload(client, lec["id"], make_pdf(LECTURE_PDF[:3])).json()["accepted"][0]["id"]
    assert wait_ready(client, doc_id)["status"] == "ready"

    r = client.post(f"/api/lectures/{lec['id']}/cards/generate", json={"count": 5})
    assert r.status_code == 200
    drafts = r.json()["drafts"]
    assert len(drafts) == 2 and all(d["status"] == "draft" and d["document_id"] == doc_id for d in drafts)
    assert drafts[0]["source_page"] == 2

    # drafts are not reviewable until accepted
    assert client.get("/api/review/queue", params={"lecture_id": lec["id"]}).json() == []
    client.patch(f"/api/cards/{drafts[1]['id']}", json={"back": "A stand-in for a real dependency."})
    client.post("/api/cards/accept", json={"ids": [drafts[0]["id"], drafts[1]["id"]]})
    queue = client.get("/api/review/queue", params={"lecture_id": lec["id"]}).json()
    assert len(queue) == 2 and set(queue[0]["preview"]) == {"again", "hard", "good", "easy"}

    r = client.post(f"/api/review/{queue[0]['id']}", json={"rating": "good", "duration_ms": 4000})
    assert r.json()["interval_days"] == 1
    assert len(client.get("/api/review/queue", params={"lecture_id": lec["id"]}).json()) == 1

    # study-now extra practice on a not-due card leaves its schedule alone
    r = client.post(f"/api/review/{queue[0]['id']}", json={"rating": "again", "extra_practice": True})
    assert r.json()["extra_practice"] is True and r.json()["interval_days"] == 1

    dash = client.get("/api/dashboard").json()
    assert dash["reviews_today"] == 2 and dash["streak"] == 1 and dash["total_cards"] == 2
    assert dash["lectures"][0]["reviews"] == 2 and len(dash["forecast"]) == 7

    # manual card
    r = client.post("/api/cards", json={"lecture_id": lec["id"], "front": "Q", "back": "A", "source_page": 1})
    assert r.status_code == 201 and r.json()["status"] == "active"


def test_upload_validation(env):
    client, _, settings = env
    _, lec = setup_lecture(client)
    r = upload(client, lec["id"], b"not a pdf at all", name="x.pdf")
    assert r.json()["accepted"] == [] and "not a PDF" in r.json()["rejected"][0]["error"]
    r = upload(client, lec["id"], make_pdf(LECTURE_PDF[:1]), name="notes.txt")
    assert ".pdf" in r.json()["rejected"][0]["error"]
    r = upload(client, lec["id"], make_pdf(LECTURE_PDF[:1]), ctype="text/html")
    assert "content type" in r.json()["rejected"][0]["error"]
    settings.max_pages = 1
    r = upload(client, lec["id"], make_pdf(LECTURE_PDF[:2]))
    assert "page limit" in r.json()["rejected"][0]["error"]


def test_delete_document_removes_derived_data(env):
    client, _, settings = env
    _, lec = setup_lecture(client)
    doc_id = upload(client, lec["id"], make_pdf(LECTURE_PDF[:3])).json()["accepted"][0]["id"]
    wait_ready(client, doc_id)
    client.post(f"/api/lectures/{lec['id']}/cards/generate", json={"count": 2})
    assert list(settings.files_dir.iterdir())
    assert client.delete(f"/api/documents/{doc_id}").status_code == 204
    assert list(settings.files_dir.iterdir()) == []
    assert client.get("/api/search", params={"q": "mocks"}).json()["hits"] == []
    assert client.get("/api/cards", params={"lecture_id": lec["id"]}).json() == []


def test_reprocess(env):
    client, _, _ = env
    _, lec = setup_lecture(client)
    doc_id = upload(client, lec["id"], make_pdf(LECTURE_PDF[:2])).json()["accepted"][0]["id"]
    wait_ready(client, doc_id)
    assert client.post(f"/api/documents/{doc_id}/reprocess").json()["status"] == "queued"
    assert wait_ready(client, doc_id)["status"] == "ready"
    hits = client.get("/api/search", params={"q": "deterministic"}).json()["hits"]
    assert len(hits) == 1  # no duplicate chunks after re-processing


def test_recap_stream_saved(env):
    client, llm, _ = env
    _, lec = setup_lecture(client)
    doc_id = upload(client, lec["id"], make_pdf(LECTURE_PDF[:2])).json()["accepted"][0]["id"]
    wait_ready(client, doc_id)
    llm.answer = "## Key ideas\n- Unit tests [Lecture 1: Testing, p. 2]"
    events = read_stream(client.post(f"/api/lectures/{lec['id']}/recaps/stream", json={"kind": "recap"}))
    assert events[-1]["type"] == "done"
    recaps = client.get(f"/api/lectures/{lec['id']}/recaps").json()
    assert "Key ideas" in recaps["recap"]["content"] and recaps["further"] is None
    assert client.post(f"/api/lectures/{lec['id']}/recaps/reviewed").status_code == 200

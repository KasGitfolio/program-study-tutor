"""AI flashcard generation: page selection, duplicates, difficulty, and one-time auto-generation."""
import time

import pytest
from fastapi.testclient import TestClient

from aitutor.app import create_app
from aitutor.config import Settings
from aitutor.llm import LLMError

from .fakes import BASE_URL, FakeLLM, make_pdf

PAGES = [
    {"text": "Lecture 2: Design Patterns\nAgenda"},
    {"text": "The Observer pattern lets subjects notify observers about state changes."},
    {"text": "The Strategy pattern encapsulates interchangeable algorithms behind one interface."},
    {"text": "The Singleton pattern ensures a class has exactly one instance."},
]

CARDS = [
    {"front": "What does the Observer pattern let a subject do?", "back": "Notify observers of state changes.",
     "source_page": 2, "card_type": "concept", "topic": "Observer"},
    {"front": "What does the Strategy pattern encapsulate?", "back": "Interchangeable algorithms.",
     "source_page": 3, "card_type": "definition", "topic": "Strategy"},
    {"front": "What does the Strategy pattern encapsulate behind one interface?", "back": "Algorithms.",
     "source_page": 3, "card_type": "definition", "topic": "Strategy"},          # near-duplicate in batch
    {"front": "How many instances does a Singleton allow?", "back": "Exactly one.",
     "source_page": 99, "card_type": "fact", "topic": "Singleton"},               # page not in material
]


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("AITUTOR_TESSERACT_CMD", str(tmp_path / "no-tesseract.exe"))
    llm = FakeLLM(cards=[dict(c) for c in CARDS])
    app = create_app(Settings(data_dir=tmp_path / "data"), llm)
    with TestClient(app, base_url=BASE_URL) as client:
        client.headers["X-Study-Session"] = "s1"
        yield client, llm


def wait(client, doc_id, key="status", done=lambda v: v not in ("queued", "processing"), timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        d = client.get(f"/api/documents/{doc_id}").json()
        if done(d[key]):
            return d
        time.sleep(0.05)
    raise AssertionError(f"timeout waiting for {key}")


def lecture_with_pdf(client, title="Design Patterns", pages=PAGES):
    course = client.post("/api/courses", json={"name": "SE"}).json()
    lec = client.post("/api/lectures", json={"course_id": course["id"], "title": title, "number": 2}).json()
    r = client.post(f"/api/lectures/{lec['id']}/documents",
                    files=[("files", ("l.pdf", make_pdf(pages), "application/pdf"))]).json()
    doc_id = r["accepted"][0]["id"]
    wait(client, doc_id)
    return lec, doc_id


def gen(client, lec_id, **body):
    return client.post(f"/api/lectures/{lec_id}/cards/generate", json=body)


def test_generation_filters_duplicates_and_bad_pages(env):
    client, llm = env
    lec, doc_id = lecture_with_pdf(client)
    r = gen(client, lec["id"], count=10, difficulty="basic").json()
    fronts = [d["front"] for d in r["drafts"]]
    assert fronts == [CARDS[0]["front"], CARDS[1]["front"], CARDS[3]["front"]]
    assert r["skipped_duplicates"] == 1
    d0, d2 = r["drafts"][0], r["drafts"][2]
    assert d0["status"] == "draft" and d0["card_type"] == "concept" and d0["topic"] == "Observer"
    assert d0["source_page"] == 2 and d0["document_id"] == doc_id and d0["course_name"] == "SE"
    assert d2["source_page"] is None  # model cited a page that wasn't sent

    call = llm.calls[-1]
    assert "Difficulty: basic" in call["messages"][-1]["content"]
    assert call["system"][1]["cache_control"] == {"type": "ephemeral"}
    assert call["schema"]["properties"]["cards"]["items"]["required"] == [
        "front", "back", "source_page", "card_type", "topic"]

    # Second run: the model repeats itself -> everything is a duplicate of existing drafts; existing cards are
    # listed in the prompt so the model can avoid them.
    r2 = gen(client, lec["id"], count=10).json()
    assert r2["drafts"] == [] and r2["skipped_duplicates"] == 4
    assert "<existing_cards>" in llm.calls[-1]["messages"][-1]["content"]
    assert CARDS[0]["front"] in llm.calls[-1]["messages"][-1]["content"]


def test_rejected_cards_are_not_suggested_again(env):
    client, llm = env
    lec, _ = lecture_with_pdf(client)
    drafts = gen(client, lec["id"]).json()["drafts"]
    client.post("/api/cards/reject", json={"ids": [d["id"] for d in drafts]})
    llm.cards = [dict(CARDS[0])]
    r = gen(client, lec["id"]).json()
    assert r["drafts"] == [] and r["skipped_duplicates"] == 1
    assert CARDS[0]["front"] in llm.calls[-1]["messages"][-1]["content"]  # listed as existing/rejected


def test_page_range_and_topics_send_only_selected_pages(env):
    client, llm = env
    lec, _ = lecture_with_pdf(client)
    other, _ = lecture_with_pdf(client, "Networking", [{"text": "TCP provides reliable byte streams."}])

    gen(client, lec["id"], page_from=3, page_to=4)
    material = llm.calls[-1]["system"][1]["text"]
    assert 'page="3"' in material and 'page="4"' in material
    assert 'page="2"' not in material and "TCP" not in material  # never other lectures

    gen(client, lec["id"], topics=["observer"])
    material = llm.calls[-1]["system"][1]["text"]
    assert 'page="2"' in material and 'page="3"' not in material
    assert "Only make cards about these topics: observer" in llm.calls[-1]["messages"][-1]["content"]

    assert gen(client, lec["id"], page_from=40, page_to=50).status_code == 400
    assert gen(client, lec["id"], page_from=4, page_to=2).status_code == 400
    assert gen(client, other["id"], difficulty="extreme").status_code == 422


def test_old_clients_depth_and_focus_still_work(env):
    client, llm = env
    lec, _ = lecture_with_pdf(client)
    assert gen(client, lec["id"], depth="beginner", focus="strategy").status_code == 200
    assert "Difficulty: basic" in llm.calls[-1]["messages"][-1]["content"]
    assert "topics: strategy" in llm.calls[-1]["messages"][-1]["content"]


def test_auto_generation_runs_once_per_upload(env):
    client, llm = env
    assert client.get("/api/settings/flashcards").json() == {
        "auto_generate": False, "auto_count": 10, "auto_difficulty": "intermediate"}

    lec, doc_off = lecture_with_pdf(client)  # setting off -> nothing generated
    assert client.get(f"/api/documents/{doc_off}").json()["autogen_status"] is None
    assert llm.calls == []

    client.put("/api/settings/flashcards", json={"auto_generate": True, "auto_count": 2, "auto_difficulty": "advanced"})
    r = client.post(f"/api/lectures/{lec['id']}/documents",
                    files=[("files", ("l2.pdf", make_pdf(PAGES), "application/pdf"))]).json()
    doc_id = r["accepted"][0]["id"]
    d = wait(client, doc_id, "autogen_status", lambda v: v in ("done", "failed", "skipped"))
    assert d["autogen_status"] == "done" and d["autogen_at"]
    assert len(llm.calls) == 1
    assert "Difficulty: advanced" in llm.calls[0]["messages"][-1]["content"]
    drafts = client.get("/api/drafts", params={"lecture_id": lec["id"]}).json()
    assert len(drafts) == 2 and all(x["document_id"] == doc_id for x in drafts)
    usage = client.get("/api/usage").json()
    assert any(p["purpose"] == "flashcards-auto" for p in usage["by_purpose"])

    # Re-processing (and opening pages) never regenerates.
    client.post(f"/api/documents/{doc_id}/reprocess")
    wait(client, doc_id)
    time.sleep(0.3)
    assert len(llm.calls) == 1
    assert client.post(f"/api/documents/{doc_id}/generate-cards").status_code == 409


def test_auto_generation_failure_is_reported_and_retryable(env):
    client, llm = env
    client.put("/api/settings/flashcards", json={"auto_generate": True})
    llm.fail = LLMError("No Anthropic credentials found.")
    lec, doc_id = lecture_with_pdf(client)
    d = wait(client, doc_id, "autogen_status", lambda v: v in ("done", "failed", "skipped"))
    assert d["autogen_status"] == "failed" and "credentials" in d["autogen_error"]

    llm.fail = None
    assert client.post(f"/api/documents/{doc_id}/generate-cards").json() == {"autogen_status": "pending"}
    d = wait(client, doc_id, "autogen_status", lambda v: v in ("done", "failed"))
    assert d["autogen_status"] == "done" and d["autogen_error"] is None
    assert len(client.get("/api/drafts", params={"lecture_id": lec["id"]}).json()) == 3

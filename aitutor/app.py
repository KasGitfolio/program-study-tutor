"""FastAPI application: JSON API + static single-page frontend."""
from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Literal
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, SecretStr

from . import db, flashcards, ingest, stats, tutor, usage
from .config import Settings
from .credentials import CredentialStoreError, Credentials, looks_like_key
from .llm import LLM, AnthropicLLM, KeyCheck, LLMError, Usage, check_key
from .retrieval import search_chunks
from .srs import RATINGS, CardState, schedule

log = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).parent / "static"

Scope = Literal["lecture", "course", "library"]
Depth = Literal["beginner", "intermediate", "advanced"]


# ---------------------------------------------------------------- request models

class CourseIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)


class LectureIn(BaseModel):
    course_id: int
    title: str = Field(min_length=1, max_length=300)
    number: int | None = None
    tags: list[str] = []


class LecturePatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    number: int | None = None
    course_id: int | None = None
    tags: list[str] | None = None


class ChatIn(BaseModel):
    scope_type: Scope
    scope_id: int | None = None
    message: str = Field(min_length=1, max_length=8000)
    mode: Literal["explain", "socratic", "quiz", "summarize", "deeper"] = "explain"
    depth: Depth = "intermediate"


class CardIn(BaseModel):
    lecture_id: int
    front: str = Field(min_length=1, max_length=4000)
    back: str = Field(min_length=1, max_length=8000)
    source_page: int | None = Field(default=None, ge=1)
    document_id: int | None = None
    topic: str | None = Field(default=None, max_length=120)
    allow_duplicate: bool = False


class CardPatch(BaseModel):
    front: str | None = Field(default=None, min_length=1, max_length=4000)
    back: str | None = Field(default=None, min_length=1, max_length=8000)
    source_page: int | None = Field(default=None, ge=1)
    topic: str | None = Field(default=None, max_length=120)


class GenerateCardsIn(BaseModel):
    count: int = Field(default=12, ge=1, le=40)
    difficulty: Literal["basic", "intermediate", "advanced"] | None = None
    depth: Depth | None = None                      # older clients; mapped to difficulty
    topics: list[str] = Field(default=[], max_length=10)
    focus: str = Field(default="", max_length=300)  # older clients; comma-separated topics
    page_from: int | None = Field(default=None, ge=1)
    page_to: int | None = Field(default=None, ge=1)


class CardSettingsIn(BaseModel):
    auto_generate: bool | None = None
    auto_count: int | None = Field(default=None, ge=1, le=40)
    auto_difficulty: Literal["basic", "intermediate", "advanced"] | None = None


class ApiKeyIn(BaseModel):
    # SecretStr: shown as '**********' in any repr, log or validation error.
    api_key: SecretStr = Field(max_length=400)


class AcceptIn(BaseModel):
    ids: list[int] = Field(max_length=500)
    allow_duplicates: bool = False


class ReviewIn(BaseModel):
    rating: Literal["again", "hard", "good", "easy"]
    duration_ms: int = Field(default=0, ge=0, le=3_600_000)
    extra_practice: bool = False


class RecapIn(BaseModel):
    kind: Literal["recap", "further"] = "recap"
    depth: Depth = "intermediate"


class BudgetIn(BaseModel):
    monthly_budget_usd: float | None = Field(default=None, ge=0)
    session_budget_usd: float | None = Field(default=None, ge=0)


class ActivityIn(BaseModel):
    seconds: int = Field(ge=0, le=300)


# ---------------------------------------------------------------- helpers

def normalize_tags(tags: list[str]) -> list[str]:
    out = []
    for t in tags:
        t = " ".join(t.strip().lower().split())[:40]
        if t and t not in out:
            out.append(t)
    return out[:20]


def ndjson(obj: dict) -> bytes:
    return (json.dumps(obj) + "\n").encode()


def card_row(c: dict) -> dict:
    return c


def touch_lecture(conn, lecture_id: int | None) -> None:
    if lecture_id:
        conn.execute("UPDATE lectures SET last_studied_at=? WHERE id=?", (db.now_iso(), lecture_id))


TRUSTED_HOSTS = {"127.0.0.1", "localhost", "[::1]"}


def is_trusted_host(host_header: str) -> bool:
    host = host_header.strip().lower()
    if host.startswith("["):  # IPv6 literal, e.g. [::1]:8765
        host = host.split("]")[0] + "]"
    else:
        host = host.split(":")[0]
    return host in TRUSTED_HOSTS


def is_same_origin(request: Request) -> bool:
    """Unsafe methods must come from this app. Browsers always send Origin on cross-site POST/PUT/PATCH/DELETE;
    requests with neither Origin nor Referer come from local non-browser clients (scripts, tests) and are allowed."""
    origin = request.headers.get("origin")
    if origin is not None:
        if origin == "null":
            return False
        netloc = urlsplit(origin).netloc
        return netloc == request.headers.get("host", "") and is_trusted_host(netloc)
    referer = request.headers.get("referer")
    if referer:
        netloc = urlsplit(referer).netloc
        return netloc == request.headers.get("host", "") and is_trusted_host(netloc)
    return True


def create_app(settings: Settings | None = None, llm: LLM | None = None, credentials: Credentials | None = None,
               key_checker: Callable[[str, str], KeyCheck] | None = None) -> FastAPI:
    settings = settings or Settings()
    credentials = credentials or Credentials()
    settings.ensure_dirs()
    db.init_db(settings.db_path)
    log.info("PDF engine: %s", settings.pdf_engine)
    executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="ingest")

    def enqueue(doc_id: int, process: bool = True) -> None:
        executor.submit(_safe_process, doc_id, process)

    def _safe_process(doc_id: int, process: bool = True) -> None:
        if process:
            try:
                ingest.process_document(settings, doc_id)
            except Exception:  # never lose a failure silently
                log.exception("processing crashed for %s", doc_id)
                conn = db.connect(settings.db_path)
                conn.execute("UPDATE documents SET status='failed', error='Processing crashed; see server log.' "
                             "WHERE id=?", (doc_id,))
                conn.commit()
                conn.close()
                return
        # One-time automatic flashcard drafts for documents uploaded while auto-generation was on.
        conn = db.connect(settings.db_path)
        try:
            flashcards.auto_generate_for_document(conn, settings, app.state.llm, doc_id)
        except Exception:
            log.exception("auto-generation crashed for %s", doc_id)
        finally:
            conn.close()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # Resume work interrupted by a restart.
        conn = db.connect(settings.db_path)
        conn.execute("UPDATE documents SET autogen_status='pending' WHERE autogen_status='running'")
        conn.commit()
        stuck = [r["id"] for r in db.rows(conn.execute(
            "SELECT id FROM documents WHERE status IN ('queued','processing')"))]
        autogen = [r["id"] for r in db.rows(conn.execute(
            "SELECT id FROM documents WHERE autogen_status='pending' AND status IN ('ready','needs_ocr')"))]
        conn.close()
        for doc_id in stuck:
            enqueue(doc_id)
        for doc_id in autogen:
            enqueue(doc_id, process=False)
        yield
        executor.shutdown(wait=False, cancel_futures=True)

    app = FastAPI(title="AI Tutor", lifespan=lifespan)
    app.state.settings = settings
    app.state.credentials = credentials
    app.state.llm = llm or AnthropicLLM(settings, credentials)
    app.state.key_checker = key_checker or check_key
    app.state.enqueue = enqueue

    def get_conn():
        conn = db.connect(settings.db_path)
        try:
            yield conn
        finally:
            conn.close()

    def get_llm() -> LLM:
        return app.state.llm

    @app.exception_handler(LLMError)
    async def llm_error_handler(request: Request, exc: LLMError):
        status = 402 if isinstance(exc, usage.BudgetExceeded) else 502
        return JSONResponse({"detail": str(exc), "retryable": exc.retryable}, status_code=status)

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError):
        # FastAPI's default 422 echoes the submitted values back. Return field + message only, so a secret
        # (e.g. an API key in the wrong field or format) is never reflected.
        if request.url.path == "/api/ai/key":
            return JSONResponse({"detail": "Paste your Anthropic API key into the key field."}, status_code=422)
        errors = [{"loc": e.get("loc"), "msg": e.get("msg"), "type": e.get("type")} for e in exc.errors()]
        return JSONResponse({"detail": errors}, status_code=422)

    @app.middleware("http")
    async def request_guard(request: Request, call_next):
        # 1) Host check blocks DNS-rebinding: a hostile site whose domain resolves to 127.0.0.1 is still sent with
        #    its own Host header. 2) Origin/Referer check blocks cross-site form or fetch submissions.
        if not is_trusted_host(request.headers.get("host", "")):
            return JSONResponse({"detail": "Requests must be made to 127.0.0.1 or localhost."}, status_code=400)
        if request.method not in ("GET", "HEAD", "OPTIONS") and not is_same_origin(request):
            return JSONResponse({"detail": "Cross-site request blocked."}, status_code=403)
        resp = await call_next(request)
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
            "object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        resp.headers["X-Content-Type-Options"] = "nosniff"
        # "same-origin" (not "no-referrer"): with no-referrer, browsers send `Origin: null` on our own POSTs.
        resp.headers["Referrer-Policy"] = "same-origin"
        if request.url.path.startswith("/api/ai"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    # ------------------------------------------------------------ health

    @app.get("/api/health")
    def health():
        st = credentials.status()
        return {
            "model": settings.model,
            "credentials": st.configured,
            "ocr": ingest.ocr_available(settings),
            "pdf_engine": settings.pdf_engine,
            "max_upload_mb": settings.max_upload_mb,
            "max_pages": settings.max_pages,
        }

    # ------------------------------------------------------------ AI connection (API key)
    # The key only ever travels browser -> this endpoint once, over localhost. It is never returned, logged,
    # stored in SQLite, or placed in a URL; it is kept in the OS credential store.

    def ai_status() -> dict:
        return {**credentials.status().as_dict(), "model": settings.model}

    @app.get("/api/ai/status")
    def get_ai_status():
        return ai_status()

    @app.post("/api/ai/key")
    def connect_ai(body: ApiKeyIn):
        if credentials.status().source == "environment":
            raise HTTPException(409, "An ANTHROPIC_API_KEY environment variable is set and takes precedence. "
                                     "Remove it from your environment to manage the key here.")
        key = body.api_key.get_secret_value().strip()
        if not looks_like_key(key):
            raise HTTPException(400, "That doesn't look like an Anthropic API key. Keys start with “sk-ant-” and "
                                     "contain no spaces.")
        result = app.state.key_checker(key, settings.model)
        if not result.ok:
            return JSONResponse({"detail": result.message, "retryable": result.retryable},
                                status_code=502 if result.retryable else 400)
        try:
            credentials.save(key)
        except CredentialStoreError as exc:
            raise HTTPException(500, str(exc))
        log.info("Anthropic API key verified and saved to the credential store")
        return ai_status()

    @app.delete("/api/ai/key")
    def disconnect_ai():
        if credentials.status().source == "environment":
            raise HTTPException(409, "The key comes from the ANTHROPIC_API_KEY environment variable; remove it there.")
        try:
            credentials.delete()
        except CredentialStoreError as exc:
            raise HTTPException(500, str(exc))
        log.info("Anthropic API key removed from the credential store")
        return ai_status()

    # ------------------------------------------------------------ courses

    @app.get("/api/courses")
    def list_courses(conn=Depends(get_conn)):
        return db.rows(conn.execute(
            "SELECT c.*, (SELECT COUNT(*) FROM lectures l WHERE l.course_id=c.id) lecture_count "
            "FROM courses c ORDER BY c.name COLLATE NOCASE"))

    @app.post("/api/courses", status_code=201)
    def create_course(body: CourseIn, conn=Depends(get_conn)):
        cur = conn.execute("INSERT INTO courses(name, description, created_at) VALUES (?,?,?)",
                           (body.name.strip(), body.description.strip(), db.now_iso()))
        conn.commit()
        return db.row(conn.execute("SELECT * FROM courses WHERE id=?", (cur.lastrowid,)))

    @app.patch("/api/courses/{course_id}")
    def update_course(course_id: int, body: CourseIn, conn=Depends(get_conn)):
        conn.execute("UPDATE courses SET name=?, description=? WHERE id=?",
                     (body.name.strip(), body.description.strip(), course_id))
        conn.commit()
        return db.row(conn.execute("SELECT * FROM courses WHERE id=?", (course_id,)))

    @app.delete("/api/courses/{course_id}", status_code=204)
    def delete_course(course_id: int, conn=Depends(get_conn)):
        for d in db.rows(conn.execute("SELECT d.id FROM documents d JOIN lectures l ON l.id=d.lecture_id "
                                      "WHERE l.course_id=?", (course_id,))):
            _delete_document(conn, d["id"])
        conn.execute("DELETE FROM courses WHERE id=?", (course_id,))
        conn.commit()

    # ------------------------------------------------------------ lectures

    def lecture_detail(conn, lecture_id: int) -> dict:
        lec = db.row(conn.execute("SELECT l.*, c.name course_name FROM lectures l JOIN courses c ON c.id=l.course_id "
                                  "WHERE l.id=?", (lecture_id,)))
        if not lec:
            raise HTTPException(404, "lecture not found")
        lec["tags"] = [r["tag"] for r in db.rows(conn.execute(
            "SELECT tag FROM lecture_tags WHERE lecture_id=? ORDER BY tag", (lecture_id,)))]
        lec["documents"] = db.rows(conn.execute(
            "SELECT id, original_name, size_bytes, page_count, status, error, ocr_used, scanned_pages, created_at, "
            "processed_at, autogen_status, autogen_error, "
            "(SELECT COUNT(*) FROM figures f WHERE f.document_id=documents.id) figure_count "
            "FROM documents WHERE lecture_id=? ORDER BY id", (lecture_id,)))
        lec["card_counts"] = db.row(conn.execute(
            "SELECT SUM(status='active') active, SUM(status='draft') draft FROM cards WHERE lecture_id=?",
            (lecture_id,)))
        return lec

    @app.get("/api/lectures")
    def list_lectures(course_id: int | None = None, tag: str | None = None, q: str | None = None,
                      conn=Depends(get_conn)):
        sql = ("SELECT l.*, c.name course_name, (SELECT GROUP_CONCAT(tag, ',') FROM lecture_tags t "
               "WHERE t.lecture_id=l.id) tags, (SELECT COUNT(*) FROM documents d WHERE d.lecture_id=l.id) doc_count, "
               "(SELECT COUNT(*) FROM cards k WHERE k.lecture_id=l.id AND k.status='active') card_count "
               "FROM lectures l JOIN courses c ON c.id=l.course_id WHERE 1=1")
        params: list = []
        if course_id:
            sql += " AND l.course_id=?"
            params.append(course_id)
        if tag:
            sql += " AND l.id IN (SELECT lecture_id FROM lecture_tags WHERE tag=?)"
            params.append(tag)
        if q:
            sql += " AND (l.title LIKE ? OR l.id IN (SELECT lecture_id FROM lecture_tags WHERE tag LIKE ?))"
            params += [f"%{q}%", f"%{q}%"]
        sql += " ORDER BY c.name COLLATE NOCASE, COALESCE(l.number, 1e9), l.title COLLATE NOCASE"
        out = db.rows(conn.execute(sql, params))
        for r in out:
            r["tags"] = [t for t in (r["tags"] or "").split(",") if t]
        return out

    @app.post("/api/lectures", status_code=201)
    def create_lecture(body: LectureIn, conn=Depends(get_conn)):
        if not conn.execute("SELECT 1 FROM courses WHERE id=?", (body.course_id,)).fetchone():
            raise HTTPException(404, "course not found")
        cur = conn.execute("INSERT INTO lectures(course_id, title, number, created_at) VALUES (?,?,?,?)",
                           (body.course_id, body.title.strip(), body.number, db.now_iso()))
        conn.executemany("INSERT INTO lecture_tags(lecture_id, tag) VALUES (?,?)",
                         [(cur.lastrowid, t) for t in normalize_tags(body.tags)])
        conn.commit()
        return lecture_detail(conn, cur.lastrowid)

    @app.get("/api/lectures/{lecture_id}")
    def get_lecture(lecture_id: int, conn=Depends(get_conn)):
        return lecture_detail(conn, lecture_id)

    @app.patch("/api/lectures/{lecture_id}")
    def update_lecture(lecture_id: int, body: LecturePatch, conn=Depends(get_conn)):
        lecture_detail(conn, lecture_id)
        fields = body.model_dump(exclude_unset=True)
        for key in ("title", "number", "course_id"):
            if key in fields:
                conn.execute(f"UPDATE lectures SET {key}=? WHERE id=?", (fields[key], lecture_id))
        if body.tags is not None:
            conn.execute("DELETE FROM lecture_tags WHERE lecture_id=?", (lecture_id,))
            conn.executemany("INSERT INTO lecture_tags(lecture_id, tag) VALUES (?,?)",
                             [(lecture_id, t) for t in normalize_tags(body.tags)])
        conn.commit()
        return lecture_detail(conn, lecture_id)

    @app.delete("/api/lectures/{lecture_id}", status_code=204)
    def delete_lecture(lecture_id: int, conn=Depends(get_conn)):
        for d in db.rows(conn.execute("SELECT id FROM documents WHERE lecture_id=?", (lecture_id,))):
            _delete_document(conn, d["id"])
        conn.execute("DELETE FROM lectures WHERE id=?", (lecture_id,))
        conn.commit()

    @app.get("/api/tags")
    def list_tags(conn=Depends(get_conn)):
        return db.rows(conn.execute("SELECT tag, COUNT(*) count FROM lecture_tags GROUP BY tag ORDER BY tag"))

    # ------------------------------------------------------------ documents

    @app.post("/api/lectures/{lecture_id}/documents", status_code=201)
    async def upload_documents(lecture_id: int, files: list[UploadFile] = File(...), conn=Depends(get_conn)):
        lecture_detail(conn, lecture_id)
        if len(files) > settings.max_files_per_upload:
            raise HTTPException(400, f"At most {settings.max_files_per_upload} files per upload")
        accepted, rejected = [], []
        limit = settings.max_upload_mb * 1024 * 1024
        for f in files:
            name = Path(f.filename or "upload.pdf").name[:200]
            data = await f.read(limit + 1)
            try:
                ingest.validate_pdf_bytes(data, name, f.content_type, settings)
            except ingest.UploadError as exc:
                rejected.append({"name": name, "error": str(exc)})
                continue
            stored = ingest.store_upload(data, settings)
            # Auto-generation is decided once, at upload time; re-processing never triggers it again.
            autogen = "pending" if flashcards.get_settings(conn)["auto_generate"] else None
            cur = conn.execute(
                "INSERT INTO documents(lecture_id, original_name, stored_name, size_bytes, status, created_at, "
                "autogen_status) VALUES (?,?,?,?, 'queued', ?, ?)",
                (lecture_id, name, stored, len(data), db.now_iso(), autogen))
            conn.commit()
            accepted.append({"id": cur.lastrowid, "name": name})
        for a in accepted:
            app.state.enqueue(a["id"])
        return {"accepted": accepted, "rejected": rejected}

    def get_document(conn, doc_id: int) -> dict:
        d = db.row(conn.execute("SELECT * FROM documents WHERE id=?", (doc_id,)))
        if not d:
            raise HTTPException(404, "document not found")
        return d

    @app.get("/api/documents/{doc_id}")
    def document_status(doc_id: int, conn=Depends(get_conn)):
        d = get_document(conn, doc_id)
        d.pop("stored_name", None)
        return d

    @app.post("/api/documents/{doc_id}/reprocess")
    def reprocess(doc_id: int, conn=Depends(get_conn)):
        get_document(conn, doc_id)
        conn.execute("UPDATE documents SET status='queued', error=NULL WHERE id=?", (doc_id,))
        conn.commit()
        app.state.enqueue(doc_id)
        return {"status": "queued"}

    def _delete_document(conn, doc_id: int) -> None:
        d = db.row(conn.execute("SELECT * FROM documents WHERE id=?", (doc_id,)))
        if not d:
            return
        ingest.clear_derived(conn, settings, doc_id)
        conn.execute("DELETE FROM cards WHERE document_id=?", (doc_id,))
        conn.execute("DELETE FROM documents WHERE id=?", (doc_id,))
        (settings.files_dir / d["stored_name"]).unlink(missing_ok=True)

    @app.delete("/api/documents/{doc_id}", status_code=204)
    def delete_document(doc_id: int, conn=Depends(get_conn)):
        get_document(conn, doc_id)
        _delete_document(conn, doc_id)
        conn.commit()

    @app.get("/api/documents/{doc_id}/pages")
    def document_pages(doc_id: int, conn=Depends(get_conn)):
        get_document(conn, doc_id)
        pages = db.rows(conn.execute("SELECT page_number, text, has_code, is_scanned FROM pages WHERE document_id=? "
                                     "ORDER BY page_number", (doc_id,)))
        figures = db.rows(conn.execute("SELECT id, page_number, width, height FROM figures WHERE document_id=? "
                                       "ORDER BY page_number, id", (doc_id,)))
        return {"pages": pages, "figures": figures}

    @app.get("/api/documents/{doc_id}/pages/{page}/image")
    def page_image(doc_id: int, page: int, conn=Depends(get_conn)):
        d = get_document(conn, doc_id)
        try:
            path = ingest.render_page_png(settings, d, page)
        except IndexError:
            raise HTTPException(404, "page not found")
        return FileResponse(path, media_type="image/png")

    @app.get("/api/lectures/{lecture_id}/page-image")
    def lecture_page_image(lecture_id: int, page: int, conn=Depends(get_conn)):
        """Resolve a citation (lecture + page) to the first document of the lecture that has that page."""
        d = db.row(conn.execute("SELECT * FROM documents WHERE lecture_id=? AND page_count >= ? ORDER BY id LIMIT 1",
                                (lecture_id, page)))
        if not d:
            raise HTTPException(404, "page not found")
        return FileResponse(ingest.render_page_png(settings, d, page), media_type="image/png")

    @app.get("/api/figures/{figure_id}")
    def figure(figure_id: int, conn=Depends(get_conn)):
        f = db.row(conn.execute("SELECT filename FROM figures WHERE id=?", (figure_id,)))
        if not f:
            raise HTTPException(404, "figure not found")
        return FileResponse(settings.figures_dir / f["filename"], media_type="image/png")

    # ------------------------------------------------------------ search

    @app.get("/api/search")
    def search(q: str, tag: str | None = None, course_id: int | None = None, conn=Depends(get_conn)):
        scope = ("course", course_id) if course_id else ("library", None)
        hits = search_chunks(conn, q, scope[0], scope[1], tag=tag, limit=30)
        lectures = list_lectures(course_id=course_id, tag=tag, q=q, conn=conn)
        return {"lectures": lectures, "hits": [{k: h[k] for k in (
            "lecture_id", "lecture_title", "lecture_number", "course_name", "page_number", "document_id", "snippet")}
            for h in hits]}

    # ------------------------------------------------------------ chat

    def get_conversation(conn, scope_type: str, scope_id: int | None, create: bool) -> int | None:
        sid = scope_id if scope_type != "library" else None
        r = conn.execute("SELECT id FROM conversations WHERE scope_type=? AND scope_id IS ?", (scope_type, sid)).fetchone()
        if r:
            return r[0]
        if not create:
            return None
        cur = conn.execute("INSERT INTO conversations(scope_type, scope_id, created_at) VALUES (?,?,?)",
                           (scope_type, sid, db.now_iso()))
        conn.commit()
        return cur.lastrowid

    @app.get("/api/chat")
    def chat_history(scope_type: Scope, scope_id: int | None = None, conn=Depends(get_conn)):
        cid = get_conversation(conn, scope_type, scope_id, create=False)
        if not cid:
            return []
        return db.rows(conn.execute("SELECT id, role, content, mode, depth, created_at FROM messages "
                                    "WHERE conversation_id=? ORDER BY id", (cid,)))

    @app.delete("/api/chat", status_code=204)
    def clear_chat(scope_type: Scope, scope_id: int | None = None, conn=Depends(get_conn)):
        cid = get_conversation(conn, scope_type, scope_id, create=False)
        if cid:
            conn.execute("DELETE FROM conversations WHERE id=?", (cid,))
            conn.commit()

    def llm_stream_response(prepare, on_done, purpose: str, session_id: str | None, llm: LLM, max_tokens=16000):
        """Shared NDJSON streaming: prepare(conn) -> (system, messages, meta); on_done(conn, text, usage_info)."""
        def gen():
            conn = db.connect(settings.db_path)
            try:
                try:
                    usage.check_budget(conn, settings, session_id)
                    system, messages, meta = prepare(conn)
                except LLMError as exc:
                    yield ndjson({"type": "error", "message": str(exc), "retryable": exc.retryable})
                    return
                except LookupError as exc:
                    yield ndjson({"type": "error", "message": str(exc), "retryable": False})
                    return
                yield ndjson({"type": "start", **meta})
                parts: list[str] = []
                final: Usage | None = None
                try:
                    for ev in llm.stream(system, messages, max_tokens=max_tokens):
                        if isinstance(ev, Usage):
                            final = ev
                        else:
                            parts.append(ev)
                            yield ndjson({"type": "text", "text": ev})
                except LLMError as exc:
                    yield ndjson({"type": "error", "message": str(exc), "retryable": exc.retryable})
                    return
                info = usage.record(conn, settings, final, purpose, session_id) if final else None
                text = "".join(parts)
                extra = on_done(conn, text, info) or {}
                yield ndjson({"type": "done", "usage": info, **extra})
            finally:
                conn.close()
        return StreamingResponse(gen(), media_type="application/x-ndjson",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.post("/api/chat/stream")
    def chat_stream(body: ChatIn, x_study_session: str | None = Header(default=None), llm: LLM = Depends(get_llm)):
        if body.scope_type != "library" and body.scope_id is None:
            raise HTTPException(400, "scope_id is required")

        def prepare(conn):
            cid = get_conversation(conn, body.scope_type, body.scope_id, create=True)
            history = db.rows(conn.execute("SELECT role, content FROM messages WHERE conversation_id=? "
                                           "ORDER BY id DESC LIMIT 30", (cid,)))[::-1]
            if history and history[0]["role"] != "user":
                history = history[1:]
            system, messages, meta = tutor.build_chat_request(conn, settings, body.scope_type, body.scope_id,
                                                              history, body.message, body.mode, body.depth)
            return system, messages, meta

        def on_done(conn, text, info):
            cid = get_conversation(conn, body.scope_type, body.scope_id, create=True)
            now = db.now_iso()
            # Saved only after a successful answer, so a failed call can be retried without duplicates.
            conn.execute("INSERT INTO messages(conversation_id, role, content, mode, depth, created_at) "
                         "VALUES (?,?,?,?,?,?)", (cid, "user", body.message, body.mode, body.depth, now))
            cur = conn.execute("INSERT INTO messages(conversation_id, role, content, mode, depth, created_at) "
                               "VALUES (?,?,?,?,?,?)", (cid, "assistant", text, body.mode, body.depth, now))
            if body.scope_type == "lecture":
                touch_lecture(conn, body.scope_id)
            conn.commit()
            return {"message_id": cur.lastrowid}

        return llm_stream_response(prepare, on_done, "chat", x_study_session, llm)

    # ------------------------------------------------------------ cards

    @app.get("/api/decks")
    def list_decks(q: str | None = None, course_id: int | None = None, conn=Depends(get_conn)):
        return {"decks": flashcards.list_decks(conn, q, course_id), "summary": flashcards.summary(conn)}

    @app.get("/api/cards")
    def list_cards(lecture_id: int | None = None, course_id: int | None = None, tag: str | None = None,
                   status: str | None = None, state: Literal["new", "due", "learning"] | None = None,
                   q: str | None = None, conn=Depends(get_conn)):
        return flashcards.list_cards(conn, lecture_id, course_id, tag, status, state, q)

    @app.get("/api/drafts")
    def list_drafts(lecture_id: int | None = None, conn=Depends(get_conn)):
        """Drafts awaiting review, each flagged with duplicate_of when it repeats an accepted card."""
        return flashcards.drafts_with_duplicates(conn, lecture_id)

    @app.post("/api/cards", status_code=201)
    def create_card(body: CardIn, conn=Depends(get_conn)):
        lecture_detail(conn, body.lecture_id)
        if not body.allow_duplicate:
            dup = flashcards.find_card_duplicate(conn, body.lecture_id, body.front)
            if dup:
                return JSONResponse(status_code=409, content={
                    "detail": "A very similar card already exists in this deck.", "duplicate_of": dup})
        cid = flashcards.insert_card(conn, body.lecture_id, body.front.strip(), body.back.strip(), status="active",
                                     origin="manual", source_page=body.source_page, document_id=body.document_id,
                                     topic=(body.topic or "").strip() or None)
        conn.commit()
        return flashcards.get_card(conn, cid)

    @app.patch("/api/cards/{card_id}")
    def update_card(card_id: int, body: CardPatch, conn=Depends(get_conn)):
        if not flashcards.get_card(conn, card_id):
            raise HTTPException(404, "card not found")
        flashcards.update_card_text(conn, card_id, body.model_dump(exclude_unset=True))
        conn.commit()
        return flashcards.get_card(conn, card_id)

    @app.delete("/api/cards/{card_id}", status_code=204)
    def delete_card(card_id: int, conn=Depends(get_conn)):
        conn.execute("DELETE FROM cards WHERE id=?", (card_id,))
        conn.commit()

    @app.post("/api/cards/accept")
    def accept_cards(body: AcceptIn, conn=Depends(get_conn)):
        return flashcards.accept_drafts(conn, body.ids, body.allow_duplicates)

    @app.post("/api/cards/reject")
    def reject_cards(body: AcceptIn, conn=Depends(get_conn)):
        return {"rejected": flashcards.reject_drafts(conn, body.ids)}

    @app.post("/api/lectures/{lecture_id}/cards/generate")
    def generate_cards(lecture_id: int, body: GenerateCardsIn, x_study_session: str | None = Header(default=None),
                       conn=Depends(get_conn), llm: LLM = Depends(get_llm)):
        lec = lecture_detail(conn, lecture_id)
        difficulty = body.difficulty or tutor.DEPTH_TO_DIFFICULTY.get(body.depth or "", "intermediate")
        topics = body.topics or [t for t in body.focus.split(",") if t.strip()]
        if body.page_from and body.page_to and body.page_from > body.page_to:
            raise HTTPException(400, "The first page must not be after the last page.")
        try:
            return flashcards.generate(conn, settings, llm, lec, count=body.count, difficulty=difficulty,
                                       topics=topics, page_from=body.page_from, page_to=body.page_to,
                                       session_id=x_study_session)
        except flashcards.NothingToGenerate as exc:
            raise HTTPException(400, str(exc))

    @app.get("/api/settings/flashcards")
    def card_settings(conn=Depends(get_conn)):
        return flashcards.get_settings(conn)

    @app.put("/api/settings/flashcards")
    def save_card_settings(body: CardSettingsIn, conn=Depends(get_conn)):
        return flashcards.save_settings(conn, body.auto_generate, body.auto_count, body.auto_difficulty)

    @app.post("/api/documents/{doc_id}/generate-cards", status_code=202)
    def retry_auto_generation(doc_id: int, conn=Depends(get_conn)):
        """Run (or retry) the one-time automatic generation for a document in the background."""
        d = get_document(conn, doc_id)
        if d["autogen_status"] == "running":
            return {"autogen_status": "running"}
        if d["autogen_status"] == "done":
            raise HTTPException(409, "Cards were already generated for this PDF. Use 'Generate more' on the deck.")
        conn.execute("UPDATE documents SET autogen_status='pending', autogen_error=NULL WHERE id=?", (doc_id,))
        conn.commit()
        app.state.enqueue(doc_id, process=False)
        return {"autogen_status": "pending"}

    # ------------------------------------------------------------ review

    def _preview(c: dict) -> dict:
        now = datetime.now(timezone.utc)
        st = CardState(c["ease"], c["interval_days"], c["repetitions"], c["lapses"])
        out = {}
        for r in RATINGS:
            _, due = schedule(st, r, now)
            secs = (due - now).total_seconds()
            out[r] = f"{round(secs / 60)}m" if secs < 3600 * 20 else f"{round(secs / 86400, 1):g}d"
        return out

    @app.get("/api/review/queue")
    def review_queue(lecture_id: int | None = None, course_id: int | None = None, tag: str | None = None,
                     study_now: bool = False, limit: int = 100, conn=Depends(get_conn)):
        sql, params = flashcards.deck_filter(lecture_id, course_id, tag)
        sql += " AND k.status='active'"
        if study_now:
            order = "ORDER BY (k.due_at <= ?) DESC, k.ease ASC, RANDOM()"  # due first, then hardest
            params.append(db.now_iso())
        else:
            sql += " AND k.due_at <= ?"
            params.append(db.now_iso())
            order = "ORDER BY k.due_at"
        params.append(max(1, min(limit, 500)))
        cards = db.rows(conn.execute(
            "SELECT k.*, l.title lecture_title, l.number lecture_number FROM cards k JOIN lectures l "
            f"ON l.id=k.lecture_id WHERE {sql} {order} LIMIT ?", params))
        for c in cards:
            c["preview"] = _preview(c)
        return cards

    @app.post("/api/review/{card_id}")
    def review_card(card_id: int, body: ReviewIn, conn=Depends(get_conn)):
        c = db.row(conn.execute("SELECT * FROM cards WHERE id=? AND status='active'", (card_id,)))
        if not c:
            raise HTTPException(404, "card not found")
        now = datetime.now(timezone.utc)
        is_due = c["due_at"] is None or datetime.fromisoformat(c["due_at"]) <= now
        extra = body.extra_practice and not is_due
        state = CardState(c["ease"], c["interval_days"], c["repetitions"], c["lapses"])
        if extra:
            new_state, due = state, datetime.fromisoformat(c["due_at"])  # extra practice: schedule unchanged
        else:
            new_state, due = schedule(state, body.rating, now)
        conn.execute("UPDATE cards SET ease=?, interval_days=?, repetitions=?, lapses=?, due_at=?, last_reviewed_at=? "
                     "WHERE id=?", (new_state.ease, new_state.interval_days, new_state.repetitions,
                                    new_state.lapses, due.isoformat(timespec="seconds"), now.isoformat(timespec="seconds"),
                                    card_id))
        conn.execute("INSERT INTO reviews(card_id, rating, reviewed_at, duration_ms, prev_interval, new_interval, "
                     "extra_practice) VALUES (?,?,?,?,?,?,?)",
                     (card_id, body.rating, now.isoformat(timespec="seconds"), body.duration_ms,
                      state.interval_days, new_state.interval_days, int(extra)))
        touch_lecture(conn, c["lecture_id"])
        conn.commit()
        return {"due_at": due.isoformat(timespec="seconds"), "interval_days": new_state.interval_days,
                "extra_practice": extra}

    # ------------------------------------------------------------ dashboard / activity / usage

    @app.get("/api/dashboard")
    def dashboard(conn=Depends(get_conn)):
        return stats.dashboard(conn)

    @app.post("/api/activity", status_code=204)
    def activity(body: ActivityIn, conn=Depends(get_conn)):
        day = datetime.now().astimezone().date().isoformat()
        conn.execute("INSERT INTO activity(day, seconds) VALUES (?, ?) "
                     "ON CONFLICT(day) DO UPDATE SET seconds = seconds + excluded.seconds", (day, body.seconds))
        conn.commit()

    @app.get("/api/usage")
    def usage_summary(x_study_session: str | None = Header(default=None), conn=Depends(get_conn)):
        return usage.summary(conn, settings, x_study_session)

    @app.put("/api/usage/budgets")
    def set_budgets(body: BudgetIn, conn=Depends(get_conn)):
        usage.set_budgets(conn, body.monthly_budget_usd, body.session_budget_usd)
        return usage.get_budgets(conn, settings)

    # ------------------------------------------------------------ refresh / learn further

    @app.get("/api/lectures/{lecture_id}/recaps")
    def get_recaps(lecture_id: int, conn=Depends(get_conn)):
        lec = lecture_detail(conn, lecture_id)
        out = {"recap_reviewed_at": lec["recap_reviewed_at"]}
        for kind in ("recap", "further"):
            out[kind] = db.row(conn.execute("SELECT * FROM recaps WHERE lecture_id=? AND kind=? ORDER BY id DESC "
                                            "LIMIT 1", (lecture_id, kind)))
        return out

    @app.post("/api/lectures/{lecture_id}/recaps/stream")
    def recap_stream(lecture_id: int, body: RecapIn, x_study_session: str | None = Header(default=None),
                     llm: LLM = Depends(get_llm)):
        def prepare(conn):
            lec = lecture_detail(conn, lecture_id)
            material, truncated = tutor.lecture_material(conn, settings, lec)
            if "<page" not in material:
                raise LookupError("This lecture has no processed text yet.")
            build = tutor.recap_request if body.kind == "recap" else tutor.further_request
            system, messages = build(material, body.depth)
            return system, messages, {"truncated": truncated}

        def on_done(conn, text, info):
            if not text.strip():
                return {}
            cur = conn.execute("INSERT INTO recaps(lecture_id, kind, depth, content, created_at) VALUES (?,?,?,?,?)",
                               (lecture_id, body.kind, body.depth, text, db.now_iso()))
            touch_lecture(conn, lecture_id)
            conn.commit()
            return {"recap_id": cur.lastrowid}

        return llm_stream_response(prepare, on_done, body.kind, x_study_session, llm)

    @app.post("/api/lectures/{lecture_id}/recaps/reviewed")
    def mark_recap_reviewed(lecture_id: int, conn=Depends(get_conn)):
        now = db.now_iso()
        conn.execute("UPDATE lectures SET recap_reviewed_at=?, last_studied_at=? WHERE id=?", (now, now, lecture_id))
        conn.commit()
        return {"recap_reviewed_at": now}

    # ------------------------------------------------------------ frontend

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/")
    def index():
        return FileResponse(STATIC_DIR / "index.html")

    return app

# Program Study Tutor — project instructions

A local-first study tutor for software-engineering lectures, released as open source under the MIT License. Everything is anchored to PDFs the
user uploads: grounded chat with page citations, flashcards with spaced repetition, a dashboard, and
refresh / learn-further pages. The original product spec is summarized in `ROADMAP.md`.

**Keep these files current.** After any meaningful change, update `PROJECT_STATUS.md` (done / remaining),
`TECHNICAL_DECISIONS.md` (when a choice is made or reversed) and `ROADMAP.md` (when scope moves).

## Run / test

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt   # requirements.txt = runtime only
.\.venv\Scripts\python.exe -m aitutor   # http://127.0.0.1:8765 (first run asks for the API key; stored in Windows Credential Manager)
.\.venv\Scripts\python.exe -m pytest -q   # also runs the JS unit tests if Node.js is installed
node --test tests/js/core.test.mjs tests/js/prefs.test.mjs   # JS unit tests on their own
```

Tests never call the real API: `tests/fakes.py` provides `FakeLLM` and a PDF builder (`make_pdf`).

## Layout

| Path | What it is |
|---|---|
| `aitutor/app.py` | FastAPI app factory `create_app(settings, llm)`: all `/api/*` routes + static frontend |
| `aitutor/config.py` | `Settings` from env vars (default data dir = `data/` next to `aitutor/`, not the working directory), model pricing table |
| `aitutor/db.py` | SQLite schema (incl. FTS5 `chunks_fts`), versioned additive migrations (`MIGRATIONS`, `PRAGMA user_version`) with automatic pre-upgrade backup to `data/backups/` |
| `aitutor/ingest.py` | Upload validation, `process_document` pipeline (extract → chunk → index), `render_page_png`; delegates PDF work to `pdf_pdfium.py` |
| `aitutor/pdf_pdfium.py` | The PDF engine (pypdfium2 + Pillow, optional pytesseract OCR): text with reading order and code fences, figures, previews; all PDFium calls under one lock (PDFium is not thread-safe); bounded image search and pixel limits |
| `aitutor/pdf_common.py` | Shared pure helpers: `sanitize_text`, `guess_lang`, `UploadError`, `ExtractResult`, figure/scan limits |
| `aitutor/chunking.py` | Page-bounded chunking that never breaks code fences |
| `aitutor/retrieval.py` | FTS5 keyword search, context formatting (`<page>` / `<excerpt>` tags) |
| `aitutor/tutor.py` | All prompts: chat modes, depth levels, flashcards, recap, learn-further |
| `aitutor/llm.py` | Anthropic SDK wrapper (`AnthropicLLM`, rebuilds its client when the key changes), `check_key` (free Models API validation), `LLMError`, `Usage` |
| `aitutor/credentials.py` | API key storage: `Credentials` over `KeyringStore` (Windows Credential Manager via `keyring`) or `MemoryStore` (tests); env var takes precedence |
| `aitutor/usage.py` | Cost ledger, monthly / per-session budget caps |
| `aitutor/srs.py` | SM-2 scheduler (pure functions) |
| `aitutor/cards.py` | Card question normalisation + near-duplicate detection (pure functions) |
| `aitutor/flashcards.py` | Flashcard service: decks, card queries, duplicate-safe create/accept, reject memory, AI generation, one-time auto-generation, settings |
| `aitutor/stats.py` | Dashboard aggregates (due forecast, streak, retention, weak areas) |
| `aitutor/static/` | Vanilla-JS single-page frontend (no build step): `core.js` helpers, `views.js` dashboard/library/tutor/usage, `flashcards.js` decks + drafts + generator, `lecture.js`, `review.js`, `chat.js`, `app.js` router + Display panel + first-run redirect, `settings.js` welcome/setup screen + Settings page, `prefs.js` theme/text-size (loaded blocking in `<head>`) |
| `tests/` | `test_srs.py`, `test_chunking.py`, `test_integration.py`, `test_flashcards.py`, `test_generation.py`, `test_frontend.py` (wiring, WCAG contrast, runs JS tests), `test_api_key.py` (setup, valid/invalid, restart, replace/remove, CSRF/Host, leak canary, real keyring round-trip), `test_browser.py` (headless Chrome/Edge: Display panel layout + API-key setup flow via `tests/browser/*.mjs`; skipped without a browser); `test_pdf_pdfium.py` (PDF engine: layout, code, fonts, figures, previews, encryption, damaged files, OCR, threads, API); `fakes.make_pdf` and `pdf_fixtures.py` build synthetic PDFs with ReportLab (test-only); `test_pdf_reference.py` compares PDFium with PyMuPDF results preserved in `tests/reference/pymupdf_reference.json` for the fixtures in `reference_fixtures.py` (recorded before PyMuPDF was removed; do not regenerate — the generator is in git history at 7d9ddb8); `conftest.py` gives every test an in-memory credential store and a temporary default data dir, OCR off by default, and refuses any `Settings` pointing at the real `data/` folder (checked by `test_data_guard.py`); `tests/js/*.test.mjs` (Node `node:test`, no deps) |
| `data/` | Runtime data (DB, uploaded PDFs, figures). Git-ignored. |

## Rules that matter

- **Licence: MIT.** Only add permissively licensed dependencies (no GPL/AGPL); record them in `THIRD_PARTY_NOTICES.md`.
  Test-only tools go in `requirements-dev.txt`. PyMuPDF (AGPL) was removed on purpose — do not reintroduce it.
- **PDFs are untrusted.** Validate (extension, MIME, `%PDF` magic, size, page count, encryption). Store under
  random names. Sanitize extracted text (`pdf_common.sanitize_text`). The frontend must render all model and PDF
  text through the escaping Markdown renderer in `static/core.js` — never `innerHTML` raw strings.
  The CSP in `app.py` forbids inline scripts and external origins; keep it that way.
- **Prompt injection:** lecture text is wrapped in tags and the system prompt says it is data. Keep that.
- **Secrets:** the API key lives only in the OS credential store (`credentials.py`) or an `ANTHROPIC_API_KEY` env var.
  Never put it in SQLite, files, logs, URLs, browser storage or any API response (`/api/ai/status` returns booleans
  only; the key field is a `SecretStr`; the 422 handler never echoes input). `test_key_never_appears_*` and the
  browser setup test enforce this. Tests must never touch the real keyring (see `tests/conftest.py`). Do not enable
  `ANTHROPIC_LOG=debug` when diagnosing with a real key.
- **Request guard (all routes):** `Host` must be 127.0.0.1 / localhost / [::1] (DNS-rebinding defence); POST/PUT/
  PATCH/DELETE with a foreign or `null` Origin/Referer get 403. Keep `Referrer-Policy: same-origin`, because
  `no-referrer` makes browsers send `Origin: null` on our own requests. Tests use `base_url=BASE_URL`.
- **Model:** default `claude-sonnet-5-5` (chosen for cost; env `AITUTOR_MODEL`, e.g. `claude-opus-5-5`).
  Control depth with `output_config.effort` (we send `medium`). Do not send `thinking: disabled`,
  `budget_tokens`, `temperature`, forced `tool_choice`, or assistant prefill — they 400 on Sonnet/Opus 5.5. Requests go through `client.beta.messages.stream` with
  `betas=["server-side-fallback-2026-07-01"], fallbacks="default"`.
- **Caching:** for lecture-scoped calls the whole lecture is a system block with `cache_control`; keep that
  block byte-stable (no timestamps / per-request data in it). Per-turn settings go in the user turn.
- **Reliability:** chat messages are saved only after a successful answer; failures stream an
  `{"type":"error"}` event the UI shows with a retry button. Document processing failures set
  `status='failed'` with an error message; stuck jobs are re-queued at startup.
- **Every paid call** must call `usage.check_budget` first and `usage.record` after.
- **Schema changes** go in a new function appended to `db.MIGRATIONS`, additive only (add columns/tables; never drop
  or rewrite user data). Existing databases are backed up automatically before upgrading.
- **Flashcards:** AI cards are always saved as `draft`; only `accept` schedules them. Editing a card changes content
  only (never ease/interval/due/repetitions or review rows). Generation sends one lecture's selected pages only,
  and auto-generation runs once per upload (`documents.autogen_status`), never on re-process or page views.
- **UI:** use the shared helpers (`emptyState`, `loadingEl`, `withBusy`, `plural`, `icon`, `stat(value, label, href,
  {icon, tone})`) and the CSS tokens in `style.css`. The `[hidden]` attribute is forced to `display:none`.
- **Sizes in `rem` only** (px only for hairlines, shadows and `@media` breakpoints) so Display → Text size scales the
  whole UI; `test_frontend.py` enforces this. New colours must be added to both the light `:root` and the dark
  blocks and keep ≥ 4.5:1 contrast — `test_text_colours_meet_wcag_aa` checks the token pairs.
- **Never put `overflow` on `.sidebar`** — it clips the Display panel. Keep the panel inside the sidebar width.
  `test_browser.py` fails if the panel or any of its controls is cut off.
- Citations format the model is told to use: `[Lecture 4: Testing, p. 12]`; the frontend turns these into
  clickable chips that open the page preview. If you change one side, change the other.

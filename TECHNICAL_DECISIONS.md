# Technical decisions

Each entry: the choice, why, and what would make us revisit it.

## Stack

| Area | Choice | Why | Revisit if |
|---|---|---|---|
| Language | Python ≥ 3.11 (dependency minimum); test suite verified on 3.12.16 and 3.15.0 (development version) on 2026-12-01; other versions untested | Good PDF tooling (PDFium via pypdfium2), first-party Anthropic SDK, simple local run | Need a packaged desktop app (consider Tauri/Electron shell) |
| Web framework | FastAPI + Uvicorn | Typed request models (pydantic), streaming responses, easy TestClient | — |
| Frontend | Vanilla JS SPA in `aitutor/static`, no build step; one CSS file with design tokens (light/dark) | Zero toolchain, small, strict CSP possible (no inline scripts, no CDNs) | UI grows past ~3k lines → consider a framework with a build (now ~1.6k lines of JS) |
| Storage | SQLite (WAL) in `data/aitutor.db`, files on disk in `data/files`; `data/` sits next to `aitutor/` (fixed, not the working directory; `AITUTOR_DATA_DIR` overrides) | Local-first, single file, zero ops; anchoring means starting the app from another folder never opens an empty library | Multi-device sync is wanted |
| Search | SQLite FTS5 (porter stemmer, bm25) | Built in, fast, no extra service; good enough for lecture-sized corpora | Paraphrase-style questions miss too often → add embeddings (see roadmap) |
| PDF parsing | PDFium via `pypdfium2` + Pillow (only engine since 2026-12-01; PyMuPDF removed) | Permissive licences (Apache-2.0/BSD, MIT-CMU) so the project can be MIT; per-character fonts and positions, images, rendering | Text extraction too slow for very large documents → optimise `_read_chars` (bulk text, per-object caching) |
| OCR | `pytesseract` → externally installed Tesseract, only if present (`AITUTOR_TESSERACT_CMD`) | No heavy dependency by default; scanned pages are flagged `needs_ocr` otherwise | — |
| LLM | Anthropic Messages API, `claude-sonnet-5-5`, effort `medium` | Half Opus 5.5's price, capable enough for tutoring; switched from Opus 5.5 on 2026-11-30 at the user's request to cut cost | Answers/cards too weak → `AITUTOR_MODEL=claude-opus-5-5`; costs still high → `AITUTOR_EFFORT=low` |
| SRS | SM-2 (four-button Anki-style variant) | Simple, well understood, easy to test as pure functions | Want better retention modelling → FSRS (`srs.py` is isolated so it can be swapped) |

## Design decisions

- **Grounding strategy.** Lecture-scoped chat sends the *whole lecture* (all pages, tagged with page numbers)
  as a prompt-cached system block when it fits under `AITUTOR_FULL_CONTEXT_TOKENS` (120k est.). This gives the
  best answers and makes follow-ups cheap (cache reads ≈5% of input price). Course/library scope, or very
  large lectures, use FTS5 retrieval of the top ~10 chunks per question instead.
- **Citations as text convention, not the API citations feature.** The model cites `[Lecture N: Title, p. X]`
  from the page tags. Simpler, works with retrieval excerpts and cached full text alike, and the UI parses it
  into clickable chips. Trade-off: not machine-verified; the API's document citations could be adopted later.
- **"Beyond the lecture" marking** is enforced by the system prompt (`**Beyond the lecture:**` heading); the
  UI highlights that heading so outside material is visually distinct.
- **Mode / depth per turn** go into the user turn (inside `<tutor_settings>`), not the system prompt, so the
  cached prefix stays stable when the student switches modes.
- **Chunking** never crosses pages (exact citations) and never splits fenced code unless a single block
  exceeds the limit (then it is re-fenced per part).
- **Code extraction**: lines whose spans are ≥60% monospace are grouped into fenced blocks; indentation is
  rebuilt from x-offsets; a language is guessed heuristically for highlighting.
- **Flashcard generation** uses structured outputs (`output_config.format` JSON schema with `card_type` and
  `topic`). Generated cards are saved as `draft` and are not scheduled until accepted. *(Revised 2026-11-30.)*
  - **Only one lecture, only the needed pages** are sent: whole lecture (capped at `AITUTOR_CARDGEN_MAX_TOKENS`,
    default 60k est. tokens, by whole pages), a page range, or the pages FTS5 matches for chosen topics. The page
    text is a prompt-cached system block; difficulty/topics/existing questions go in the user turn.
  - **Grounding:** the prompt forbids facts not on the pages and allows returning fewer cards than asked; a
    `source_page` that wasn't in the material is dropped rather than shown as a citation.
  - **Duplicates are stopped twice:** existing card questions (active, drafts and rejected) are listed in the
    prompt, and the server filters near-duplicates on insert and again on accept. Detection = normalised question
    (lowercase, filler words removed, singular) compared by token Jaccard ≥ 0.8, or containment of a ≥3-word
    question in one at most twice as long. Cheap, deterministic, no embeddings needed; may miss paraphrases with
    different vocabulary. Manual adds get a 409 with the similar card and can be forced.
  - **Rejected drafts are remembered** (`card_rejections`) per lecture so they are not suggested again.
- **Automatic generation** is off by default and opt-in (Flashcards → Automatic card suggestions). The decision is
  recorded per document at upload time (`autogen_status='pending'`); the ingest worker runs it once after
  processing. Re-processing, restarts and page views never regenerate; failures are shown on the PDF with a
  retry. Rationale: predictable cost, no duplicate batches, and drafts still need the user's check.
- **Editing preserves history:** card edits touch content columns only; schedule fields and `reviews` rows are
  never modified (covered by a test).
- **Migrations:** `PRAGMA user_version` + an append-only list of additive migration functions; an existing database
  is copied to `data/backups/` with SQLite's backup API before the first upgrade. Chosen over an ORM/migration
  tool to avoid new dependencies.
- **Review buttons** keep SM-2's four ratings but use plain labels: Didn't know (again) / Hard / Knew it (good) /
  Easy, each showing when the card will come back.
- **"Study now"** reviews of not-yet-due cards are recorded (they count toward stats) but don't change the
  schedule; due cards reviewed in study-now are scheduled normally.
- **Budget caps** are checked *before* each paid call (monthly and per browser session; 0 = no cap). A call
  in flight can overshoot by one request's cost.
- **Failure handling**: SDK retries (3) cover 429/5xx/timeouts; remaining errors map to friendly `LLMError`
  messages with a `retryable` flag. Chat turns persist only on success, so retry never duplicates.
- **Refusal fallback**: requests use the server-side fallback beta (`fallbacks: "default"`).
- **Security**: strict CSP (`default-src 'self'`), uploads stored under UUID names, original bytes of
  embedded images are never served (re-encoded to PNG), server binds to 127.0.0.1 only.
- **Visual design (2026-12-01):** indigo/violet primary with teal, amber, coral, violet and green accents; gradient
  sidebar and hero banner; coloured icon tiles. Replaced the earlier neutral look at the user's request ("too
  plain"). Layout widened to 92rem with a left sidebar (top bar under 900px) so pages fill the screen instead of
  leaving large margins; decks are a responsive tile grid. Icons are inline SVG built with DOM APIs (CSP-safe, no
  icon font or CDN).
- **Accessibility settings:** a Display panel offers Light / Dark / Auto (follow OS) and text size 85–150% in 5%
  steps. `prefs.js` runs blocking in `<head>` so the choice applies before first paint (no flash). Text size is a
  `--text-scale` multiplier on the root font size and every size is in `rem`, so the whole layout scales, not just
  text. Preferences live in `localStorage` (per-browser convenience, guarded for private mode) — not in the DB,
  because they belong to the device/browser rather than the study data.
- **Contrast is tested, not eyeballed:** `test_frontend.py` computes WCAG contrast for the key token pairs in both
  themes (≥ 4.5:1) and for white text on the hero/sidebar gradients. It caught four light-theme pairs at 4.4–4.47
  and the hero's last gradient stop at 3.85, which were darkened.
- **API key storage (2026-12-01):** entered once in the app, validated, then stored in **Windows Credential Manager**
  via `keyring` (the one new dependency; encrypted per Windows user by the OS). Rejected alternatives: SQLite or a
  config file (plaintext at rest, easy to commit by accident), browser storage (readable by page scripts), and
  hand-written `ctypes` calls to CredWrite/DPAPI (no dependency, but ~60 lines of low-level code to maintain).
  `ANTHROPIC_API_KEY` in the environment still wins, for development/CI, and then can't be removed from the UI.
- **Key validation is free:** `client.models.retrieve(<configured model>)` proves the key authenticates *and* can use
  the configured model, without billing tokens. Errors map to fixed, friendly messages; exception text is never
  echoed (it could contain request details).
- **The key never comes back:** status endpoints return `configured/source/verified_at/can_remove` only, not even
  the last 4 characters. Pydantic `SecretStr` + a custom 422 handler stop validation errors reflecting the value;
  `/api/ai/*` responses are `Cache-Control: no-store`; the password field is cleared after submit.
- **Request guard for the whole app:** a Host allow-list (127.0.0.1, localhost, [::1]) blocks DNS rebinding, and
  unsafe methods require a same-origin `Origin`/`Referer` (requests with neither come from local scripts/tests and
  are allowed). `Referrer-Policy` changed from `no-referrer` to `same-origin`, because with `no-referrer` Chrome sends
  `Origin: null` even for same-origin POSTs; still nothing is leaked to other sites. CSP gained `form-action 'self'`.
- **Sidebar never sets `overflow`** (2026-12-01): the Display panel pops out of the sidebar, and any `overflow`
  value (even `overflow-y` alone) also clips horizontally. The panel is sized to the Display button's width
  (`left: 0; right: 0`) so it stays inside the sidebar at every text size; on screens under 900px it drops down from
  the top bar instead.
- **Layout bugs are tested in a real browser:** `tests/test_browser.py` starts the app on a temp database, opens
  headless Chrome/Edge with a DevTools port and runs `tests/browser/display_panel.mjs` (Node's built-in WebSocket,
  no Playwright/npm). It measures real element boxes, which unit tests can't. Skipped when no browser/Node exists.
- **JS tests without a toolchain:** Node's built-in `node:test` + `vm` sandboxes load the real static files with
  small fakes (no npm, no jsdom). `pytest` runs them when Node is available.
- **Time studied** = max(review time, foreground app heartbeat time) per day.
- **PDF engine migration (2026-12-01, phase 1).** Goal: an MIT-licensable project; PyMuPDF is AGPL/commercial.
  Chosen: **pypdfium2 alone** (text, fonts, positions, images, previews) + Pillow; OCR optional via pytesseract and an
  externally installed Tesseract; ReportLab for synthetic test PDFs only. Rejected: pdfplumber/pdfminer.six (about 5x
  slower than PDFium text, 1.9 GB peak on 400 pages unless pages are closed, collapses aligned spaces in code, adds
  `cryptography`) and qpdf repair (not needed for now). **Completed 2026-12-01:** after the reference-output step,
  PDFium became the only engine; PyMuPDF and the `AITUTOR_PDF_ENGINE` switch were removed and the project licensed MIT.
  - **Text:** real characters only (PDFium's generated spaces/newlines ignored); characters outside the BMP (emoji,
    math alphanumerics) arrive as two UTF-16 surrogate halves on Windows and are joined per index (a whole-page
    string was rejected: its index alignment differs where wchar_t is 32-bit); lone halves are dropped. Rows by
    baseline (±0.5 em), split at gaps > 3 em, or > 1 em when the row above/below has whitespace at the same x (a
    column gutter), never inside monospace runs; paragraph blocks when the vertical gap > 0.9 em and lines overlap
    horizontally; word spaces from gaps > 0.15 em.
  - **Reading order (2026-12-01 fix):** recursive XY-cut over paragraph blocks: columns first (each column read top
    to bottom), else horizontal bands (full-width title / columns / footer); a group of single-line cells whose tops
    line up is read row by row (tables). Known limit: tightly spaced tables whose cells merge into multi-line column
    blocks are read column by column (unchanged from before).
  - **Code:** a line is code when ≥ 60 % of its glyphs are monospace (descriptor FixedPitch flag, which PDFium also
    infers from equal widths, or a font-name keyword; standard Courier has no flag). PDFium merges runs of spaces, so
    aligned spacing is rebuilt as gap ÷ character width after each glyph; indentation from the pen origin.
  - **Figures:** decoded at native size with transparency by rendering the image object with a temporary
    one-pixel-per-pixel matrix (restored afterwards); duplicate placements on one page saved once (per-page, like
    PyMuPDF's image list, because the UI shows figures per page); images over `AITUTOR_MAX_PREVIEW_PIXELS` skipped.
  - **Bounded image search (2026-12-01 fix):** images are found lazily with at most 8 levels of nested forms, 50,000
    visited objects, 100 figure-sized placements and 128 MB of hashed image data per page. **Residual risk:** PDFium's
    own page loading still grows with form nesting (≈1.4 s for 1 M nested placements, tens of seconds beyond); only
    running extraction in a separate process with time/memory limits would bound that (not done; needed before
    public hosting). PyMuPDF is far slower on the same crafted files (≈300 s for 1 M placements).
  - **Settings:** `AITUTOR_MAX_PREVIEW_PIXELS` must be a whole number from 10,000 to 500,000,000; anything else stops
    the app with a clear error (it is no longer silently replaced by the default).
  - **Previews:** 110 dpi; pages that would exceed the pixel limit (default 25 MP) render at a lower dpi instead of
    allocating gigabytes. Written atomically; if Windows refuses the replace because another request is serving the
    same cached preview, that file is kept; the temporary file is always removed.
  - **Thread safety:** PDFium is not thread-safe; one `RLock` guards every call, taken per page so previews can be
    served during long extractions; PDFium objects are closed (or released) inside the lock.
  - **Damaged files:** PDFium is stricter than MuPDF (accepted 2026-12-01: no repair fallback); rejections use the
    existing friendly message. A PDF with an empty page tree is reported as unreadable rather than "no pages".
  - **Reference outputs (step 2):** PyMuPDF's results for 12 synthetic fixtures are stored as JSON so PDFium can
    still be checked against PyMuPDF after PyMuPDF is removed. Fixtures are generated in code (no PDF files in the
    repo). Exact match is required except for 3 layout fixtures where PDFium deliberately groups lines differently;
    those must keep every word, flag and figure. Fixture identity is checked with a digest of the decoded PDF streams, not
    the raw bytes: Python 3.12 and 3.15 ship different zlib builds, so ReportLab's compressed output differs while
    the content is identical.
  - **Measured on synthetic PDFs:** identical text/code/scanned/figure output to PyMuPDF on all parity fixtures;
    text extraction ≈ 15x slower than PyMuPDF (400 text-heavy pages: 9.4 s vs 0.6 s), similar memory (≈ 68 vs 61 MB);
    previews ≈ 40 % faster.
- **Open-source release (2026-12-01):** MIT licence (`LICENSE`, copyright KasGitfolio); only permissive runtime
  dependencies (listed with attributions in `THIRD_PARTY_NOTICES.md`); `requirements.txt` holds runtime packages with
  upper bounds on the next major version, `requirements-dev.txt` adds test tools (pytest, httpx, ReportLab) so they are
  never installed for users. No lockfile yet (revisit if installs break). `.env` files are deliberately not loaded:
  settings are plain environment variables, which keeps the API key out of files. CI: GitHub Actions on Windows runs
  the full suite on Python 3.12 and 3.15.

# Project status

_Last updated: 2026-12-01 (open-source release 0.1.0: MIT, PDFium engine)_

## Summary
All five original spec phases plus the UI and flashcard upgrade (Phase 6 in `ROADMAP.md`) are implemented.
115 automated tests pass (Python, JavaScript and real-browser tests). The new pages were checked in headless Chrome against a throwaway demo database
(screenshots at desktop and phone width, light and dark, plus scripted key presses through a review and the
drafts screen). **Done since:** a live run against the real Anthropic API (see the release entry; previously AI generation and chat had only
been exercised with a fake model).

## Completed
- **Backend** (`aitutor/`): FastAPI app, SQLite with FTS5, PDF ingestion (validation, text + code extraction,
  figures, scanned-page detection, optional OCR, page previews), chunking, retrieval, tutor prompts
  (5 modes × 3 depths), SM-2 scheduler, review API, dashboard stats, recap / learn-further streaming, cost ledger
  with budget caps, activity tracking, health endpoint.
- **Flashcards** (`flashcards.py`, `cards.py`): deck list with counts, card search / filters, duplicate-safe
  manual add and accept, reject with memory, edits that keep schedule and review history, AI generation
  (types, topics, difficulty, page range / topics, page citations, duplicate filtering), optional one-time
  auto-generation per uploaded PDF with status and retry, settings API.
- **Database**: versioned additive migrations with automatic backup (`data/backups/`) before upgrading.
- **Frontend** (`aitutor/static/`): redesigned dashboard; new Flashcards section (decks, deck page, card
  browser/editor, AI generator, review-before-saving drafts, auto-suggestion settings); new review session
  (reveal by click / Space, plain rating buttons with next-review time, progress, summary); lecture page uses the
  same deck panel and shows auto-suggestion status per PDF; consistent styling, dark mode, phone layouts,
  loading / empty states.
- **Tests** (`tests/`): SRS (8), chunking (7), integration (8), flashcards incl. migration safety and dashboard
  (14), generation incl. page selection and auto-generation (7) = 44.

## Verified
- `pytest`: 115 passed (includes 15 JavaScript tests and 10 headless-browser checks).
- Headless Chrome on demo data: dashboard, deck list, deck page, generate form, drafts, review, library and
  lecture pages render at 1280px and 500px wide, light and dark; review via Space and 1–4 keys advances,
  re-queues "Didn't know" cards and shows the summary; accept one / reject one / accept all suitable work.

## 2026-12-01 — look & feel and accessibility
- New theme: indigo/violet palette with accent colours, gradient sidebar and hero, icon stat tiles, deck tile grid,
  larger type and controls; layout widened (left sidebar, top bar on small screens) to fill the screen.
- Display panel (sidebar → Display): Light / Dark / Auto theme and text size 85–150%; applied before first paint,
  saved per browser; the whole layout scales with text size.
- Tests: `tests/test_frontend.py` (page wiring, every static file served, rem-only sizing, WCAG AA contrast for
  both themes and the gradients) and `tests/js/` (15 Node tests for preferences and safe Markdown).
  Full suite: **78 passed**.
- Checked in headless Chrome on demo data: dashboard, flashcards, review, Display panel in light and dark, text at
  130%, and 500px width (no horizontal overflow, no JS errors). The contrast test caught and fixed five colours.

## 2026-12-01 — Display panel fix
- **Bug:** the open Display panel was cut off on the right ("Auto", the A+ button and the end of the slider were
  hidden). Cause: `overflow-y: auto` added to `.sidebar` for very large text; any overflow value also clips
  sideways, and the panel (19rem) was wider than the sidebar.
- **Fix:** removed overflow from `.sidebar`; the panel is now exactly as wide as the Display button (stays inside the
  sidebar); A−/A+ no longer squash (`flex: none`) and the slider can shrink (`min-width: 0`) so A+ stays inside.
- **Tests:** `tests/test_browser.py` + `tests/browser/display_panel.mjs` open the real page in headless Chrome/Edge
  at 6 window sizes / text sizes (1440×900, 1280×720 at 100/130/150 %, 1024×768 at 85 %, 600×900) and assert the
  panel is inside the window and the sidebar, every control is inside the panel, the buttons stay round, and the
  theme / text-size / Escape controls work. Verified to fail when either bug is put back.

## 2026-12-01 — API key setup
- No more PowerShell step: first launch shows a welcome screen; the key is validated (free Models API call) and
  stored in Windows Credential Manager (`keyring`); later launches go straight to the dashboard. Settings page shows
  Connected / Not connected and offers Replace / Remove. `ANTHROPIC_API_KEY` still works and takes precedence.
- Security: key never in browser storage, URLs, SQLite, files, logs or responses; app-wide Host allow-list and
  same-origin check; `SecretStr` + non-echoing 422 handler; `no-store` on `/api/ai/*`.
- Tests: `tests/test_api_key.py` (27) and the browser setup flow in `tests/test_browser.py` (6). A canary key is
  pushed through every success/error path and asserted absent from all responses, headers, logs and data files.
  The real Windows Credential Manager was exercised with a throwaway entry (never a real key).
- GitHub readiness: `.gitignore` keeps `data/`, databases and `.env*` out (but keeps `.env.example`); repo scanned,
  no key-like strings; test fixtures use an obviously fake `sk-ant-test-` prefix so GitHub secret scanning won't flag them.
- **Not yet verified:** a real key has not been tried yet. Restart the app, enter your key on the
  welcome screen, then ask the tutor one question.

## 2026-12-01 — GitHub preparation
- `.gitignore` hardened (all PDFs except `sample_data/`, more database/backup/secret/temp/OS/editor patterns);
  `.gitattributes` added (LF in Git, binary types marked); README renamed to "Program Study Tutor" with
  requirements, clone step, data note and "no licence chosen yet".
- Git initialised on `main` (identity: GitHub noreply email). Initial commit `ae2574e` pushed to the **private**
  repo `KasGitfolio/program-study-tutor`. Licence to be decided before the repo is made public.
- Python support checked: all 115 tests pass on 3.12.16 and 3.15.0. The README states the dependency minimum
  (3.11 or newer) and names only the versions actually tested.
  Model ID `claude-sonnet-5-5` and the README prices ($2/$10 Sonnet 5.5, $4/$20 Opus 5.5) match Anthropic's
  pricing and models pages as of 2026-12-01. Note: `requirements.txt` uses `>=` only, so a fresh install got
  PyMuPDF 2.2 while the dev venv has 1.28.2 (tests pass on both).

## 2026-12-01 — PDF engine migration, phase 1
- New `aitutor/pdf_pdfium.py`: PDFium engine (pypdfium2 5.15.2 + Pillow 13.0.0; optional OCR via pytesseract 0.3.13
  and an external Tesseract) behind `AITUTOR_PDF_ENGINE=pdfium`. **PyMuPDF remains installed and the default.**
  New settings: `AITUTOR_TESSERACT_CMD`, `AITUTOR_MAX_PREVIEW_PIXELS`; `/api/health` reports `pdf_engine`.
- Tests: `tests/fakes.make_pdf` rebuilt with ReportLab 5.1.3 (test-only); new `tests/pdf_fixtures.py` and
  `tests/test_pdf_pdfium.py` (36 tests + 1 OCR test skipped without Tesseract). Full suite on the PyMuPDF default:
  151 passed, 1 skipped; full suite with `AITUTOR_PDF_ENGINE=pdfium`: 151 passed, 1 skipped.
- Known compromises: text extraction ≈ 15x slower than PyMuPDF; stricter with damaged files; OCR path untested here
  (no Tesseract installed). Next: phases 2–5 in `ROADMAP.md` (each needs approval).

## 2026-12-01 — PDFium phase 1 bug fixes (after code review)
- B1: emoji / math symbols outside the BMP no longer break documents (surrogate halves joined; lone halves dropped).
- B2/B3: reading order by recursive XY-cut (columns with several paragraphs, title/columns/footer, spaced tables by
  row); narrow column gutters (> 1 em, confirmed by the neighbouring row) split lines.
- R1: bounded image search (form depth 8, 50k objects, 100 candidates, 128 MB hashed per page). Residual: PDFium's
  own page load still grows with form nesting; needs process isolation before public hosting.
- B4: concurrent preview creation safe on Windows; temp files always removed. B5: `AITUTOR_MAX_PREVIEW_PIXELS`
  validated (10,000–500,000,000). R8: tests cannot use the real `data/` folder, even at collection time or with an
  explicit path (`tests/conftest.py` guard + `tests/test_data_guard.py`). B6: unused import removed.
- Tests: full suite 185 passed, 1 skipped (real OCR) with the PyMuPDF default and with `AITUTOR_PDF_ENGINE=pdfium`.

## 2026-12-01 — PDFium migration step 2: PyMuPDF reference outputs
- Release direction confirmed: MIT licence (copyright KasGitfolio) via the PDFium migration; LICENSE added later.
- `tests/reference/pymupdf_reference.json` preserves PyMuPDF 1.28.2's results (text, code/scanned flags, figures,
  110-dpi preview sizes) for 12 synthetic fixtures defined in code (`tests/reference_fixtures.py`); regenerated with
  `python -m tests.reference.generate_pymupdf_reference` (needs PyMuPDF; deterministic, byte-identical on re-run).
- `tests/test_pdf_reference.py` (37 tests, no PyMuPDF import): PDFium matches PyMuPDF exactly on 9 fixtures; on 3
  layout fixtures (multi-paragraph columns, narrow gutter, spaced table) all words, flags and figures match and only
  line grouping differs (documented per fixture). Full suite: 222 passed, 1 skipped on both engines.

## 2026-12-01 — Open-source release 0.1.0
- PDFium is the only PDF engine; PyMuPDF (AGPL) and the `AITUTOR_PDF_ENGINE` switch removed; shared helpers moved to
  `aitutor/pdf_common.py`. Licensed MIT (`LICENSE`), with `THIRD_PARTY_NOTICES.md`, `SECURITY.md`, `CONTRIBUTING.md`.
- `requirements.txt` (runtime, capped) / `requirements-dev.txt` (tests); default data folder anchored to the app
  folder; app renamed "Program Study Tutor" in the UI; README rewritten for new users (install, API key,
  configuration, OCR, data/backups/privacy, limitations, troubleshooting); `.env.example` is a documented reference.
- Verification: full suite without PyMuPDF installed; 12 PyMuPDF reference comparisons; clean clone + fresh Python
  3.12 install + real server run with synthetic PDFs over HTTP; GitHub Actions CI on Windows. The clean-clone run found that
  fixture byte checks differ between Python 3.12 and 3.15 (different zlib); they now compare decoded content.
- **Live AI check (2026-12-01, real API key, synthetic lecture, throwaway library):** tutor chat answered with a correct
  page citation, 3 AI flashcard drafts with page references, recap generated, usage recorded; 8/8 checks, $0.028.
  Fixed the session-budget message: a session is a browser tab, so reloading does not start a new one.
- **Still open:** the numbers-only comparison on real lecture PDFs (script ready); OCR with a real Tesseract install.

## Not verified yet / known gaps
- Very large text (140–150%) on a short screen (≈720px tall): the panel fits (tested), but the sidebar's nav links
  plus the Display button could exceed the window height on even shorter screens; the sidebar deliberately does not
  scroll (that clipped the panel). If needed, make only the nav list scroll.
- Real Claude API calls: card quality and citation accuracy on a real lecture PDF, prompt cache hits,
  structured-output generation, fallback beta.
- Duplicate detection is word-based: paraphrases using different words can slip through (you still review drafts).
- Headless Chrome can't render narrower than 500px, so true phone widths (360–400px) were not screenshotted.
- OCR path untested with a real Tesseract install.
- An `ant auth login` profile (without a saved key or env var) still works for API calls, but the app reports
  "Not connected"; entering a key in Settings is the supported path.
- Budget caps are checked before a call; one in-flight call can overshoot slightly.

## Next steps
1. Start the app (the database upgrade + backup happen automatically), set `ANTHROPIC_API_KEY`, open a lecture's
   Flashcards tab → "Generate with AI", and check the drafts' quality and page citations.
2. Decide whether to turn on Flashcards → Automatic card suggestions.
3. Consider the new "Outstanding" items in `ROADMAP.md` (undo last rating, topic list suggestions).

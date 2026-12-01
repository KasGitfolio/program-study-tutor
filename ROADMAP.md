# Roadmap

Goal: a personal study tutor for software-engineering lectures that helps review material already seen,
learn beyond it, and keep knowledge from fading — everything anchored to uploaded PDFs.

Legend: ✅ done · 🟡 partial · ⬜ not started

## Phase 1 — MVP ✅
- ✅ Course → Lecture → PDF library, SE-area tags, keyword + tag search (lecture titles and slide text)
- ✅ PDF upload (multi-file) with extension / MIME / magic-byte / size / page-count / encryption checks
- ✅ Per-page text extraction with page numbers; code blocks kept as fenced, indented, highlighted code
- ✅ Chunking + FTS5 index; processing status; re-process; delete with all derived data
- ✅ Grounded tutor chat (lecture / course / library scope) with page citations and explicit
  "Beyond the lecture" marking; streaming; per-scope history
- ✅ Modes: explain, Socratic, quiz me, summarize, go deeper

## Phase 2 — Flashcards ✅
- ✅ Auto-generate from a lecture → drafts the user edits and accepts
- ✅ Manual cards; decks by lecture, course or tag; each card links to its source page
- ✅ SM-2 scheduling with again / hard / good / easy
- ✅ Review session: due queue, keyboard shortcuts, interval preview, "study now" extra practice

## Phase 3 — Dashboard ✅
- ✅ Due today + 7-day forecast, streak, minutes studied, reviews per day
- ✅ Retention estimate per lecture / course / tag, weak areas highlighted
- ✅ Recently studied with "resume", quick actions

## Phase 4 — Refresh & learn further ✅
- ✅ One-page recap per lecture with "last reviewed" date
- ✅ Learn-further page (related concepts, next topics, exercises, reading), clearly marked as outside material
- ✅ Depth levels (beginner / intermediate / advanced) for chat, cards, recaps

## Phase 5 — Polish 🟡
- 🟡 OCR: scanned pages detected and flagged; OCR runs when Tesseract is installed (not yet tested with a
  real Tesseract install)
- 🟡 Diagram extraction: embedded raster figures extracted; page previews rendered for every page.
  Vector-drawn diagrams are only visible via the page preview, not extracted separately.
- ✅ Cost dashboard: per-call token + cost ledger, cache-read tracking, monthly and per-session caps
- ✅ Tests: SRS, chunking, upload → index → tutor answer integration (fake LLM)

## Phase 6 — UI & flashcard experience ✅ (2026-11-30)
- ✅ Calm, consistent visual design: shared colour/spacing tokens, one button and card style, light + dark,
  phone-width layouts, loading / saving / empty states everywhere
- ✅ Dashboard: "Start reviewing" hero, due / total / decks / drafts / streak, continue-studying list with due
  counts, this-week activity, 7-day forecast; detailed retention folded into "Progress details"
- ✅ Flashcards section: all decks with course, card / due / new / draft counts, search and filters; deck page to
  browse (search, filter by new / due / scheduled), add, edit (history kept), delete with confirmation
- ✅ AI generation: concept / definition / process / example / fact / comparison / code cards, grounded in the
  pages sent, page citation per card, basic / intermediate / advanced, whole lecture / page range / topics,
  duplicate filtering against existing, draft and rejected cards
- ✅ Optional automatic suggestions for newly uploaded PDFs (once per upload, configurable count + difficulty)
- ✅ Review-before-saving: preview, edit, accept / reject individually, "Accept all suitable", duplicate warnings
- ✅ Review session: one card at a time, click or Space to reveal, plain-language rating buttons with next-review
  time, progress bar with cards left, end-of-session summary with missed cards
- ✅ Safe schema migration with automatic backup

## Phase 7 — Look & feel and accessibility ✅ (2026-12-01)
- ✅ More engaging theme: indigo/violet palette with accent colours, gradient sidebar and hero, coloured stat tiles
  with icons, deck tiles with progress bars, larger cards and type
- ✅ Wider layout that fills the screen (sidebar navigation; top bar on small screens)
- ✅ Display panel: Light / Dark / Auto theme switch and a text-size control (85–150%) that scales the whole UI
- ✅ Tests: JS unit tests (preferences, safe Markdown), page wiring, rem-only sizing, WCAG AA contrast in both themes
- ✅ Fix: Display panel no longer cut off; real-browser layout test guards it (6 window / text sizes)

## Phase 8 — API key setup ✅ (2026-12-01)
- ✅ Welcome screen on first launch: password field, Connect, free validation, saved to Windows Credential Manager
- ✅ Settings page: connection status (never the key), replace / remove; banner links to Settings when not connected
- ✅ App-wide request guard (Host allow-list + same-origin check) against DNS rebinding and cross-site requests
- ✅ Tests: setup, valid/invalid key, restart, replace/remove, env precedence, CSRF/Host, leak canary across
  responses/logs/DB, real keyring round-trip, and a real-browser setup flow

## Outstanding / ideas (not started)
- ⬜ High-contrast theme option and a dyslexia-friendly font option in the Display panel
- ⬜ Semantic duplicate detection (embeddings) for paraphrases with different wording
- ⬜ Undo for the last review rating / last rejected draft
- ⬜ Move cards between decks; course-level decks that aren't tied to one lecture
- ⬜ Suggest a topic list for a lecture (from slide headings) to pick from when generating
- ⬜ Semantic search with embeddings (hybrid with FTS5) for paraphrased questions
- ⬜ FSRS scheduler as an option (SM-2 is isolated in `srs.py`)
- ⬜ Verified citations via the API's document citations feature
- ⬜ Image understanding: send slide images / diagrams to the model for diagram questions
- ⬜ Export / import (Anki deck export, DB backup)
- ⬜ Cards generated from a chat answer ("make a card from this")
- 🟡 Browser end-to-end tests: `tests/test_browser.py` covers the Display panel (headless Chrome/Edge via CDP, no
  new dependencies); extend the same approach to review, drafts and generation flows
- ⬜ Packaging (one-click launcher / desktop shell)

## Phase 9 — Permissive PDF engine (for an MIT licence) 🟡
- ✅ Phase 1 (2026-12-01): PDFium engine (pypdfium2 + Pillow, optional pytesseract OCR) behind
  `AITUTOR_PDF_ENGINE=pdfium`; test fixtures built with ReportLab; new engine tests incl. parity with PyMuPDF
- ✅ Step 2 (2026-12-01): PyMuPDF reference outputs preserved for 12 synthetic fixtures + comparison tests that
  keep working after PyMuPDF is removed
- ⬜ Phase 2: more synthetic/sample fixtures (e.g. the planned `sample_data/` lectures) and edge cases
- ⬜ Phase 3: local, numbers-only comparison on the owner's own lecture PDFs (no text leaves the machine)
- ⬜ Phase 4: switch the default to PDFium, remove PyMuPDF, dependency caps + lockfile, `THIRD_PARTY_NOTICES.md`
- ⬜ Phase 5: choose the MIT licence and make the repository public (separate approval)

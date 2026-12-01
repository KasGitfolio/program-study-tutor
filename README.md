# Program Study Tutor

A local-first study tutor for software-engineering lectures. Upload your lecture PDFs, then:

- **Ask the tutor:** answers are grounded in your slides with page citations. Click a citation to see the
  slide. Anything outside your material is labeled "Beyond the lecture". Modes: explain, Socratic, quiz,
  summarize, go deeper.
- **Flashcards:** generate them from a lecture, edit and accept them, then review with SM-2 spaced repetition.
- **Dashboard:** cards due, 7-day forecast, streak, study time, and retention by lecture, course and topic.
- **Refresh / learn further:** a one-page recap per lecture, plus suggestions for what to learn next.

All data stays on your machine (`data/`). The only thing sent out is the lecture text needed for each
request to the Anthropic API.

## Requirements

- Python 3.11 or newer is required by the dependencies. Python 3.12.16 and 3.15.0 have been tested; other versions have not been tested.
- An [Anthropic API key](https://console.anthropic.com/settings/keys) for the AI features (you pay for your own usage)
- Optional: Node.js (JavaScript tests), Chrome or Edge (browser tests), Tesseract (OCR for scanned PDFs)

## Setup (Windows PowerShell)

```powershell
git clone https://github.com/KasGitfolio/program-study-tutor.git
cd program-study-tutor
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m aitutor
```

Open http://127.0.0.1:8765. On first launch a welcome screen asks for your **Anthropic API key**
(create one in the [Anthropic Console](https://console.anthropic.com/settings/keys)). Paste it and press
**Connect**: the app checks it with a free request to Anthropic and stores it in **Windows Credential Manager**.
Next time the app opens straight to the dashboard. Replace or remove the key any time under **Settings**.

Your key is never stored in the browser, in the database, in files or in logs, and the app never sends it back to
the page; Settings only shows whether the AI is connected. (Advanced: an `ANTHROPIC_API_KEY` environment
variable, if set, takes precedence over the saved key.)

Other settings (model, effort, limits, budgets) are environment variables listed in `.env.example`.

**Optional OCR for scanned PDFs:** install [Tesseract](https://github.com/UB-Mannheim/tesseract/wiki),
set `TESSDATA_PREFIX` to its `tessdata` folder, restart, and click **Re-process** on the flagged PDF.

**PDF engine (being evaluated):** PDFs are read with PyMuPDF by default. A permissively licensed engine based on
PDFium can be tried with `AITUTOR_PDF_ENGINE=pdfium`. With it, OCR uses the same Tesseract install through
`pytesseract`; if `tesseract.exe` is not on `PATH` or in `C:\Program Files\Tesseract-OCR`, set
`AITUTOR_TESSERACT_CMD` to its full path. The app works without Tesseract; scanned pages are then flagged.

## Display settings

Click **Display** at the bottom of the sidebar (top-right on small screens) to switch between **Light**, **Dark**
and **Auto** (follows your operating system), and to make text larger or smaller (85–150%). The whole layout
scales with the text. Settings are saved in your browser.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Tests use a fake LLM and never call the API. If Node.js is installed, `pytest` also runs the JavaScript unit tests
(`node --test tests/js`), and if Chrome or Edge is installed it also runs a headless-browser layout check of the
Display panel (set `CHROME_PATH` to pick a browser; it's skipped otherwise).

## Cost

The default model is `claude-sonnet-5-5` ($2 / $10 per million input / output tokens). Lecture chats send
the whole lecture once and then read it from the prompt cache, which is much cheaper. The **Usage** page
shows tokens and cost per feature and lets you set monthly and per-session caps. To spend less, set
`AITUTOR_EFFORT=low`. For harder material, `AITUTOR_MODEL=claude-opus-5-5` ($4 / $20) gives stronger answers.

## Your data and Git

Your database, uploaded PDFs, backups and API key are never part of this repository: `data/`, databases, PDFs
(except the curated `sample_data/` folder) and `.env` files are excluded by `.gitignore`.

## Licence

No licence has been chosen yet. Until one is added, all rights are reserved.

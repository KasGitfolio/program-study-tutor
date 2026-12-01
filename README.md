# Program Study Tutor

A local study tutor for software-engineering (and other) lectures. Upload your lecture PDFs and the app turns them
into a searchable library with spaced-repetition flashcards. With your own Anthropic API key it also becomes an AI
tutor that answers questions with page citations to your slides.

Everything runs on your own computer. Your PDFs and study data stay in a local folder; the only thing sent over the
internet is the lecture text needed for an AI request, sent directly to Anthropic with **your** API key.

![Image Alt](https://github.com/KasGitfolio/program-study-tutor/blob/main/STUDYTUTOR.png?raw=true)

## Features

**Without an API key**
- **Library:** courses, lectures and tags; upload PDFs (several at once).
- **PDF reading:** text per page with page numbers, code examples kept as formatted code blocks, figures extracted,
  page previews, detection of scanned pages.
- **Search** across all your slides.
- **Flashcards:** write your own cards, organise them in decks, and review them with spaced repetition (SM-2).
- **Dashboard:** cards due, 7-day forecast, streak, study time and retention by lecture, course and topic.
- **Display options:** light / dark / auto theme and text size from 85 % to 150 %.

**With your Anthropic API key**
- **Tutor chat** grounded in your slides, with clickable page citations
  (modes: explain, Socratic, quiz me, summarize, go deeper; beginner / intermediate / advanced).
  Anything outside your material is labelled "Beyond the lecture".
- **AI flashcards:** generate card drafts from a lecture, review and edit them, then accept the ones you want.
- **Recap** of a lecture and **Learn further** suggestions.
- **Usage page:** tokens and cost per feature, with monthly and per-session spending caps.

**Optional**
- **OCR for scanned PDFs** if you install [Tesseract](#optional-ocr-for-scanned-pdfs).

## Requirements

- **Windows 10 or 11.** (Other systems are untested; see [Limitations](#limitations).)
- **Python 3.11 or newer.** Tested with Python 3.12 and 3.15.
- **An Anthropic API key** for the AI features only. You pay Anthropic for your own usage.
- Optional: [Tesseract OCR](#optional-ocr-for-scanned-pdfs) for scanned PDFs.

## Installation (Windows)

### Quick start

1. Install **Python 3.11 or newer** from [python.org](https://www.python.org/downloads/windows/) (tick
   **"Add python.exe to PATH"** in the installer).
2. Download this project (**Code → Download ZIP** and unzip it, or `git clone` it) to a short path such as
   `C:\StudyTutor` or your Desktop.
3. Open the folder that contains `start.bat` and the `aitutor` folder, and **double-click `start.bat`**.

The first start creates a `.venv` folder and installs the dependencies (a minute or two). After that, `start.bat`
starts the app and opens **http://127.0.0.1:8765** in your browser. Keep its window open while you use the app;
close it to stop the app.

### Manual installation (PowerShell)

Run these commands **inside the project folder** (the one that contains `aitutor` and `requirements.txt`):

1. **Install Python** from [python.org](https://www.python.org/downloads/windows/) if you don't have it. In the
   installer, tick **"Add python.exe to PATH"**. Check it works in a new PowerShell window:

   ```powershell
   py --version
   ```

2. **Download the app.** Either click **Code → Download ZIP** on GitHub and unzip it, or with Git:

   ```powershell
   git clone https://github.com/KasGitfolio/program-study-tutor.git
   cd program-study-tutor
   ```

3. **Create a virtual environment and install the dependencies** (inside the app folder):

   ```powershell
   py -3 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

4. **Start the app:**

   ```powershell
   .\.venv\Scripts\python.exe -m aitutor
   ```

   Then open **http://127.0.0.1:8765** in your browser. Keep the PowerShell window open while you use the app;
   press `Ctrl+C` in it to stop the app.

Next time, only step 4 is needed (from the project folder) — or double-click `start.bat`.

## Connecting your Anthropic API key (for the AI features)

1. Create a key in the [Anthropic Console](https://console.anthropic.com/settings/keys) (this needs an Anthropic
   account with credit).
2. On first launch the app shows a welcome screen. Paste the key and press **Connect**. The app checks it with a
   free request and saves it in **Windows Credential Manager** for your Windows account.
3. You can skip this and add, replace or remove the key later under **Settings**.

Your key never leaves your computer except to call Anthropic, and it is never stored in the browser, the database,
files or logs; Settings only shows whether the AI is connected. Each person who installs the app uses **their own**
key and pays for their own usage. (Advanced: an `ANTHROPIC_API_KEY` environment variable, if set, is used instead
of the saved key.)

## Using the app

1. **Library → Add course**, then **Add lecture**.
2. Open the lecture and **upload** its PDF(s). Processing takes a few seconds per document; the lecture page shows
   the extracted pages, code blocks and figures.
3. **Tutor:** ask questions about a lecture, a course or your whole library. Click a citation such as
   `[Lecture 4: Testing, p. 12]` to see that slide.
4. **Flashcards:** add cards yourself or use **Generate with AI**; AI cards arrive as drafts that you accept or
   reject. **Review** shows the cards that are due; rate each one (Didn't know / Hard / Knew it / Easy).
5. **Dashboard** shows what is due and how you are doing. **Usage** shows AI costs and lets you set caps.

## Configuration

All settings are optional environment variables; `.env.example` lists every one with its default. The app does
**not** read `.env` files. Set a variable in the PowerShell window before starting the app:

```powershell
$env:AITUTOR_EFFORT = "low"          # cheaper AI answers
$env:AITUTOR_PORT = "8800"           # if port 8765 is already in use
.\.venv\Scripts\python.exe -m aitutor
```

To make a setting permanent use `setx AITUTOR_EFFORT low` and open a new PowerShell window.

| Variable | Default | Meaning |
|---|---|---|
| `AITUTOR_MODEL` | `claude-sonnet-5-5` | Claude model, e.g. `claude-opus-5-5` for stronger (pricier) answers |
| `AITUTOR_EFFORT` | `medium` | `low`, `medium` or `high` |
| `AITUTOR_DATA_DIR` | the `data` folder in the app folder | Where your library is stored |
| `AITUTOR_PORT` | `8765` | Port on 127.0.0.1 |
| `AITUTOR_MAX_UPLOAD_MB` / `AITUTOR_MAX_PAGES` | `50` / `600` | Upload limits per PDF |
| `AITUTOR_MONTHLY_BUDGET_USD` / `AITUTOR_SESSION_BUDGET_USD` | `20` / `2` | Default spending caps (0 = no cap) |
| `AITUTOR_TESSERACT_CMD` | auto | Path to `tesseract.exe` for OCR |
| `AITUTOR_MAX_PREVIEW_PIXELS` | `25000000` | Largest preview/figure bitmap (10,000 to 500,000,000) |

## Optional: OCR for scanned PDFs

Pages that are just images (scanned slides) have no text to read. The app flags them ("needs OCR"). To read them:

1. Install Tesseract, e.g. the [UB Mannheim Windows installer](https://github.com/UB-Mannheim/tesseract/wiki)
   (keep the default folder `C:\Program Files\Tesseract-OCR` and the English language data).
2. Restart the app. If Tesseract is installed elsewhere, set `AITUTOR_TESSERACT_CMD` to the full path of
   `tesseract.exe` first.
3. Click **Re-process** on the flagged PDF.

OCR is optional and English only; everything else works without it.

## Your data, backups and privacy

- Your library is stored in the **`data` folder inside the app folder** (or `AITUTOR_DATA_DIR`): the database
  `aitutor.db`, your uploaded PDFs (`files`), extracted figures and previews (`figures`) and automatic backups made
  before database upgrades (`backups`).
- **Back up** by copying the `data` folder while the app is stopped. **Moving** to a new version: keep (or copy
  back) the `data` folder.
- **Uninstall** by deleting the app folder (this also deletes `data` unless you moved it), and optionally remove the
  saved key under Settings first (or delete the "AITutor" entry in Windows Credential Manager).
- What is sent to Anthropic: for AI features only, the relevant lecture text (sometimes the whole lecture), your
  question or request, and recent chat history. See Anthropic's privacy policy for how API data is handled.
- The `data` folder, databases, PDFs and `.env` files are excluded from Git, so they are never uploaded if you
  work with a Git clone.

## Costs

The default model is `claude-sonnet-5-5` ($2 / $10 per million input / output tokens, as of December 2026).
Lecture chats send the whole lecture once and then read it from Anthropic's prompt cache, which is much cheaper.
The **Usage** page shows tokens and cost per feature and lets you set monthly and per-session caps. To spend less,
set `AITUTOR_EFFORT=low`; for harder material `AITUTOR_MODEL=claude-opus-5-5` ($4 / $20) gives stronger answers.
Prices can change; check Anthropic's pricing page.

## Limitations

- Built and tested on **Windows**. macOS/Linux may work (the key is stored with the system keyring) but are untested.
- **PDF only.** Scanned pages need Tesseract (English). Password-protected and damaged PDFs are rejected.
- PDF text layout is reconstructed heuristically: unusual layouts (dense tables, multi-column handouts, vertical
  text) may come out in a different order; code is detected from monospace fonts.
- **AI answers can be wrong.** Citations point to your slides so you can check them; material outside your slides is
  labelled.
- Only the Anthropic (Claude) API is supported.
- Meant for **one person on one computer**. It has no user accounts and must not be exposed to a network.

## Troubleshooting

| Problem | What to do |
|---|---|
| `py` or `python` is not recognised | Install Python from python.org with "Add python.exe to PATH", then open a new PowerShell window. |
| `.\.venv\Scripts\python.exe` is not recognised, or "No module named aitutor" | Run the commands inside the project folder (the one with `aitutor` and `requirements.txt`), and run the install steps first; or just double-click `start.bat`. |
| Installing fails with a path that is too long | Move the project to a short folder such as `C:\StudyTutor`, delete its `.venv` folder and start again. |
| Unzipped folder contains another folder | GitHub ZIPs unpack to `program-study-tutor-<version>`; open the folder that contains `start.bat`. |
| `Activate.ps1 cannot be loaded` | Not needed: the commands above call `.\.venv\Scripts\python.exe` directly. |
| Port 8765 already in use | Another copy is running, or use another port: `$env:AITUTOR_PORT = "8800"`. |
| "That doesn't look like an Anthropic API key" / key rejected | Copy the whole key from the Anthropic Console (it starts with `sk-ant-`); check it isn't revoked and the account has credit. |
| AI features say "Not connected" | Add your key under **Settings**. |
| "Budget reached" | Raise or remove the cap on the **Usage** page. |
| A PDF is "needs OCR" | It contains scanned pages; see [OCR](#optional-ocr-for-scanned-pdfs). |
| A PDF is rejected as damaged or password-protected | Open it in a PDF viewer and re-save / print it to a new PDF without a password, then upload that. |
| Could not save to the credential store | Run the app as your normal Windows user, or set `ANTHROPIC_API_KEY` for that session instead. |
| My library is empty after updating | Make sure the new version uses the same `data` folder (copy it into the new app folder or set `AITUTOR_DATA_DIR`). |

## Development

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
```

Tests use synthetic PDFs and a fake AI model: they never call the API and never touch your `data` folder. With
Node.js installed they also run the JavaScript tests; with Chrome or Edge, a headless-browser layout check. See
`CONTRIBUTING.md` and `CLAUDE.md` for the project layout and rules.

## Licence

[MIT](LICENSE) © 2026 KasGitfolio. Third-party packages are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
Security issues: see [SECURITY.md](SECURITY.md).

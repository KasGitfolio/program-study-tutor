# Contributing

Thanks for your interest! Bug reports, small fixes and documentation improvements are welcome.

## Before you start

- Open an issue to discuss larger changes first.
- By contributing, you agree that your contribution is licensed under the project's MIT License.
- Never include real lecture PDFs, personal study data or API keys in issues, commits or test files. Tests use
  synthetic PDFs generated in code (`tests/fakes.py`, `tests/pdf_fixtures.py`).

## Development setup (Windows PowerShell)

```powershell
py -3.12 -m venv .venv          # Python 3.11 or newer
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
```

The tests never call the real Anthropic API (they use a fake model) and never touch your `data` folder.
If Node.js is installed they also run the JavaScript unit tests, and with Chrome or Edge a headless-browser layout
check.

## Guidelines

- Keep the app local-first and the API key out of files, logs and the browser (see `SECURITY.md`).
- Render all model and PDF text through the escaping Markdown renderer in `aitutor/static/core.js`.
- Add or update tests with every change; database changes go in a new additive migration in `aitutor/db.py`.
- `CLAUDE.md` describes the project layout and rules in more detail.

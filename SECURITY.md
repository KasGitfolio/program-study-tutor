# Security policy

Program Study Tutor runs on your own computer and is meant for local use only: the server listens on
`127.0.0.1` and rejects requests addressed to other host names or coming from other websites.

## Reporting a vulnerability

Please **do not open a public issue** for security problems. Use GitHub's private reporting instead:
**Security → Report a vulnerability** on this repository. Include what you found, how to reproduce it and the
version (commit) you tested. You will get a reply as soon as possible.

## How secrets and data are handled

- Your Anthropic API key is stored only in Windows Credential Manager (or read from the `ANTHROPIC_API_KEY`
  environment variable). It is never written to the database, files, logs, URLs or browser storage, and the app
  never sends it back to the page.
- Your study library (database, uploaded PDFs, figures, backups) stays in the app's `data` folder on your computer.
  It is excluded from Git by `.gitignore`.
- PDFs are treated as untrusted input: they are validated, stored under random names, and only read, never executed.

## Not supported

Exposing the app to a network or the internet is not supported: it has no user accounts and assumes a single local
user. Do not run it on a public server.

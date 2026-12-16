# Changelog

## M1 — Ingestion (0.2.0)

### Added
- **Intake:** drag-and-drop of files and ZIP archives (bounded expansion: 1,000 members, 25 MB each, 1 GB total, ratio 100; nested ZIPs, encrypted members and path traversal refused); watched folders (polled every 60 s); IMAP mailboxes (read-only, every 5 min, password in the OS keychain); CSV/Excel import with automatic column mapping (Arabic, English and French headers) and a preview before commit.
- **Parsing:** magic-byte detection; PDF, DOCX, ODT, RTF, TXT, images and `.doc` (through LibreOffice when installed); hidden and tiny text separated from visible text; Tesseract OCR (`ara+eng+fra`) when the text layer is missing, poor, or uses a broken Arabic font map, with a second pass narrowed to the detected languages; parsing runs in a separate process with time and size limits.
- **Safety:** prompt-injection scan (instruction phrases, hidden text, invisible characters) that flags the document for review; de-identification per table cell before any cloud call; protected attributes kept only locally.
- **Extraction:** versioned `cv_extraction` prompt (v1) producing a validated profile with verbatim evidence for every field; evidence located back in the source text; experience totals, gaps and skill recency computed in code; a confidence score from text reliability, evidence found, model confidence and completeness; reviewer corrections fed back as guidance; response cache, so the same CV is never paid for twice.
- **Library:** duplicates by identical file, e-mail or phone (new version with a field diff), and similar names (sent to review, never merged automatically); candidates, versions and erasure (documents, corrections and cache included).
- **Persistent queue:** two phases (local text, then AI); survives restart; pause/resume; back-off retries; documents wait instead of failing when no API key, Local-only mode, the spending cap or an authentication error blocks the AI, and resume when that changes.
- **UI:** import card and queue status on the dashboard; Candidates list and profile page with clickable evidence highlighted in the original text or page image; Review Queue with side-by-side correction and duplicate resolution; sources and table-import dialogs in Settings; blind mode hides identity.
- **Evaluation:** synthetic 60-CV corpus generator (Arabic, English, French; scanned pages, tables, injection and duplicate cases) with gold labels; `make eval` writes `reports/eval_<date>.md`; `make eval-ai` adds extraction F1 when an API key is set; CI runs the evaluation and uploads the report.

### Tests
- Engine: 66 pytest tests (extraction, de-identification by cell, evidence location, queue blocking/resume/back-off/pause, failed OCR retried instead of sent on, duplicates and versions, ZIP limits, tabular import, folder and IMAP sources, erasure, corpus).
- UI: 7 Vitest tests and 10 Playwright end-to-end tests (5 new: upload to waiting state, candidates, review, sources, Arabic RTL).
- Packaged engine: one-file sidecar (127 MB) started, OCR'd an Arabic scan and parsed a DOCX inside the sandbox.

## M0 — Skeleton (0.1.0)

### Added
- **Engine (Python sidecar):** FastAPI on 127.0.0.1 with per-launch session token, stdin handshake, exit on parent loss; SQLCipher database with FTS5 and sqlite-vec loaded; numbered migrations; Argon2id master-password vault with optional "remember on this device" through the OS keychain; typed settings; audit log; AI-run ledger with token and cost accounting.
- **AI layer:** `LLMProvider` interface with an Anthropic implementation (JSON-schema structured output, prompt caching, effort per tier, refusal fallback); a policy service enforcing local-only mode, de-identification, monthly spending cap and one validation retry; versioned prompt files in `/prompts`; live connection test.
- **Privacy:** de-identification of e-mails, phone numbers (Latin and Arabic-Indic digits), URLs, IBANs and known identity values before any cloud call; untrusted content wrapped in a data block it cannot close.
- **Desktop UI:** Arabic (RTL, default) and English (LTR); light/dark/system themes; IBM Plex Sans Arabic + IBM Plex Sans bundled; vault setup/unlock; dashboard with setup checklist, AI usage and database status; settings (language, theme, local-only, blind mode flag, retention, API key, models, effort, cap, connection test, lock); Ctrl+K command palette; all ten sections in navigation with honest empty states.
- **Desktop shell (Tauri 2):** sidecar lifecycle, `engine_info` command, strict CSP, minimal capabilities, icons.
- **Tooling:** sidecar build script (PyInstaller), dev engine launcher, CI for Linux/Windows/macOS with unsigned Windows (NSIS/MSI) and macOS (DMG) installers.

### Tests
- Engine: 31 pytest tests (vault, encryption at rest, migrations, API auth, CORS, keychain-only API key, missing-keychain fallback, redaction, LLM policy, request shape, sidecar protocol).
- Packaged app: release build launched on Linux (virtual display); first run created the encrypted database and the engine exited with the app.
- UI: 5 Vitest tests, 5 Playwright end-to-end tests against the real engine (Arabic RTL first run, palette, keychain, local-only, English LTR mirroring, lock/unlock).
- Shell: 2 Rust unit tests; clippy with warnings denied.

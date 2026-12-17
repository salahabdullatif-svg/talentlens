# Changelog

## M2 — Search & cards (0.3.0)

### Added
- **Taxonomy and classification:** ISCO-08 (sub-major groups and 75 unit groups) with 66 regional job roles, 135 skills in 16 groups, 43 countries with cities and 6 regions (GCC, Levant, MENA, Maghreb, Europe, North America), 13 languages, 18 industries and the Big Four as an employer group, with Arabic, English and French labels (`/taxonomies`). A deterministic classifier assigns occupation, seniority, industries, countries (with months per country), languages (CEFR), skills (with last use) and education to every profile version; Arabic clitics and plurals are handled.
- **Index:** built in the same transaction as each profile version and removed on erasure or merge; holds only active candidates. FTS5 over Arabic-normalized text, with role and skill labels in three languages so "بايثون" finds "Python"; rebuilt automatically when the taxonomy changes.
- **Hybrid search:** structured filters in SQL, BM25 keyword ranking with Boolean syntax (AND/OR/NOT, أو/ليس/بدون, phrases, `-exclude`, `title:`, `skill:`, prefixes), optional meaning ranking with a local multilingual model (BGE-M3, int8 ONNX, downloaded only on request) through an in-memory binary shortlist and exact cosine rescoring, fused with Reciprocal Rank Fusion. Every result says why it matched. Blind mode hides names and excludes them from keyword search.
- **Natural-language search (ar/en/fr):** local rules turn a sentence into editable filter chips (roles, skills with all/any, years and ranges, seniority, fresh graduates, places with "based in" vs "worked in", languages with level, education, industries, Big Four). An optional AI reader (`nl_to_filter` v1, fast tier, de-identified, cached) is mapped back to taxonomy ids locally. Gender, age, marital status, religion, nationality, disability and pregnancy are detected, shown as ignored and never become filters.
- **Organize:** saved searches; manual tags and smart tags (a saved rule that applies automatically); pools and shortlists with bulk add from search results and per-candidate editing.
- **Candidate Intelligence Card:** `general_profile` v1 prompt (deep tier) rates six dimensions on anchored 0–4 scales with verbatim evidence; the score is computed in code from fixed, visible weights (20/20/20/10/15/15), leaving out dimensions without enough information; every quote is located in the original CV and clickable, unverified quotes are marked; executive summary, narrative, strengths and "to verify in interview" points; the candidate's name never comes back into the card. Consistency flags computed in code (overlapping roles, gaps over 6 months, sudden title jumps, skills no role supports) are shown for review and never change the score. Regenerate bypasses the cache; history is kept; "Report error" stores feedback with the AI run.
- **UI:** Search page (natural-language and Boolean modes, chips, quick filters, sort, why-matched, selection and bulk actions, saved searches, tags, pools); Intelligence card tab and tags/pools panel on the candidate page; candidate search from Ctrl+K; local model card in Settings.
- **Evaluation:** 50,000-profile synthetic generator with ground truth; 20 gold queries (10 Arabic, 10 English); `make eval` now adds the search section to `reports/eval_<date>.md`.

### Results (reports/eval_2026-12-17.md)
- Gold natural-language queries: 20/20 (Arabic 10/10, English 10/10); result sets equal the ground truth exactly.
- 50,000 profiles: worst p95 155 ms (filtered hybrid), keyword 15 ms, Boolean 9 ms, filters 118 ms; target < 500 ms. The vector part was timed with random vectors of the model's size (see Known limitations).

### Tests
- Engine: 117 pytest tests (51 new: taxonomy, classifier against ground truth, Boolean parser, cross-language and filter search, blind mode, semantic ranking with a test-only embedder, the 20 gold queries, protected-attribute guard, AI-output mapping, index cleanup on erasure, smart tags, pools, saved searches, the card's payload, score, evidence, cache, regenerate, local-only and failure paths, consistency flags).
- UI: 9 Vitest tests (2 new) and 14 Playwright end-to-end tests (4 new: Arabic natural-language search, keyword search with tags/pools/saved searches, candidate card tab, palette search).
- Packaged engine: one-file sidecar 158.6 MB (127 MB in M1; the ONNX runtime is now included, the model is not), started in 3.5 s, imported a spreadsheet, read an Arabic search locally and searched across languages.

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

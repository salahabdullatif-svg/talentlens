# TalentLens — Architecture

> Status: **Draft for approval** (pre-M0). Inputs: Master Build Prompt + accepted default answers (see `DECISIONS.md`, ADR-001…ADR-007).

## 1. Context and constraints

| Item | Value (from accepted defaults) |
|---|---|
| Users | Single user in v1; data model carries `user_id`, `sync_id`, `updated_at`, `deleted_at` everywhere so roles and sync (M8) are additive |
| Volume | ≤ 500 CVs/month, archive up to ~20,000; performance budget sized for 50,000 |
| Languages | Arabic, English first; French supported; mixed-script CVs |
| Markets | Lebanon and GCC (drives taxonomies, location normalization, PDPL / Law 81/2018 notes) |
| Cloud AI | Allowed after de-identification; Local-only mode one toggle away |
| Email | Generic IMAP first; Gmail API and Microsoft Graph later |
| Job data | None to import; 5 synthetic sample jobs ship with Demo Mode |
| Migration | Generic CSV/Excel importer with column-mapping UI |

## 2. System diagram

```mermaid
flowchart LR
  subgraph Desktop["Tauri 2 desktop process"]
    UI["React + TS UI<br/>(Vite, Tailwind, shadcn/ui,<br/>TanStack Query/Table, Recharts)"]
    RS["Rust core<br/>• sidecar lifecycle<br/>• session token<br/>• OS keychain<br/>• updater / file dialogs"]
  end

  subgraph Engine["Python 3.12 sidecar (FastAPI, 127.0.0.1 only)"]
    API["HTTP API + SSE<br/>(token-auth, RBAC guard)"]
    Q["Job queue worker<br/>(SQLite-persisted, retry/back-off)"]
    ING["Ingestion<br/>detect → extract → OCR → lang → normalize"]
    EXT["Structured extraction<br/>(LLM tool-use + Pydantic)"]
    DED["Dedup & versioning"]
    IDX["Indexing<br/>FTS5 + sqlite-vec (BGE-M3 ONNX)"]
    SCO["Scoring & matching<br/>(rubrics, deterministic math)"]
    PRIV["Privacy layer<br/>PII tokenizer · injection guard · audit"]
    LLM["LLMProvider interface<br/>Anthropic impl · response cache · cost meter"]
    REP["Reports<br/>PDF / XLSX / DOCX"]
  end

  DB[("SQLCipher DB<br/>core.db (+ identity tables)<br/>FTS5 · vec0")]
  FS[("Encrypted blob store<br/>original CV files")]
  CLOUD(["Anthropic API"])
  MAIL(["IMAP mailbox"])
  WATCH(["Watched folders"])

  UI <-- "Tauri IPC (invoke)" --> RS
  UI <-- "HTTPS-less localhost HTTP + Bearer session token" --> API
  RS -- "spawn, pass token + DB key via stdin" --> Engine
  API --> Q
  Q --> ING --> EXT --> DED --> IDX --> SCO
  EXT --> PRIV --> LLM --> CLOUD
  SCO --> PRIV
  ING --> FS
  ING & EXT & DED & IDX & SCO & REP --> DB
  MAIL --> Q
  WATCH --> Q
```

## 3. Component responsibilities

| Component | Responsibility | Notes |
|---|---|---|
| **UI (apps/desktop/src)** | All screens; RTL/LTR via `dir` + logical CSS properties; i18n (ar/en); command palette; evidence viewer | Never computes scores; never holds the DB key |
| **Rust core (apps/desktop/src-tauri)** | Starts/stops sidecar, generates per-session 256-bit token, hands `{url, token}` to the UI; signed updates through the Tauri updater when the build carries an update key (ADR-051) | Handshake over stdin, never argv/env; engine exits when stdin closes (ADR-009, ADR-016) |
| **Vault & secrets** | Argon2id(master password) → SQLCipher raw key; OS keychain (via `keyring`) for the API key and the optional remembered DB key | Wrong password = SQLCipher cannot read page 1 |
| **Engine API** | FastAPI routers per module; SSE for progress streams; token + role check middleware | Binds `127.0.0.1`, random free port, reported to Rust on stdout handshake |
| **Job queue** | `jobs` table, states `pending/running/blocked/done/failed/cancelled`, back-off 30 s × 2ⁿ (4 attempts), two phases (local text stored, then AI), blocked jobs resume when settings change (ADR-021) | Survives restart; 2 worker threads; parsing in a separate reader process (ADR-058) |
| **Ingestion** | Type sniffing (magic bytes), PyMuPDF/python-docx/odfpy/striprtf, LibreOffice-free DOC via `antiword`-style fallback or flagged; Tesseract `ara+eng+fra` OCR when text layer is missing or quality score low; sandbox limits (size, page count, timeout, subprocess) | Text-quality heuristic triggers OCR |
| **Normalization** | Arabic normalizer (alef/ya/ta-marbuta, tashkeel, tatweel, Arabic-Indic digits), language detection per block, date parsing (Arabic month names, Hijri flag) | Pure functions, heavily unit-tested |
| **Extraction** | LLM structured extraction to `CandidateProfile` schema with `source_span` per field; one retry with validation error; few-shot examples from Review Queue corrections | Deterministic derived metrics computed in code afterwards |
| **Privacy layer** | PII detection (regex + name list + extracted identity) → token replacement before any cloud call; re-attach locally; protected-attribute stripping from evaluation inputs; prompt-injection detector (hidden/tiny text, invisible chars, instruction phrases) | Single choke point: `LLMProvider` refuses un-sanitized payloads |
| **LLMProvider** | Interface `complete_structured(task, schema, inputs, model_tier)`; Anthropic implementation with prompt caching, Batches API, temperature 0; response cache keyed by hash(input, prompt_version, model); token + cost ledger; spend cap | Model names from Settings, not code |
| **Indexing/search** | FTS5 over normalized text (custom tokenizer config `unicode61 remove_diacritics 2` + pre-normalization), vec0 for embeddings (BGE-M3 ONNX, 1024-d, int8), structured filters in SQL, Reciprocal Rank Fusion | NL→filter via LLM (or rules in Local-only mode) |
| **Scoring/matching** | Rubric-based criterion scoring (0–4 BARS) by LLM; final scores and tiers computed in code; knock-out filters in SQL; pairwise tie-breaker; market-reality check by counting | Cached by (cv_version, job_version, rubric_version, model) |
| **Workflow** | Kanban pipeline per job, decision log (reason required, append-only), notes, reminders, timeline, talent re-discovery in SQL; interview kit (deep tier, protected topics removed in code) and scorecards; email drafts filled locally, sent over SMTP only with explicit approval | No automatic stage change, rejection or email |
| **Privacy and fairness** | Consent and source per candidate; voluntary self-identification (own table, read only here); retention with anonymization or deletion, daily; complete erasure and personal-data export; hash-chained audit log with verification; fairness monitor (four-fifths rule) with snapshots; blind review masking | No inferred protected attributes; a fairness warning never changes a score or a decision |
| **Talent assistant** | Retrieval in code (jobs, match results with verified quotes, coverage and pool statistics, search); local refusals beyond the data and on protected attributes; de-identified records to the deep tier; citations checked against the records | Local-only mode returns the records without an answer |
| **Backups** | Daily and on-demand `.tlbackup` archives (`VACUUM INTO` copy that stays encrypted, vault salt, manifest with SHA-256); verify; staged restore that keeps the previous data aside (ADR-050) | Never decrypts; restore proves the password before touching files |
| **Demo Mode** | Throwaway synthetic workspace with a random in-memory key, opened from the lock screen and deleted on lock (ADR-053) | Backups, restore and e-mail refused inside it |
| **Reports** | Decision memo, job description, shortlist exports (WeasyPrint PDF with Arabic shaping, openpyxl, python-docx) | Every export audited |

## 4. Data flow — one CV

1. **Arrive** (drop / watched folder / IMAP / CSV): file copied into encrypted blob store, SHA-256 computed, `documents` row + `jobs` row created. Exact-hash duplicate → linked, stop.
2. **Extract text**: native text layer; quality score (ratio of valid glyphs, words/page); below threshold → OCR. Store page-level text with character offsets.
3. **Security scan**: hidden/tiny/white text, zero-width chars, instruction-like phrases → `flags`.
4. **Normalize + detect language** per block.
5. **De-identify**: PII → tokens (`[[EMAIL_1]]`); protected attributes extracted locally into identity table.
6. **Structured extraction** (cheap model tier) → Pydantic validation → spans mapped back to original offsets → `parse_confidence`.
7. **Identity resolution**: email/phone exact, name transliteration fuzzy (Arabic↔Latin), → new candidate or new **version** with diff.
8. **Derived metrics** in code (total experience, tenure, gaps, recency).
9. **Classification** (ISCO-08 family, seniority, industry) + ESCO skill mapping.
10. **Embed + index** (FTS5, vec0).
11. **General profile score** (strong model tier, rubric) — lazily or on import per setting.
12. **Background re-match** against open jobs; notify UI over SSE.
Low `parse_confidence` → Review Queue.

## 5. Data model (core tables)

All tables: `id TEXT (ULID)`, `sync_id`, `created_at`, `updated_at`, `deleted_at`, `created_by`.

```mermaid
erDiagram
  CANDIDATE ||--o{ CANDIDATE_VERSION : has
  CANDIDATE ||--|| IDENTITY : "encrypted PII (separate table)"
  CANDIDATE_VERSION }o--|| DOCUMENT : "parsed from"
  CANDIDATE_VERSION ||--o{ EXPERIENCE : has
  CANDIDATE_VERSION ||--o{ EDUCATION : has
  CANDIDATE_VERSION ||--o{ CANDIDATE_SKILL : has
  CANDIDATE_VERSION ||--o{ CERTIFICATION : has
  CANDIDATE_VERSION ||--o{ EVIDENCE_SPAN : "every field → span"
  CANDIDATE_VERSION ||--o{ FLAG : "consistency / injection"
  CANDIDATE_SKILL }o--|| SKILL_TAXONOMY : "maps to ESCO/custom"
  JOB ||--o{ JOB_VERSION : has
  JOB_VERSION ||--o{ CRITERION : "must/nice, weight, rubric"
  MATCH }o--|| CANDIDATE_VERSION : ""
  MATCH }o--|| JOB_VERSION : ""
  MATCH ||--o{ CRITERION_SCORE : "score 0-4, evidence, confidence"
  APPLICATION }o--|| CANDIDATE : ""
  APPLICATION }o--|| JOB : "pipeline stage"
  APPLICATION ||--o{ DECISION : "who/when/why"
  AI_RUN ||--o{ CRITERION_SCORE : "model, prompt_version, tokens, cost"
  AUDIT_LOG }o--|| USER : ""
```

As built in M1 (ADR-018), a version stores the whole validated profile as JSON. M2 adds the search index derived from it in the same transaction (ADR-025): `candidate_facets`, `candidate_facet_values`, `candidate_classification`, `candidate_fts` (FTS5) and `candidate_vectors` (float32, ADR-024), plus `saved_searches`, `tags`/`candidate_tags` (smart tags carry a rule), `pools`/`pool_members`, `candidate_cards` and `ai_feedback`.

Key tables beyond the diagram: `job_profiles` and immutable `job_versions` (profile, proxy warnings, bilingual description), `match_runs` (`kind` rank or compare) and `match_results` (pre-score, per-criterion scores with evidence, tier, hidden gem), `pairwise_results` (both orders, agreed verdicts, separating criterion), `decision_memos` (recommendation, reasons, risks, evidence trail, language), `documents` (blob path, hash, mime, source, consent, retention_until), `jobs_queue`, `review_corrections` (few-shot store), `settings`, `ai_cache`, `cost_ledger`, `saved_searches`, `tags`, `candidate_fts` (FTS5), `candidate_vectors`. Workflow (M5): `applications` (one card per job and candidate, stage, position, source), `stage_events` (the decision log: reason required, append-only by trigger), `notes` (rating 1–5), `reminders`, `interview_kits` and `scorecards`, `email_templates` (built-in Arabic and English, editable) and `emails` (draft → sent/copied/failed, with who approved and when), `assistant_messages` (threads with the records each answer cited). Privacy (M6): `candidates` gains consent status, date and note, a legal hold and `anonymized_at`; `candidate_self_id` (voluntary, read only by the fairness monitor, erasure and export); `fairness_reports` (snapshots); `audit_log` gains `prev_hash` and `hash` with triggers that make it append-only. Accounts and sync (M8): `users` (role, active, key slot), `job_assignments` (hiring manager ↔ job), `workspace_meta`, `local_meta` (device id); `audit_log` gains `device` (one chain per computer); `sync_outbox`, `sync_clock` (hybrid logical clock per column), `sync_tombstones`, `sync_peers`, `sync_alias`, `sync_pending` and `sync_apply`, filled by capture triggers on 36 shared tables (ADR-056). Tags, applications and version rows take deterministic ids so that two computers creating the same thing agree.

**Protected attributes** (DOB, gender, marital status, children, religion, nationality, photo, health) live only in `identity` and are structurally unreachable from the scoring module (separate repository class, not imported by `scoring/`; enforced by an import-linter test).

## 6. Technology choices (one line each)

| Choice | Why |
|---|---|
| Tauri 2 | ~10 MB installer, low RAM, keychain + updater plugins |
| React/TS/Vite + Tailwind + shadcn/ui | Fast iteration; logical properties make RTL mirroring clean |
| Python 3.12 sidecar (FastAPI, PyInstaller) | Best parsing/OCR/NLP ecosystem; isolated from UI thread |
| SQLite + SQLCipher (via `sqlcipher3` wheels: Windows, macOS, Linux) | Single encrypted file, zero admin |
| FTS5 + sqlite-vec | Hybrid search in the same transactional store; 50k × 1024-d int8 brute-force < 100 ms |
| BGE-M3 ONNX (int8) | Strong Arabic/multilingual retrieval locally; no per-doc cost |
| Tesseract 5 (ara+eng+fra) | Open, offline, bundled traineddata |
| Anthropic Claude via `LLMProvider` | Structured tool-use output, long context, strong Arabic; swappable |
| Argon2id → SQLCipher key, wrapped in OS keychain | Password-derived, never plaintext on disk |
| Pydantic v2 + JSON Schema export | Single source of truth for engine and TS types (codegen) |
| WeasyPrint + openpyxl + python-docx | HR-standard exports with Arabic shaping |
| pytest / Vitest / Playwright | Engine logic, UI logic, E2E |
| GitHub Actions (windows-latest, macos-latest) | Build signed installers; the dev container is Linux |

## 7. Security model (summary)

- Sidecar: `127.0.0.1`, random port, Bearer session token generated by Rust per launch; CORS locked to the Tauri origin.
- DB key: Argon2id(master password, salt; 64 MiB, t=3, p=4) → 256-bit raw SQLCipher key. Only the salt and KDF parameters are on disk (`vault.json`). "Remember on this device" stores the derived key in the OS keychain; "Lock and forget" removes it. The UI locks the vault after 15 minutes without input (configurable); after five wrong passwords each attempt waits twice as long (ADR-049).
- Parsing: per-file subprocess with timeout (60 s), size cap (25 MB), page cap (40), `defusedxml`, no macros, no external entities.
- Prompt injection: CV text always passed inside a delimited data block with an explicit system rule; hidden text removed before any model sees it; the detector runs on normalized text (homoglyphs, invisible characters, spacing, leetspeak, full-width, tag characters, Base64; ADR-048) and flags the CV for a person; scoring outputs validated by schema and range; a flagged CV is shown with a banner, never silently scored.
- Backups: encrypted with the database key (never decrypted to write them); restore checks archive, checksum and password first and counts wrong passwords toward the back-off (ADR-050).
- Accounts (optional, M8): `vault.json` format 2 holds one key slot per user (the database key wrapped with AES-GCM under Argon2id of that user's password). Roles are checked by one FastAPI dependency on every router; hiring managers are limited to read routes for their assigned jobs (ADR-055).
- Sync (optional, M8): change files in a shared folder, AES-GCM under a key derived with HKDF from the database key, bound to device and sequence number; snapshots stay SQLCipher-encrypted (ADR-056).
- Audit: hash-chained, append-only log of views, exports, decisions and AI calls (ADR-044). Compliance mapping in `docs/COMPLIANCE.md`.
- Logs: structured, PII-redacted; no secrets.

## 8. Risks and mitigations

| Risk | Mitigation |
|---|---|
| SQLCipher + sqlite-vec loadable-extension packaging on Windows | **M0 result:** sqlite-vec loads inside SQLCipher (Linux, verified in tests and in the PyInstaller binary); Windows/macOS verified by the CI matrix. Fallback kept: separate encrypted vector file |
| PyInstaller bundle size (ONNX model ~570 MB fp32) | int8 quantized (~300 MB), downloaded on first use with checksum, not inside installer |
| Arabic OCR quality on low-res scans | Pre-processing (deskew, binarize, upscale), confidence → Review Queue |
| LLM score variance | Temperature 0, BARS rubrics, per-criterion 0–4 integers, cache; stability eval (≤3 pts) |
| Cost spikes on bulk imports | Cheap tier for extraction, Batches API, spend cap with hard stop |
| Building Windows/macOS from a Linux dev container | All packaging in CI; local dev runs as web UI + engine in browser mode for tests |
| Code signing certificates | Unsigned dev builds until the organization provides certs (ADR) |
| Legal compliance claims | `COMPLIANCE.md` maps principles → features; explicitly no certification claim |

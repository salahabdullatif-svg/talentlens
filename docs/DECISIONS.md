# Architecture Decision Records

Format: Context · Decision · Consequences. Status is *Accepted* unless noted.

## ADR-001 Single user first, multi-user ready
**Context:** Q1 answered with the default. **Decision:** v1 is single-user; every table carries `created_by`, `sync_id`, `updated_at`, `deleted_at`; RBAC middleware exists with one Admin role. **Consequences:** M8 adds roles and sync without migrations of existing data.

## ADR-002 Volume sizing
**Context:** ≤ 500 CVs/month, archive ~20k. **Decision:** Size for 50k candidates; brute-force int8 vector search in sqlite-vec (no ANN index needed). **Consequences:** Simpler storage; revisit above 200k.

## ADR-003 Languages and markets
**Context:** Arabic + English first, French supported; Lebanon + GCC. **Decision:** UI ships ar/en; OCR bundles ara+eng+fra; location taxonomy seeded with Lebanon/GCC cities; COMPLIANCE.md covers Law 81/2018, Saudi PDPL, UAE PDPL, GDPR, EU AI Act. **Consequences:** French UI is out of scope for v1.

## ADR-004 Cloud LLM allowed after de-identification
**Context:** Q4 default. **Decision:** Cloud calls on by default, but only through the privacy layer (PII tokenization, protected attributes stripped). Local-only mode disables every outbound AI call; search/embeddings still work; NL search falls back to a rule-based parser. **Consequences:** `LLMProvider` rejects payloads that did not pass the sanitizer (enforced in code and tests).

## ADR-005 Email via generic IMAP first
**Decision:** IMAP (TLS, app password in keychain) in M1; Gmail API and Microsoft Graph connectors later behind the same `MailSource` interface.

## ADR-006 No existing job data
**Decision:** Ship 5 synthetic sample jobs (e.g., Data Engineer, Finance Manager, Sales Manager, HR Business Partner, Civil Site Engineer) used by Demo Mode and evals.

## ADR-007 Generic migration importer
**Decision:** CSV/XLSX import with a column-mapping screen and saved mapping presets; no vendor-specific ATS adapters in v1.

## ADR-008 Monorepo layout
**Decision:** Follow the prompt's structure (`apps/desktop`, `engine`, `prompts`, `schemas`, `taxonomies`, `tests`, `evals`, `fixtures`, `docs`, `scripts`). Pydantic is the schema source of truth; TS types are generated from exported JSON Schema.

## ADR-009 Session token over stdin; keychain owned by the engine (revised in M0)
**Context:** The first draft had Rust unwrap the DB key. Keeping all secret handling in one place is simpler to test and audit. **Decision:** Rust generates a 256-bit session token per launch and writes the handshake (token, data dir, allowed origins) to the sidecar's stdin as one JSON line. The engine owns the OS keychain through `keyring` (Windows Credential Manager, macOS Keychain, Secret Service) for the API key and the optional "remember on this device" DB key. **Consequences:** Nothing sensitive in argv, environment or files; the keychain logic has unit tests; the engine exits when its stdin closes, so it cannot outlive the app.

## ADR-010 Embedding model delivered on first use
**Decision:** BGE-M3 int8 ONNX is downloaded once (checksum-verified) instead of bundled. **Consequences:** Installer stays small; offline installs need a side-loaded model file (documented in admin guide).

## ADR-011 Builds through CI
**Context:** Development container is Linux. **Decision:** GitHub Actions matrix builds Windows (NSIS/MSI) and macOS artifacts; unsigned until the organization supplies signing certificates. **Consequences:** Windows SmartScreen warnings on dev builds.

## ADR-012 Model names configurable
**Decision:** Two tiers in Settings: `fast` (bulk extraction) and `deep` (evaluation/comparison), defaulting to current Claude Haiku-class and Opus-class model IDs respectively; never hard-coded in business logic.

## ADR-013 Determinism without `temperature`
**Context:** The prompt asks for temperature 0. Current Claude models reject sampling parameters (`temperature`, `top_p`, `top_k`) with a 400. **Decision:** Reproducibility comes from (1) behaviourally anchored 0–4 rubrics with integer outputs, (2) JSON-schema-constrained structured output, (3) a fixed, low `effort` per task tier, (4) versioned prompts, and (5) a response cache keyed by (input hash, prompt version, model) from M1, so the same input returns the stored result instead of a new sample. Score stability (≤ 3 points across 3 runs) stays an eval gate in M3. **Consequences:** Stability is measured, not assumed.

## ADR-014 Latin digits in both UI languages
**Decision:** Numbers, amounts and dates use Latin digits and `.` decimals in Arabic and English. **Context/Consequences:** They sit next to Latin model names, CV dates and USD prices; Arabic-Indic digits in CV text are still recognised by the engine (normalizer, redaction).

## ADR-015 Refusal fallback on by default
**Decision:** For Claude models that support it, requests carry the server-side refusal-fallback parameter (`fallbacks: "default"`), so a declined request is retried on a fallback model in the same call. Configurable in Settings; the served model is recorded on each AI run. **Consequences:** The AI-run ledger always shows which model actually answered.

## ADR-016 Sidecar via `std::process`, not the shell plugin
**Decision:** The Rust shell spawns the bundled `externalBin` with `std::process::Command`, keeping stdin open as the liveness pipe. **Consequences:** No shell-plugin permissions exposed to the webview; the capability file grants `core:default` only.

## ADR-017 Engine in one file (PyInstaller `--onefile`) for M0
**Context:** One-file start-up measured at ~1.9 s on Linux (extraction to a temp dir). **Decision:** Keep `--onefile` until M7; switch to `--onedir` there if the 3-second cold-start budget is at risk on Windows. **Consequences:** Simpler bundling now; a measured decision point later.

## ADR-018 Profiles stored as validated JSON versions
**Context:** M1 needs versions, diffs and reviewer corrections before search exists. **Decision:** Each `candidate_versions` row holds the full validated `CandidateProfile` as JSON with its origin (`ai`, `review`, `manual`) and a field diff from the previous version; identity (name, contacts, protected attributes) lives in `candidate_identity`; matching keys (normalized e-mail, phone without country code or leading zeros) in `candidate_keys`. Normalized tables for experiences and skills are added in M2 only where search needs them. **Consequences:** Simple versioning and erasure now; M2 indexes from the JSON.

## ADR-019 Duplicate policy: link, version, or ask — never merge by name alone
**Decision:** Identical file (SHA-256) → recorded as a duplicate of the existing document. Same e-mail or phone → new version of that candidate, unless the names clearly disagree (token-sort ratio < 60), then a review item. Similar names only (skeleton score ≥ 92) → review item ("merge" or "keep separate"). **Consequences:** No silent wrong merges (0 on the corpus); a person decides doubtful cases.

## ADR-020 OCR fallback and second pass
**Context:** Some Arabic PDFs have a text layer whose font map is broken (letters come out as wrong code points); the evaluation measured ~50 % accuracy on them. **Decision:** A broken-Arabic-map ratio above 3 % reduces the text-quality score and forces OCR; OCR is preferred when it is longer or of higher quality. After a first `ara+eng+fra` pass, a second pass with only the detected languages (plus English) runs and the higher-confidence result is kept. Tesseract's direction marks are stripped. **Consequences:** Text-layer accuracy 100 %, OCR 93 % on the corpus, at roughly double the OCR time for scanned files.

## ADR-021 Queue waits instead of failing
**Decision:** When the AI cannot run for a reason the user can fix (no key, Local-only, spending cap, rejected key, unknown model) the document waits with that reason and resumes automatically after the setting changes; transient errors — and a page whose OCR failed, whose text layer may be unreadable to de-identification — retry with back-off (30 s × 2ⁿ, four attempts); invalid output or refusals fail and can be retried by hand. Text extraction is stored first, so a resumed job never re-parses. **Consequences:** Local-only mode still ingests and OCRs everything; nothing is lost on restart.

## ADR-022 Slimmer sidecar
**Decision:** PyMuPDF's optional layout/ML stack (onnxruntime, numpy, pymupdf4llm) is excluded from the PyInstaller build. **Consequences:** 156 MB → 127 MB; one-file cold start measured 3.2 s on Linux, so ADR-017's `--onedir` decision is due in M7.

## ADR-023 Own taxonomy subset mapped to ISCO-08
**Decision:** TalentLens ships its own compact taxonomy (`/taxonomies`): 66 job roles mapped to ISCO-08 unit groups, 135 skills, places, languages and industries, with Arabic, English and French labels and aliases written for the Lebanon/GCC market. ESCO's full occupation and skill lists are not bundled: they are large, English-centred, and their Arabic coverage is thin. Classification is deterministic code (phrase matching with Arabic clitic and plural handling), not AI, so search filters are reproducible and free. **Consequences:** roles and skills outside the list stay as free text (still keyword-searchable); the taxonomy has a version and the index rebuilds itself when it changes; ESCO URIs can be added as a mapping column later.

## ADR-024 In-memory binary shortlist instead of vec0 for vectors
**Decision:** Profile vectors are stored as float32 rows in an ordinary table; at first use the engine keeps sign-bit codes (128 bytes per profile) in memory, takes a Hamming shortlist of 1,000 and rescores it exactly with cosine similarity; pools of 2,000 or fewer are scored exactly. **Why:** measured on 50,000 profiles, sqlite-vec's `vec0` brute-force search took 124 ms (binary) and 776 ms (float) and cannot restrict to a filtered set efficiently; the shortlist takes about 6 ms and filters apply first. **Consequences:** about 6 MB of memory per 50,000 profiles and a one-off load of about 1 s after unlock; sqlite-vec stays loaded for exact distances.

## ADR-025 Search index holds only active candidates, in narrow tables
**Decision:** `candidate_facets` (one narrow row per active, non-deleted candidate), `candidate_facet_values` for multi-valued facets, `candidate_classification` (JSON, read only for the page being shown) and `candidate_fts`. Filters use uncorrelated `IN` subqueries; plain listings sort and page in SQL. The index is written in the same transaction as each profile version. **Consequences:** filtering never joins the candidates table (filters 9 ms instead of 78 ms with `EXISTS` in profiling); erasure and merge remove or rebuild index rows in the same transaction.

## ADR-026 Local multilingual embeddings, downloaded on request
**Decision:** Meaning-based search uses BGE-M3 (int8 ONNX, ~570 MB) through onnxruntime and tokenizers, running on the user's computer. The model is not bundled: the user downloads it from Settings, the download resumes, and files are checked against pinned SHA-256 sums before use. Without the model everything except meaning ranking works, and meaning words still rank through keyword matching. This revises ADR-022: onnxruntime, numpy and tokenizers are back in the sidecar. **Consequences:** no candidate text is ever sent out for embeddings; install size grows by the runtime (not the model).

## ADR-027 Natural-language search: local rules first, optional AI reader, protected-attribute guard
**Decision:** A local rule reader turns the sentence into filters in Arabic, English and French; it always runs, costs nothing and is what the gold queries test. The AI reader (opt-in per search, fast tier, contact details tokenized, cached) returns plain words that are mapped to taxonomy ids by code, never ids it invents. Both pass through a detector of protected attributes (gender, age and birth year, marital status, religion, nationality, disability, pregnancy) whose words are shown as ignored and can never become filters. Filters are shown as editable chips: the user sees and controls exactly what is searched.

## ADR-028 Intelligence card: AI rates, code scores
**Decision:** The model rates six dimensions on anchored 0–4 scales with quotes; the overall score is a weighted average computed in code with weights shown in the card, leaving out dimensions marked "not enough information" instead of scoring them 0. Quotes are located in the original CV by code and unverified ones are marked. Consistency flags are computed in code and never enter the score. The card's input is the de-identified CV and code-computed facts; the name token is replaced by "the candidate" in the stored card. **Consequences:** scores are explainable and stable for a cached input; Regenerate samples again and keeps the history.

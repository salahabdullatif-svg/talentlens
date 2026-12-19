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

## ADR-029 Job profiles: weighted criteria, code-checked knock-outs, immutable versions
**Decision:** A job is a list of criteria whose integer weights sum to exactly 100 (validated by the engine, kept by the sliders). A criterion may carry a structured check (taxonomy roles, skills, years, languages, education, places, industries, employer groups); a must-have with a check is a knock-out applied in SQL before any AI call, and a must-have without one is judged by the AI. Every saved change is a new version; matches refer to a version. **Consequences:** knock-outs are exact and explainable; the AI never sees weights, so it cannot game them.

## ADR-030 Proxy-bias guard in code
**Decision:** Patterns in Arabic, English and French, plus structural rules (a maximum-experience limit, a "native" language level), flag criteria and job text that can stand in for protected attributes. Warnings are advisory, shown live and stored with each version; the AI drafter is told the same rules, caps "native" at fluent, and lists the input phrases it ignored. Nationality adjectives describing a law, market or currency are not flagged. **Consequences:** false positives are possible and visible; nothing is silently removed from what the recruiter wrote.

## ADR-031 Three-stage matching; AI scores criteria, code scores candidates
**Decision:** Stage 1 is SQL; stage 2 is a code pre-score fused by RRF (structured fit counts double) with hybrid retrieval of the job text; stage 3 asks the deep model for 0–4 BARS scores per criterion with quotes, on the de-identified CV, using the answer cache. The Match Score, the tier rules and the hidden-gem rule are fixed code (CHANGELOG M3). Missing evidence counts 0 and is listed as "verify in interview"; an unverified quote behind a score of 2+ is marked. Local-only mode or a missing key leaves stages 1–2 working. **Consequences:** identical inputs give identical scores from the cache; regenerating samples again; tiers are suggestions and nobody is rejected automatically.

## ADR-032 Matching runs in a thread pool and streams through the database
**Decision:** A run writes its shortlist first, then six worker threads evaluate it best-ranked first; each result is written as it finishes and the UI polls the run. Stopping a run, or saving a new job version (which starts a replacement run), stops new evaluations. Errors that make every call fail (Local-only, no key, spending cap) stop the run; others fail only that candidate. **Consequences:** 100 deep evaluations fit the 3-minute target at typical model latency; there is no server push yet (polling every 1.5 s).

## ADR-033 Matching evaluation from synthetic ground truth
**Decision:** Graded relevance (0–3) for the five sample jobs is computed from what the generator put in each CV (role now or before, must-haves met, share of weighted criteria), not from the classifier the matcher uses; `make eval` reports nDCG@10 and P@10 of the code ranking. Stage 3 is evaluated only with a real API key (`make eval-ai`), never simulated. **Consequences:** the code-ranking figure is a consistency check and optimistic by construction (same criteria on both sides); judging competencies needs human-labelled data, planned with pilot users.

## ADR-034 Pairwise tie-breaker runs both orders and keeps only agreement
**Decision:** A head-to-head asks the deep model twice, with A and B swapped; code keeps a per-criterion verdict only when both orders agree, names the heaviest agreed criterion as the separator, and reports "unclear" when the overall winners disagree. Each CV is de-identified on its own and quotes are located back in the right one. **Consequences:** two calls per pair; position bias cannot pick a winner (checked in `make eval` with a judge that always favours the first CV); some close pairs stay "unclear", which is the honest answer.

## ADR-035 Comparison runs do not replace the job's ranking
**Decision:** Evaluating candidates from the comparison room creates a `match_runs` row with `kind = 'compare'`. Listing runs, cancelling on a new run, background re-scoring and job summaries look only at `kind = 'rank'`. The room reads the newest result for the current job version and CV version from either kind. **Consequences:** comparing never hides or stops the job's shortlist; results are shared through the answer cache.

## ADR-036 The decision memo is written from a de-identified brief
**Decision:** The memo prompt receives labels #1–#5 (not C1, which reads as a CEFR level), scores, tiers, criteria and verified quotes, sanitized against the candidates' known names; never CVs, names or salaries. Names, the evidence trail and the hiring team's pick are added locally, and memos are created only when every candidate has a current result. **Consequences:** the model cannot recommend on information the recruiter cannot see; the memo is an aid and says so on the page.

## ADR-037 Memo PDF through PyMuPDF HTML with a bundled font
**Decision:** The memo is laid out with PyMuPDF's HTML box (HarfBuzz shaping). Right-to-left needs `dir` on each element with no explicit `text-align` (alignment is logical there), and bullets are text because list markers land on the left. DejaVu Sans (Bitstream Vera licence, `engine/src/talentlens_engine/assets/fonts`) is embedded and subset: the built-in Arabic fallback writes a wrong text layer for lam. Word files use python-docx with `bidi` paragraphs and `bidiVisual` tables. **Consequences:** no LibreOffice or browser at runtime, ~80 KB PDFs; the PDF text layer holds Arabic presentation forms, which most readers copy as letters but some do not (the engine's own extraction applies NFKC).

## ADR-038 Insights are computed locally from the index
**Decision:** The gap heatmap, strategic options, pool analytics and skills trend are SQL and code over the facet tables and existing match results; no prompt is involved. Criteria without a structured check use AI scores already stored (or show "unknown"). The "train" option uses the archive's closest candidates with trainable gaps, as there is no employee data. **Consequences:** works in Local-only mode and on 20,000 profiles in under 70 ms per view; thresholds (10 well covered, 3 to hire externally) are constants shown in the UI.

## ADR-039 Chart colours and emphasis
**Decision:** Three categorical slots validated for colour-blind separation on the light and dark surfaces, and a single-hue ramp for the heatmap; with more than three candidates the radar highlights one and greys the rest (chosen from the legend). Every chart has a legend or direct labels and a table, and heatmap cells print their counts. The radar SVG is laid out left to right in Arabic too, with labels isolated. **Consequences:** identity never depends on colour alone; five candidates are compared one at a time against the others.

## ADR-040 Every stage change is a logged decision with a reason
**Decision:** A candidate is in a job's pipeline once (`applications`, unique per job and candidate). Moving to another stage requires a non-empty reason, written to `stage_events` with the stage before and after, the actor and the time; a trigger rejects any UPDATE of that table. Reordering inside a column is not a decision and needs no reason. Rows are deleted only by erasure. Nothing moves a card on its own: matching, re-discovery and the assistant can only suggest. **Consequences:** an auditable trail for every hiring decision; a mistaken move is corrected by another move with its own reason, not by editing history.

## ADR-041 Email leaves only after explicit approval, over the user's own SMTP
**Decision:** Templates (acknowledgment, interview invitation, regret, custom; Arabic and English) are filled locally from the candidate, job and company settings; placeholders are checked when a template is saved and again before sending. Sending requires `approved: true` (a literal boolean), no unfilled placeholder and a valid recipient; the approval, time and outcome are stored. The SMTP password lives in the OS keychain. "Approve and copy" records the approval and lets the recruiter send from their own mail program. No AI writes or sends email. **Consequences:** no message can leave by accident or from a model; tested against a local SMTP sink in `make eval` and the end-to-end suite. Delivery receipts and IMAP threading are out of scope.

## ADR-042 Interview kits target gaps and claims, and never ask about protected topics
**Decision:** The focus points (missing must-haves, unverified claims, consistency flags, core criteria) are chosen in code from the latest match result and the intelligence card; the `interview_kit` v1 prompt (deep tier, de-identified CV) writes one question per focus point with why, strong-answer guidance, red flags, follow-ups and 1–4 scorecard anchors. Code drops questions on protected topics (age, family, religion, nationality, health, residence) with the same scanner that guards job profiles, drops unknown criteria and verifies quotes. Scorecards are scored in code (weighted mean of rated criteria). **Consequences:** interviewers get structured, comparable evidence; removed questions are counted on the page.

## ADR-043 The assistant retrieves in code and refuses before any model call
**Decision:** A question is answered only from records gathered locally: named jobs, their match results with verified quotes (or the code ranking), coverage and pool statistics, and a search when the question asks for skills. Questions that filter on a protected attribute, that are outside recruiting, or that find no records are refused locally. Otherwise the question and records are de-identified together and sent to the deep tier; code removes citation labels that are not in the records, drops quotes not found in them, and flags answers that cite nothing. Each answer is stored with its records so labels resolve to candidates and jobs later. In Local-only mode or without a key the records are shown without an answer. **Consequences:** the assistant cannot answer from general knowledge; one question at a time is grounded (follow-ups do not carry earlier records), which keeps every answer checkable.


## ADR-044 A hash-chained, append-only audit log
**Decision:** Every audit entry stores the SHA-256 of the previous entry's hash and its own canonical content (id, time, actor, action, record, details with sorted keys). Triggers reject UPDATE of a sealed entry and any DELETE; entries written before M6 are sealed once at unlock. "Verify integrity" walks the chain and reports the first altered, missing or unsealed entry. Views of candidates and documents (with the blind-mode flag), exports, fairness views and privacy changes are logged; self-identification values never are. **Consequences:** edits, deletions and forged entries made outside the app are detected (`make eval` checks four kinds). It is tamper-evident, not tamper-proof: someone with the key could rebuild the chain, so the head hash and CSV export are offered for off-device copies. The log grows without limit; archiving is left to M8.

## ADR-045 Erasure is complete; anonymization keeps only statistics
**Decision:** Erasure deletes the candidate and everything derived from them: identity, files and blobs (duplicates too), versions, index rows, AI caches and feedback, cards, match results, kits, scorecards, notes, reminders, emails, assistant threads and self-identification. Only the audit entry with the record id remains. Anonymization (the default retention action) removes identity, files, notes, emails and AI text, rewrites the profile to titles, dates, skills and languages without employers or institutions, and keeps scores, tiers and the decision log so pool analytics and the fairness monitor stay correct. Retention measures inactivity from the latest update, decision, note, email or file; legal holds and open hiring processes are kept; withdrawn consent always means erasure. A daily maintenance thread applies it when "apply automatically" is on. **Consequences:** `make eval` scans every table after erasure and anonymization. The decision log keeps the reasons recruiters wrote, which could mention a name; users are told to write reasons about the evidence, not the person.

## ADR-046 Fairness monitor on voluntary self-identification
**Decision:** Self-identification (gender, age band, nationality local/other, disability) is optional, stored in its own table and read only by the fairness monitor, erasure and export; a test fails if any other module reads it. For each job and attribute the monitor computes selection rates for two outcomes: advanced by a recruiter (shortlisted or later at any time) and AI tier strong or potential. A group whose rate is below 80 % of the highest comparable group is flagged; groups under five people are not compared. Snapshots are stored daily for open jobs and on demand. **Consequences:** a warning is a signal, not proof; the monitor cannot see people who never applied, and inferred attributes are never used.

## ADR-047 Blind review masks text instead of re-rendering documents
**Decision:** In blind mode the document text is masked in place with bullets of the same length (labelled identity lines, emails, phones, links, the name and its parts, protected values), so evidence offsets still point at the right words. Page images are refused with `blind_mode`, the file name becomes "CV.<type>", graduation dates are always hidden and university names by default. The profile shown and the candidate's identity follow the same rule. **Consequences:** reviewers keep the evidence trail without seeing who the person is; unusual layouts may leave a detail visible, which COMPLIANCE.md states.

## ADR-048 Injection detection runs on normalized text and is measured on a held-out set
**Decision:** Before matching, each line is normalized: NFKC, invisible and direction-override characters removed, Cyrillic and Greek look-alikes mapped, accents and Arabic diacritics folded, leetspeak inside words undone, spaced-out letters rejoined; Unicode tag characters and Base64 runs are decoded and scanned too. Patterns cover English, French and Arabic instructions aimed at a model (ignore instructions, scoring demands, role changes, chat-format markers, notes to an AI). Tag and spoofing characters are removed from the stored text after the scan. The synthetic corpus has a development set used for tuning and a held-out set written afterwards and never tuned on; both are reported. **Consequences:** 100 % on the development set is optimistic by construction; the held-out rate is the honest number. False positives send a clean CV to review, which costs a human minute and never changes a score.

## ADR-049 Wrong-password backoff and idle auto-lock
**Decision:** After five wrong master passwords each further attempt must wait twice as long as the last (2 s up to 5 min, HTTP 429). The count is kept in memory because the log is encrypted and cannot be written while locked; the number of failures is logged at the next successful unlock. The UI locks the vault after a configurable period without input (default 15 minutes, 0 = off). **Consequences:** slows guessing through the local API on top of Argon2id; restarting the engine resets the counter.

## ADR-050 Backups are encrypted copies made with `VACUUM INTO`; restore keeps the old data
**Decision:** A backup is one `.tlbackup` ZIP holding a `VACUUM INTO` copy of the database (SQLCipher writes it encrypted with the same key, consistent and compact), `vault.json` and a manifest with format, app and schema versions and the database's SHA-256. Automatic backups run daily from the maintenance thread (default on, keep 7; pruning touches only the app's own `TalentLens-*.tlbackup` names). Restore checks the archive, the checksum and the password on a staged copy before anything changes, refuses backups from a newer schema, moves the current database and vault into `pre-restore-<time>/`, then swaps the files in and opens them; the backup's password becomes the master password and a remembered device key is forgotten. Verify and restore count toward the wrong-password back-off. **Consequences:** a backup is as safe as the master password; the semantic model and keychain secrets are not included; restoring on another computer needs the API key and mail passwords again.

## ADR-051 Signed updates only when the build carries an update key
**Decision:** The Tauri updater plugin is registered only when the build's configuration contains an `updater` section; the Release workflow (run when `main` gets a new version in `tauri.conf.json`, a `v*` tag or a manual run) adds it (public key from the `TAURI_UPDATER_PUBKEY` variable, endpoint `releases/latest/download/latest.json` of the repository) and signs the update bundles with `TAURI_SIGNING_PRIVATE_KEY`. Without the key the installers are still built, with no update channel; CI and local builds never contact an update server. The workflow keeps the release a draft until both installers are uploaded, then publishes it; the user starts each update from Settings → Updates. **Consequences:** installers remain code-unsigned (ADR-011) but update payloads are signature-checked; the organization owns and must keep the private key.

## ADR-052 Keep the one-file engine; load the AI SDK lazily; ten parallel deep evaluations
**Context:** ADR-017 left `--onedir` as an M7 option if the 3-second cold start was at risk. Measured on Linux, the packaged one-file engine answered in 2.75–3.1 s; imports were 1.5 s, of which the Anthropic SDK was 0.95 s. Deep ranking with 6 parallel calls met the 3-minute budget for 100 candidates only if each call took ≤ 10.6 s. **Decision:** keep `--onefile`; import the SDK on first use and warm it in a background thread after unlock (engine ready in about 2.1 s packaged, 1.4 s from source; memory 90 MB locked, 145 MB idle); raise stage-3 parallelism to 10 (≤ 18 s per call for 100 candidates). The CI package job measures the packaged engine on Windows and macOS. **Consequences:** the CI measurement on Windows was 3.49 s (macOS 1.42 s), over the budget, fixed by a one-folder engine on Windows (ADR-054); 10 concurrent calls stay within typical API rate limits, and the LLM service's retry with back-off absorbs 429s.

## ADR-053 Demo Mode is a separate throwaway database
**Decision:** "Try the demo" (lock screen only) creates `demo/talentlens.db` encrypted with a random key held only in memory, fills it with 300 synthetic candidates from the evaluation generator (shipped in the engine package as `talentlens_engine.demo`), the five sample jobs, a pipeline with notes, reminders, tags and a pool, and turns local-only mode on. No AI scores are invented: match results appear only when the user runs a match. Backups, restore and e-mail are refused in the demo; locking deletes the folder, and a leftover folder is deleted at start-up. **Consequences:** real data and demo data are never open together; nothing from the demo can be recovered after leaving it.

## ADR-054 One-folder engine on Windows
**Context:** CI measured the packaged one-file engine at 3.49 s on Windows (ADR-052): a one-file PyInstaller binary unpacks about 380 MB of libraries into a temporary folder at every launch, and Windows antivirus scans the freshly written files each time. **Decision:** on Windows, `scripts/build_sidecar.py` builds `--onedir` by default: the renamed bootloader stays the Tauri sidecar (`talentlens-engine-<triple>.exe`) and its `_internal/` folder is shipped as a bundle resource through `tauri.windows.conf.json`; NSIS and MSI both install resources next to the sidecar, where the bootloader looks for them. macOS and Linux keep `--onefile` (on macOS the sidecar sits in `Contents/MacOS` and resources in `Contents/Resources`, and the one-file engine already starts in 1.4 s). `--onefile`/`--onedir` override the default. CI installs the NSIS build silently and measures the installed engine. **Consequences:** CI measured the Windows engine at 0.75 s (0.76 s after a silent NSIS install, `_internal` in place) against 3.49 s before; on Linux the same engine is ready in 0.62 s as one folder against about 2.1 s as one file; nothing is unpacked at start-up, so the temporary folder no longer fills with leftovers after a crash; the install folder holds about 400 MB of files instead of one 140 MB file (the installers are compressed as before); an antivirus exclusion is no longer needed.

## ADR-055 User accounts are key slots over one database key; roles are enforced in the engine
**Context:** Section 5 asks for optional multi-user mode with four roles, enforced in the engine and not only in the UI. The database stays one SQLCipher file with one key. **Decision:** "Turn on user accounts" (Admin, once) rewrites `vault.json` as format 2: a list of key slots, one per active user, each holding the database key K encrypted with AES-GCM under Argon2id(the user's password). A slot is found by `sha256(lookup_salt + normalized user name)`, where `lookup_salt` is derived from K, so `vault.json` does not list user names. Unknown names still run one Argon2id derivation, so timing does not reveal which names exist. The `users` table holds each slot; `vault.json` is rewritten from it after every change. Roles are ranked Admin > HR Manager > Recruiter > Hiring Manager. One FastAPI dependency on every router maps each route template to the level it needs (default Recruiter), before any route code runs. Hiring managers may only make GET requests on a short list of routes, each checked against the jobs assigned to them (job, match run, memo, pairwise result, kit, candidate, document); `GET /jobs` is filtered. At least one active Admin is always kept. Deactivating a user deletes their slot. "Remember this device" is refused in multi-user mode. Audit entries carry the user name as actor. **Consequences:** turning accounts on is one-way. A removed user who once signed in could have kept K; there is no re-keying (documented in COMPLIANCE). Hiring managers cannot write scorecards in this version. Backups and the sync folder's key files can be opened with any active user's password.

## ADR-056 Sync through a shared folder: encrypted change files, per-column last writer wins
**Context:** M8's done-when is "two machines stay consistent under concurrent edits", without a server. **Decision:** Every computer writes to a folder they all reach (network share, Dropbox, OneDrive). The folder holds:
- `workspace.json`;
- `keys/<device>.json`, a copy of `vault.json`;
- `changes/<device>/<seq>.tlsync`: numbered change files, zlib JSON sealed with AES-GCM under HKDF(K, workspace id). The device and sequence number are bound in as associated data, so files cannot be swapped or replayed;
- `snapshots/`: daily `VACUUM INTO` copies, SQLCipher-encrypted, two kept per device, used by a new computer to join.

How changes are recorded:
- SQL triggers on 36 shared tables record each insert, update and delete in an outbox.
- Every column change is stamped with a hybrid logical clock (wall time, counter, device).
- The engine syncs every 60 s and on "Sync now".

How changes are merged:
- Per column, the newer stamp wins.
- A delete wins over older edits, but a newer re-insert survives.
- Edits to rows that have not arrived yet wait in `sync_pending`.
- Unique-key clashes are avoided by deterministic ids (tags by name, applications by job and candidate, versions by number). Two tags with the same name are both kept, one renamed. Any other clash keeps the smaller id, moves its children over and records an alias.
- If a file is missing in a machine's sequence, that machine is paused until the file arrives. A file from a newer schema stops sync with `sync_update_needed`.

What is not synced: settings, the AI cache and AI runs, sources, the job queue and the search index (rebuilt locally for the candidates that changed).

The audit log is append-only per device: one hash chain per computer, and Verify reports each chain.

**Consequences:** `make eval` drives three machines over the real API with 600 random concurrent edits each, with 30 % of the files delivered late, plus a computer that joins late. It then compares every shared table row by row: all must match. Seeds 8, 21 and 34 run in the report; 40 further seeds passed during development. Further consequences:
- Edits made while sync is off are not captured, so sync must be on before others start working.
- All computers must run the same version.
- Two people editing the same field: the later edit wins, and the earlier one remains only in the audit log.
- A sync round is not itself audited.
- Anyone who can read the folder and knows a valid password can open the data, just as with a backup.

## ADR-057 Updates from GitHub releases when there is no signing key
**Context:** Signed updates (ADR-051) need the update key stored as repository secrets. The owner could not store them, and this development environment is not allowed to write repository secrets or reach the owner's computer. Without an update channel, every new version meant downloading and installing by hand. **Decision:** Release builds compile in the repository name (`TALENTLENS_UPDATE_REPO`). When the Tauri updater is not configured, Settings → Updates asks the shell (`release_check`) for the latest *published* GitHub release and offers it only if it is newer and carries `SHA256SUMS.txt`, which the Release workflow writes after both builds. On "Install and restart" the shell (`release_install`) downloads the platform installer (Windows NSIS setup, macOS DMG), refuses it unless its SHA-256 matches, starts it (Windows: `/P /UPDATE /R`, the Tauri updater's own passive-update flags) and quits; macOS opens the disk image. A push to `main` with a new version publishes the release by itself. If the update key is added later, the signed channel takes over with no code change. Local and CI test builds still have no channel. **Consequences:** the checksum protects against corrupted or substituted downloads in transit, not against someone who controls the GitHub account or repository, who could publish both an installer and its checksum; that is the same trust as downloading the installer by hand from the same page, and the installers are not code-signed either way (ADR-011). Adding the signing key closes the gap. Nothing is downloaded or run without the user pressing Install.

## ADR-058 The sandboxed file reader is a plain child process
**Context:** Parsing ran in a `multiprocessing` spawn worker (Section 5: sandboxed parsing). Inside the packaged Windows app the worker never returned, so every file timed out and no CV was ever read; the Linux and macOS builds and all source runs worked, and CI only measured engine start-up. **Decision:** The engine starts the reader with `subprocess`: the packaged binary runs itself with `--extract-worker` (handled at the top of the entry script, before any server module is imported), source runs use `python -m talentlens_engine.ingest.sandbox`. The file goes in on stdin after one JSON header line; the reply is one ASCII JSON line on stdout (a parser's stray prints go to stderr). A hard timeout kills the reader; an exit without a reply is reported at once as `worker_crashed` and retried like a timeout. On Windows the reader is started with `CREATE_NO_WINDOW`, and only its own pipes are inherited, never the engine's sockets. CI installs the Windows build and imports a synthetic CV through it, both from a console and from `pythonw` with the shell's launch flags. **Consequences:** Same isolation as before (separate process, killed on timeout, no shared memory); one fewer dependency on the frozen-app multiprocessing bootstrap.

## ADR-059 Fall back to schema-in-prompt when a strict output grammar is refused
**Context:** Structured outputs compile each JSON schema into a grammar. The CV profile schema (26 nullable fields) is refused by the API for Claude Haiku with "compiled grammar is too large", so every CV failed at the AI step. **Decision:** `AnthropicProvider` sends the strict format first; if the API refuses it with a grammar/schema error, it resends the same request without `output_config.format`, appending the schema and a JSON-only instruction to the (cached) system prompt, and takes the JSON object out of the reply. The (model, schema) pair is remembered for the process, so later calls go straight to the fallback. `LLMService` already validates every answer with Pydantic and retries once with the validation error, so no unchecked output is stored. **Consequences:** a refused schema costs one rejected request per engine start; answers on the fallback path are validated rather than grammar-constrained.


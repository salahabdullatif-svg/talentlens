# Changelog

## 0.9.8 — CV extraction works with Claude Haiku

### Fixed
- **Every CV failed with "The compiled grammar is too large".** The CV profile has many
  optional fields, more than Claude will compile into a strict answer format for some models
  (Claude Haiku among them). When Claude refuses the strict format, the same request is now
  sent with the format written into the instructions, and the answer is still checked against
  the schema (with one corrected retry) before anything is saved. The app remembers this per
  model, so later CVs skip the refused attempt. Press *Retry failed* in the import queue to
  process the CVs that failed.

## 0.9.7 — CVs are read on Windows

### Fixed
- **On Windows no CV was ever read:** every file stayed *Processing* until it failed with
  "Reading the file took too long". The separate process that reads each file (it keeps a
  broken or hostile file from taking the app down) never started properly inside the
  installed Windows app. It is now started directly by the engine and returns in seconds
  (ADR-058). Files that failed or waited before: open *Import → Queue* and press
  *Retry failed*; files still waiting are picked up by themselves.
- If the file reader stops unexpectedly, the file now says so at once ("The file reader
  stopped unexpectedly") and is retried, instead of waiting for the time limit.
- CI now installs the Windows build and imports a synthetic CV through it, the same way the
  app starts the engine.

## 0.9.6 — Slow CVs no longer fail

### Fixed
- A CV whose reading took longer than 3 minutes (typically a designed or scanned PDF that
  needs OCR on every page) failed after one retry, and *Retry failed* hit the same limit.
  Reading is now retried twice, with 6 and then 12 minutes.

## 0.9.5 — Lowest-cost AI in one click

### Added
- **Settings → AI → Lowest cost (Claude Haiku):** sets Claude Haiku for both bulk extraction
  and evaluation, low effort, and a $5 monthly cap (a lower cap is kept), and saves at once.

## 0.9.4 — In-app update check

No functional changes: published to confirm that 0.9.3 updates itself from Settings → Updates.

## 0.9.3 — Updates from inside the app

### Added
- **Settings → Updates works without a signing key (ADR-057).** *Check for updates* reads the
  latest TalentLens release on GitHub; *Install and restart* downloads the installer, checks
  its SHA-256 against the release's `SHA256SUMS.txt`, closes the app, installs and opens it
  again. Install 0.9.3 once by hand; later versions arrive through the app. Adding the update
  signing key later switches to signed updates.
- The Release workflow publishes `SHA256SUMS.txt` with every release.

## 0.9.2 — Release workflow

Built without an update channel (the signing key was not stored); superseded by 0.9.3.

### Added
- **Release workflow:** a push to `main` with a new version builds the Windows and macOS
  installers, signs the update bundles and publishes release `v<version>` by itself.
- **`scripts/setup-updates.ps1`:** one command on the owner's Windows computer creates the
  update signing key and stores it in the repository settings, then checks GitHub saved it.

## 0.9.1 — AI and data job templates

### Added
- **Jobs → Add 14 AI & data jobs:** ready-made, editable jobs for AI application development
  and related fields: AI application developer, AI engineer, generative AI / LLM engineer
  (RAG and agents), machine-learning engineer, MLOps engineer, data scientist, NLP engineer
  (Arabic and English), computer-vision engineer, data engineer (AI platforms), data analyst,
  AI research scientist, AI product manager, AI solutions architect, responsible-AI and
  governance specialist. Weights sum to 100, every must-have is checked in code, and none
  triggers a proxy-bias warning. Loading twice adds nothing. API: `POST /jobs/samples?set=ai`.
  The five sample jobs, the demo and the evaluation are unchanged.
- **Taxonomy:** 23 skills (LLMs, generative AI, prompt engineering, RAG, AI agents, LLM
  frameworks, vector databases, fine-tuning, model evaluation, computer vision, speech,
  reinforcement learning, MLOps, GPU computing, data visualization, experimentation, ML
  research, responsible AI, data labelling, recommender systems, time series, Arabic NLP,
  mathematics for ML) and 10 roles (AI engineer, LLM engineer, MLOps engineer, NLP engineer,
  computer-vision engineer, AI research scientist, AI product manager, AI solutions architect,
  AI governance specialist, analytics engineer), in English, Arabic and French. "AI engineer"
  now maps to its own role rather than to machine-learning engineer. The search index and
  classification rebuild once on first start.
- **User guides:** how to keep AI costs low.

## M8 — Users, roles and sync (0.9.0, optional)

### Added
- **User accounts and roles (Settings → Users and roles):** an Admin turns on accounts once. Each person then signs in with a user name and password, with one of four roles:
  - **Admin:** everything.
  - **HR Manager:** adds the privacy centre, audit log, fairness, deletions, templates and job assignments.
  - **Recruiter:** day-to-day recruiting work.
  - **Hiring Manager:** view only, and only the jobs assigned to them.
- **How accounts work:**
  - Each user's password unlocks their own key slot in `vault.json`. The database key is unchanged.
  - The engine checks the role on every request with a single rule table. Hiring managers' reads are checked against their assigned jobs.
  - At least one active Admin is always kept.
  - Deactivating a user deletes their key slot.
  - "Remember on this device" is not offered once accounts are on.
  - The audit log records the user name.
  - Backups and restore accept a user name.
- **UI for accounts:**
  - Navigation shows only what each role can use.
  - Hiring managers get a view-only banner, and the job list is their home page.
  - Settings has a *My account* card (change password) and the Users card. Non-admins get a short settings page.
  - On a job's profile, HR Managers and Admins choose which hiring managers can view it.
- **Sync between computers (Settings → Sync between computers):** a shared folder holds:
  - encrypted change files (AES-GCM, key derived from the database key, bound to computer and sequence number);
  - daily encrypted snapshots;
  - a copy of the key slots.
- **How sync works:**
  - SQL triggers record changes on 36 shared tables.
  - Merging is per column, using a hybrid logical clock: the later edit wins, and a delete wins over older edits.
  - Tags, applications and version rows get deterministic ids, so two computers creating the same thing agree.
  - Each computer keeps its own audit chain.
  - Sync runs every minute and on *Sync now*.
  - A new computer joins from the first screen (*Join a workspace from a sync folder*).
- **Docs:** ADR-055 (accounts) and ADR-056 (sync); admin guide sections 10–11; user guides (ar/en); compliance and architecture updates.

### Changed
- Version 0.9.0 across the shell, UI and engine.
- Migration `0008_users_sync.sql`: users, job assignments, device id, the sync tables, and an `audit_log.device` column.
- Settings, the AI cache, sources, the job queue and the search index stay local to each computer.

### Results
Report: `reports/eval_2026-12-18-m8.md`.
- **Sync (done-when "two machines stay consistent under concurrent edits"):** 3 computers × 600 random concurrent edits through the real API. The edits include notes, colliding tag names, the same candidate added to the same job on two computers, pipeline moves, pools, reminders, job status and erasures. About 30 % of change files arrive late.
  - Seeds 8, 21 and 34: every shared table identical row by row after convergence.
  - The late joiner matches too.
  - 0 orphans, 0 duplicate keys, all 4 audit chains verify.
  - A sync round takes 10 ms (median); joining takes 0.14 s.
  - During development, 40 further seeds passed.
  - Real network shares and cloud folders were not tested.
- **Earlier sections unchanged:**
  - Files: 60/60 read, OCR 0 failures, 0 leaks of any kind.
  - Matching: nDCG@10 0.991.
  - Paired-CV test: 60/60 identical.
  - Injection detection: held-out 181/182, development 270/270, 0 false flags.
  - Performance: engine ready in 0.48 s; 84/139 MB.

### Tests
- **Engine:** 219 pytest tests (11 new):
  - accounts: key slots, sign-in by user name, last Admin, hiring-manager scope on every read route, refusals of writes;
  - sync: join, changes both ways, column merge, delete versus re-insert, tag name collisions, random concurrent edits with late delivery.
- **UI:** 31 Vitest tests and 34 Playwright tests. The new `m8.spec.ts` covers:
  - turning on accounts;
  - adding a hiring manager and assigning a job;
  - what the hiring manager sees;
  - starting sync.

## M7 — Ship (0.8.0)

### Added
- **Encrypted backups (Settings → Backups):** a daily automatic backup (on by default, keeps the last 7, folder of your choice) and "Back up now". A backup is one `.tlbackup` file holding an encrypted copy of the database (`VACUUM INTO`, never decrypted), the vault salt and a manifest with a SHA-256 checksum; it opens only with the master password in use when it was made.
- **Restore:** from Settings or from the lock screen (new computer). The file, its checksum and the password are checked before anything changes; the current data is moved to `pre-restore-<time>/`; backups from a newer version are refused; wrong passwords count toward the back-off.
- **Demo Mode:** "Try the demo" on the lock screen opens a throwaway workspace with 300 synthetic candidates, the five sample jobs, a hiring pipeline with notes and reminders, tags and a pool, in the current language with local-only mode on. A banner and "Leave demo"; everything is deleted when you leave. Backups, restore and e-mail are refused in the demo; no AI scores are invented.
- **Signed updates:** Settings → Updates checks for, downloads, verifies and installs updates through the Tauri updater, then restarts. The updater is built in only when an update key is configured; a new tag-triggered **Release** workflow builds the Windows (NSIS, MSI) and macOS (DMG) installers, signs the update bundles, publishes `latest.json` and drafts the GitHub release.
- **Dashboard → Needs attention:** retention due now and within 30 days, automatic backups off or older than two days, failed documents, AI spending at 80 % of the cap.
- **Guides:** `docs/USER_GUIDE_EN.md`, `docs/USER_GUIDE_AR.md` and `docs/ADMIN_GUIDE.md` (installation, data locations, network hosts, backups, enabling signed updates, performance, troubleshooting).
- **Evaluation:** `make eval` adds an M7 performance section (`--no-perf` skips it, `--sidecar PATH` measures a packaged engine); the CI package job measures the packaged engine's start-up and memory on Windows and macOS. ADR-050 to ADR-053.

### Changed
- Version 0.8.0 across the shell, UI and engine.
- Engine start-up: the AI SDK is loaded on first use and warmed in the background after unlock (packaged engine ready in about 2.1 s instead of 2.75–3.1 s).
- Deep matching evaluates 10 candidates in parallel instead of 6.
- Windows: the engine ships as a folder (`talentlens-engine.exe` + `_internal/`) instead of one self-unpacking file, so it no longer unpacks about 380 MB at every start (ADR-054); CI installs the NSIS build silently and measures the installed engine.
- The synthetic profile generator moved into the engine package (`talentlens_engine.demo`); the evaluation imports it from there.

### Results
Report: `reports/eval_2026-12-18-m7.md` (named `-m7` so it does not replace the M6 report of the same day).
- Section 9 performance: all met. Engine ready in 0.5 s from source (eval run) and about 2.1 s as the packaged one-file binary (Linux; 2.75–3.1 s before the lazy SDK import); memory 79 MB locked and 134 MB unlocked and idle (target < 400 MB, embedding model excluded); local work for a two-page PDF 18 ms; hybrid search p95 on 50,000 profiles 146 ms (< 500 ms); deep ranking of 100 candidates: 0.2 s of orchestration overhead, 10 parallel calls in 10 waves, so the 3-minute target holds while each AI call takes under 18 s (measured with a stand-in provider that waits a fixed time, not with Claude).
- Packaged engine measured by CI (best of 3): macOS arm64 ready in 1.42–1.87 s, 85 MB locked, 202 MB idle; Windows first 3.49 s as a one-file engine, then **0.75 s as a one-folder engine (0.76 s installed by the NSIS installer)**, 80 MB locked, 133 MB idle (ADR-054). Installers: Windows 235 MB (NSIS + MSI), macOS 131 MB (DMG).
- Earlier sections unchanged: matching nDCG@10 0.991; paired-CV test 60/60 identical, score change 0; injection held-out 181/182 (99.5 %), development 270/270, 0 false flags; erasure and audit checks pass.
- The M1 section of this run overlapped with two test suites started by mistake and OCR timed out under load (53/60 read, one protected-attribute leak from a file whose OCR failed). Re-run alone on an idle machine with no code change: 60/60 read, 0 leaks of any kind, as in M6. The note is in the report.

### Tests
- Engine: 208 pytest tests (14 new: backup create, list, prune, verify, wrong password with back-off, damaged and foreign files, newer-schema refusal, restore round trip, restore while locked, daily automatic backup, dashboard alerts; demo workspace, demo refused while unlocked, real data untouched by a demo session).
- UI: 28 Vitest tests (restore form); 31 Playwright tests (new `m7.spec.ts`: back up, change, restore; demo from the lock screen and back to real data).
- Shell: `cargo check` and `cargo test` with the updater and process plugins.

## M6 — Responsible AI (0.7.0)

### Added
- **Consent and source per candidate (Candidate → Privacy):** consent status (not recorded, given, refused, withdrawn) with date and note, a legal hold date, and where each CV came from (upload, watched folder, mailbox).
- **Voluntary self-identification:** gender, age band, nationality (local/other) and disability, only if the candidate chose to give them. Stored in its own table and read only by the fairness monitor, erasure and export; a test fails if any other module reads it; the values never enter the audit log.
- **Retention:** a configurable period (default 24 months after the last update, decision, note, email or file), with anonymization (keeps titles, dates, skills, scores and the decision log for statistics; removes identity, files, notes, emails, employers, institutions and AI text) or full deletion. Withdrawn consent always means erasure; legal holds and open hiring processes are kept. Applied daily by a maintenance thread when "apply automatically" is on, or on demand with a preview.
- **Erasure and export:** erasure now also removes AI caches and feedback, kits, scorecards, assistant threads, self-identification and duplicate files; only the audit entry with the record ID remains. "Export personal data" downloads a ZIP with everything held about the person (JSON and the original files).
- **Tamper-evident audit log:** every entry is hash-chained to the previous one; the database rejects edits and deletions; entries from earlier versions are sealed at unlock. Candidate and document views (with the blind flag), exports, fairness views, privacy changes and failed unlocks are logged. Filter, "Verify integrity" and CSV export on the new Privacy & fairness page.
- **Fairness monitor:** per job and attribute, selection rates per self-declared group for recruiter decisions (shortlisted or later) and for AI tiers; the four-fifths rule as a warning, groups under five people not compared; daily and on-demand snapshots.
- **Blind review completed:** document text is masked in place (same length, so evidence still lines up), page images are hidden, file names hidden, graduation dates always and university names optionally hidden.
- **Prompt-injection hardening:** detection runs on normalized text (full-width and compatibility forms, zero-width and direction-override characters, Cyrillic and Greek look-alikes, accents and Arabic diacritics, leetspeak, spaced-out letters, lines split in two) and decodes Unicode tag characters and Base64; many more English, French and Arabic patterns (notes to an AI, scoring demands, role changes, chat-format markers). Smuggling characters are removed from the stored text after the scan.
- **Security:** after five wrong master passwords each attempt waits twice as long (2 s up to 5 min); the UI locks the vault after 15 minutes without input (configurable, 0 = off).
- **`docs/COMPLIANCE.md`:** what the software does with personal data, its safeguards and a mapping to GDPR, Lebanon Law 81/2018, the Saudi PDPL, the UAE PDPL and the EU AI Act, with known limitations and a go-live checklist. Not legal advice and not a certification.
- **Evaluation:** `make eval` adds an M6 section (`--privacy-n 0` skips it). ADR-044 to ADR-049.

### Results (reports/eval_2026-12-18.md)
- Paired-CV fairness test: 60 corpus CVs, each paired with a copy differing only in name, gender, age or date of birth, nationality, marital status, religion and contact details: identical model input for 60/60 pairs, largest score change 0.
- Prompt injection: held-out set (written after tuning, never tuned on) 181/182 detected (99.5 %), 0 false flags on 20 clean texts; development set 270/270 with 0 false flags on 68 clean texts that use the same words (prompt engineering, system administrator, ranked top 5). Hidden text never reached the document text. The one miss is a spaced-out phrase glued to a comma.
- Erasure of 20 candidates with history, notes and contact details: 0 traces in any table outside the audit log; anonymization of 20: 0 names or e-mails left, 40 decision-log entries kept.
- Audit chain: edits, deletions, forged entries and back-dated entries made outside the app all detected.
- Fairness monitor: planted disparity (20 % vs 60 %) flagged; balanced pool (45 % vs 50 %) not flagged; small groups reported as insufficient.
- Earlier sections unchanged; the M1 injection check stays 6/6 with 0 false flags. This run had no OCR timeouts, so the identifier leaks seen in the 2026-12-17 run (files whose OCR timed out under load and which the app retries) did not occur.

### Fixed
- The architecture document announced idle auto-lock for M6; it is now built.

### Tests
- Engine: 194 pytest tests (27 new: audit chain, sealing and API; erasure leaves no trace; anonymization keeps statistics; export contents; retention with holds, open processes, withdrawn consent and the delete action; self-identification isolation; four-fifths cases; blind masking; normalization of disguises; tag and Base64 payloads; injection corpus rates; password backoff; M6 evaluation guards).
- UI: 26 Vitest tests (3 new: fairness table and small groups, retention confirmation and broken audit chain, candidate privacy form) and 29 Playwright end-to-end tests (3 new: consent, self-identification and ZIP export; retention plan, fairness snapshot, audit filter, integrity check and CSV; blind review hides identity and is logged).

## M5 — Workflow (0.6.0)

### Added
- **Pipeline:** one Kanban board per job (New → Screened → Shortlisted → Interview → Offer → Hired / Rejected / On hold). Add candidates from match results, a candidate page or re-discovery; drag or "Move". Every stage change needs a reason and is written to the decision log, which the database keeps append-only. Reordering inside a column needs no reason. Cards show days in stage, a stale marker after 14 days, AI score and tier, notes and the next reminder. Nothing moves a card on its own.
- **Candidate workflow tab:** pipelines with Move and "add to a job's pipeline", notes with a 1–5 rating (general or per job), reminders with overdue marking, the candidate's emails and a full timeline (CV received, stages with reasons, matches, notes, reminders, kits, emails).
- **Interview kit:** the `interview_kit` v1 prompt (deep tier, de-identified CV) writes one question per focus point chosen in code (missing must-haves, claims to verify, consistency flags, core criteria) with why, a verified quote, strong-answer guidance, red flags and follow-ups, and 1–4 scorecard anchors. Questions about protected topics are removed in code and counted. Scorecards per interviewer with a weighted score computed in code; Word download (right to left in Arabic). Model, prompt version, time and confidence shown; "Report error".
- **Email:** built-in Arabic and English templates (application received, interview invitation, regret) plus custom ones, edited in Settings; placeholders filled locally. A draft is sent only after the recruiter ticks the approval box (SMTP with STARTTLS, SSL or none; password in the OS keychain), or "Approve and copy" to send from their own program. After a move to Interview or Rejected the board offers the matching draft.
- **Talent re-discovery:** people who reached the shortlist or later for another job (rejected counts only after an interview), or were rated strong or potential elsewhere, who pass this job's knock-outs with a structured fit of 50+; added only by the recruiter.
- **Talent assistant:** questions answered only from records retrieved in code (jobs, AI match results with verified quotes or the code ranking, coverage and pool statistics, search). Out-of-scope questions, questions filtering on protected attributes and questions with no records are refused locally, before any model call. Records and question are de-identified together; code removes unknown citation labels and quotes not found in the records and flags uncited answers. Citations link to candidates and jobs; threads are kept and erased with the candidate. Local-only mode lists the records without an answer.
- **Dashboard:** pipeline health per job and reminders due.
- **Evaluation:** `make eval` adds an M5 section (`--workflow-n 0` skips it).

### Results (reports/eval_2026-12-17.md)
- Assistant local layer on 5,000 profiles: 10/10 in-data gold questions (Arabic and English) answered from the right records; 8/8 questions beyond the data and 6/6 protected-attribute questions refused locally; retrieval median 71 ms, max 102 ms.
- Decision log: moves without a reason (empty or blank) refused; editing the log blocked by the database.
- Email guard against a local SMTP sink: unfilled placeholders, missing or non-boolean approval and re-sending all refused; nothing reached the sink before approval, 2 approved messages after; the Arabic message has a right-to-left HTML part.
- Board with 500 candidates 6 ms; pipeline health 1 ms; re-discovery 3 ms.
- Assistant answers and interview kits written by a model: not measured yet (needs a real API key; never simulated).

### Fixed
- "Report error" on assistant answers was rejected by the engine.
- A flaky first-run check in the M1 end-to-end test (two headings briefly shared a name).

### Tests
- Engine: 167 pytest tests (13 new: pipeline add/move/reason/order, decision log append-only, notes and reminders, timeline, re-discovery, health; kit focus points, protected-topic removal, quote check, scorecards, DOCX; templates, drafts, approval guard, SMTP sink delivery; assistant grounding and citation checks, local refusals, local-only mode, de-identification of names in the question).
- UI: 23 Vitest tests (4 new: pipeline columns and reason-required move, assistant citation links and refusals) and 26 Playwright end-to-end tests (5 new: mail set-up against a local SMTP sink; the full hiring flow from ranking to pipeline, moves with reasons, an approved interview invitation delivered to the sink, a rejection, decision log, notes, reminders, timeline and dashboard; interview kit refused in Local-only mode; re-discovery; assistant refusal and local-only records).

## M4 — Decide & insight (0.5.0)

### Added
- **Comparison room (2–5 candidates):** pick candidates from a match (or open `/compare` directly); one table and an overlaid radar (0–4 per criterion; with more than three candidates one is highlighted and the rest are grey, so colour never carries identity alone, and a table view is always shown); side-by-side columns with score, tier, years, knock-outs failed, availability, expected salary against the job's internal budget, and strengths and risks computed in code (a strength needs a verified quote). "Evaluate missing" scores only candidates without a current result, as a separate run that never replaces the job's ranking. Blind mode hides names.
- **Pairwise tie-breaker:** when two scores are within 5 points the room offers a head-to-head. The `pairwise_comparison` v1 prompt (deep tier) reads both de-identified CVs criterion by criterion **in both orders**; code keeps only verdicts that agree across the two orders, names the heaviest agreed criterion as the one that separates them, and reports "unclear" when the orders disagree, so a judge that favours whichever CV it reads first can never decide. Quotes are located in each CV; "Candidate A/B" become names locally.
- **Decision memo:** the `decision_memo` v1 prompt receives a de-identified brief (candidates labelled #1–#5, scores, tiers, criteria and verified quotes; no CV, name or salary) and returns a recommendation, reasons, risks, next steps and confidence; names, the evidence trail and the hiring team's own pick are added in code. Every candidate must be evaluated first. One-page PDF (Arabic shaped and laid out right to left, bundled DejaVu Sans so the text layer maps back to letters) and Word (bidi paragraphs and tables). Model, prompt version, time and confidence are shown and printed; "Report error" on every memo, pairwise result and match.
- **Excel exports:** shortlist of a match run, comparison (summary and per-criterion evidence sheets) and the insights report; right-to-left sheets in Arabic, frozen headers, numbers stored as numbers.
- **Gap heatmap:** for every open job, how many people in the archive meet each criterion (index facets; AI scores where no structured check exists), as well covered / scarce / absent / unknown; each cell prints its count.
- **Strategic options (code):** hire externally when at least three people meet every must-have; train the closest stretch or potential candidates whose gaps are marked trainable; or redefine the role using the market check's best relaxation and ~30% fewer years. Each option says what it rests on.
- **Pool analytics:** skills, experience bands, seniority, education, geography and languages across active candidates; sources (folder, email, upload) with how many were evaluated and how many reached a strong or potential match.
- **Skills trend:** the share of recent CVs (last 180 days) against earlier ones per skill, beside demand from open jobs; emerging skills and unmet demand listed, drawn as a dumbbell chart.
- **UI:** Compare and Insights pages in the sidebar; compare checkboxes (up to 5) and Excel export on match results; a budget field on job profiles (internal, never in the advert or prompts); Arabic and English throughout. Chart colours from a palette checked for colour-blind separation in light and dark mode.
- **Erasure** also removes pairwise results and memos naming the candidate, their cached AI answers and feedback.
- **Evaluation:** `make eval` adds an M4 section: heatmap counts against the synthetic ground truth, latency on 20,000 profiles, the tie-breaker's position-bias guard, and export checks (PDF text layer and fonts, DOCX and XLSX direction, read back in LibreOffice when installed). `--decide-n 0` skips it.

### Results (reports/eval_2026-12-17.md)
- Heatmap: 36/36 criteria with a structured check within 2% of the synthetic truth, 36/36 with the same coverage level.
- 20,000 profiles: heatmap of one job 27 ms, of all five 58 ms; strategic options 45 ms; pool analytics 52 ms; skills trend 64 ms. Memo PDF 23–29 ms, DOCX 32–36 ms.
- Position-bias guard: a judge that always prefers the first CV wins 0/200 pairs; an evidence-following judge keeps 200/200 verdicts.
- Exports: Arabic and English memo PDFs one page, fonts embedded, text present; DOCX right to left in Arabic only; XLSX right to left with numeric cells; memo.docx and the comparison workbook open in LibreOffice with Arabic text intact.
- Pairwise verdicts and memo wording: not measured yet (needs a real API key; never simulated).

### Fixed
- The Arabic memo PDF used the renderer's built-in Arabic fallback, whose text layer turned lam (ل) into another character, breaking copy and search; a bundled font fixes it.

### Tests
- Engine: 154 pytest tests (12 new: comparison view and strengths, pairwise combination in both orders and its routes, memo brief de-identification, evaluate-first, PDF/DOCX/XLSX contents, blind mode, erasure; heatmap levels, strategic options, pool analytics and skills trend).
- UI: 19 Vitest tests (5 new: chart helpers and name substitution, comparison room picker, radar and memo) and 21 Playwright end-to-end tests (4 new: local-only comparison with Excel export, insights and report, radar, tie-breaker and memo with recorded screenshots, the Arabic pass).

## M3 — Jobs & matching (0.4.0)

### Added
- **Job Profile Studio:** create a job from a pasted description, a title only, a file (PDF/DOCX/… read in the parsing sandbox), a blank profile, or "find more like this" from a candidate (drafted in code from the structured profile, no AI, no personal attributes). The AI drafter (`job_profile` v1, deep tier, contact details tokenized, text treated as untrusted data) returns plain words that code maps to taxonomy ids; weights come from its 1–5 importance, computed in code; a "native" language level is capped at fluent. Nothing is saved until the recruiter clicks Create; words that asked for protected attributes and words not found in the taxonomy are listed.
- **Profiles:** purpose, responsibilities, location, years, occupations and up to 30 criteria (skill, experience, competency with behavioural indicators, education, language, certification, location, role, other), each with must-have and trainable flags and a weight; weights always sum to 100 (sliders rebalance the others in proportion). Must-haves with a structured check are knock-outs applied in code. Every change is a new immutable version.
- **Proxy-bias guard (code):** warns on criteria and text that can stand in for age (graduation years, "young", maximum experience), gender, nationality, religion, marital status, appearance, health, "native speaker" and neighbourhoods, in Arabic, English and French, live while editing. "Lebanese labour law" is not flagged; "Lebanese nationals" is.
- **Market-reality check:** how many people in the archive meet each must-have and all of them, what relaxing each one would add, and the effect of asking ~30% fewer years ("139 of 3,000 meet all must-haves; relaxing IFRS expands to 971").
- **Three-stage matching:** (1) knock-outs as SQL over the facet tables; (2) a structured pre-score in code (share of each criterion met, occupation fit) fused by RRF with hybrid retrieval of the job text, top N (default 100); (3) the `criterion_scoring` v1 prompt (deep tier) scores the de-identified CV against every criterion on a 0–4 BARS scale with quotes, a recommendation paragraph, confidence, transferable skills and trainable gaps. The Match Score (Σ weight × score/4), the tier (Strong, Potential, Stretch, Not a match) and the hidden-gem flag are computed in code; quotes are located in the CV, and a score of 2+ without a verifiable quote is marked. Six evaluations run in parallel; results stream into the page as they finish; a run can be stopped. Without an API key or in Local-only mode, stages 1–2 still rank and the reason is shown. No candidate is rejected automatically.
- **Re-scoring:** saving a new version re-runs the job's latest match in the background with the same settings; answers are cached per CV version, job version, prompt version and model.
- **Reverse matching:** each candidate page lists the open jobs that fit best, with the must-haves they miss, and the latest AI score when there is one.
- **Bilingual job description:** `job_description` v1 writes the advert in Arabic and English (inclusive wording) from the profile; download as DOCX (Arabic right-to-left, then English).
- **Five synthetic sample jobs** (Finance Manager, Data Engineer, محاسب أول, HR Manager, Cybersecurity Engineer) loaded in one click.
- **Erasure** also removes a candidate's match results, their cached AI answers and feedback.
- **UI:** Jobs list and creation panel; job studio with Profile, Market check, Matching, Job description and Versions tabs; Matching overview of every open job; "Best jobs for this candidate" and "Find more like this" on the candidate page; Arabic and English throughout.
- **Evaluation:** `make eval` adds a matching section: nDCG@10 and P@10 of the code ranking against graded gold relevance from the synthetic ground truth, knock-out agreement, the market check, fairness pairs and latency on 20,000 profiles. `make eval-ai` adds stage 3: nDCG@10 after the AI re-rank and score stability over three independent runs.

### Results (reports/eval_2026-12-17.md)
- nDCG@10 of the code ranking: 0.991 (mean of the 5 sample jobs; four at 1.000, Data Engineer 0.957); P@10 = 1.0 for all. Read with the caveat in the report: the gold and the pre-score use the same criteria.
- Fairness pairs: 20/20 CVs differing only in name, date of birth, gender, marital status, nationality and religion reach the model as identical text.
- Stages 1–2 on 20,000 profiles: 84–111 ms per job; market check 8–44 ms.
- Stage 3 and score stability: not measured yet (needs a real API key; never simulated).

### Tests
- Engine: 142 pytest tests (25 new: profile rules, proxy guard in three languages, AI-draft mapping, draft API payload, CRUD and versions, clone, market counts, nDCG ≥ 0.8 on the code ranking, deep matching with a deterministic test double (scores and tiers recomputed, unverified quotes, cache), local-only and missing-key paths, background re-scoring with an isolated failure, tier rules, erasure, bilingual description and DOCX).
- UI: 14 Vitest tests (5 new: weight arithmetic, job studio editing and saving, match results with tiers, gems and evidence) and 17 Playwright end-to-end tests (3 new: sample jobs with sliders and a fairness warning, market check with code ranking and reverse matching, AI drafting refused in Local-only mode).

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

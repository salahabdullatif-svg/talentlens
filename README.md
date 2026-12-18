# TalentLens

Desktop AI talent-intelligence system for CV management, evaluation, matching and workforce planning.
Arabic and English, local-first, encrypted, with human decisions and evidence behind every AI output.

- Architecture: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)
- Roadmap and acceptance criteria: [`docs/ROADMAP.md`](docs/ROADMAP.md)
- Decisions (ADRs): [`docs/DECISIONS.md`](docs/DECISIONS.md)
- Changes per milestone: [`CHANGELOG.md`](CHANGELOG.md)
- User guide: [English](docs/USER_GUIDE_EN.md) · [العربية](docs/USER_GUIDE_AR.md); administrators: [`docs/ADMIN_GUIDE.md`](docs/ADMIN_GUIDE.md)

## Layout

```
apps/desktop/          Tauri 2 shell (src-tauri) + React/TypeScript UI (src)
engine/                Python sidecar: vault, database, AI layer, API
prompts/               Versioned LLM prompts (name/vN.md)
engine/evaluation/     Synthetic corpus generator and evaluation runner
reports/               Evaluation reports
scripts/               dev-engine.mjs (browser dev), build_sidecar.py (PyInstaller)
docs/                  Architecture, roadmap, decisions
```

## Development

Requirements: Python 3.12+, Node 22, Rust stable; on Linux also the WebKitGTK 4.1 dev packages.

Set up the engine:

```bash
cd engine && python -m venv .venv && .venv/bin/pip install -e ".[dev]"
```

Run the UI in a browser against a real engine (in-memory keychain, data in `.dev-data/`):

```bash
cd apps/desktop && npm ci && npm run engine:dev
```

```bash
cd apps/desktop && npm run dev
```

Run the desktop app (Tauri starts the engine from `engine/.venv` in debug builds):

```bash
cd apps/desktop && npx tauri dev
```

## Importing CVs (M1)

Drop files or ZIP archives on the dashboard, add a watched folder or an IMAP mailbox in **Settings → Sources**, or import a CSV/Excel sheet. Files are parsed locally; the AI step needs an API key and Local-only off, otherwise documents wait and resume when that changes. Low-confidence results, injection suspicions and possible duplicates go to the **Review** queue.

Optional tools, detected at start-up and shown on the dashboard:
- **Tesseract** with `ara`, `eng` and `fra` data, for scanned CVs (or set its path in Settings).
- **LibreOffice** (`soffice`), for legacy `.doc` files.

## Search and the Intelligence Card (M2)

- **Search** (sidebar, or type in Ctrl+K): write a request in Arabic, English or French ("محاسبين في الخليج يتقنون الفرنسية", "data engineers in the GCC with Python, 5+ years"). It becomes filter chips you can remove or extend; words about gender, age, marital status, religion, nationality or health are shown as ignored and never filter anyone. The Boolean mode accepts `AND`/`OR`/`NOT` (also `أو`/`ليس`/`بدون`), `"phrases"`, `-exclude`, `title:`, `skill:` and `prefix*`. Every result says why it matched.
- **Meaning-based ranking** needs the optional local model: Settings → Meaning-based search → Download model. Nothing is sent outside the computer for it.
- **Organize:** select results to add them to a pool/shortlist or a tag; a smart tag stores the current filters and applies to whoever matches; save a search to run it again.
- **Intelligence card:** on a candidate page, open the "Intelligence card" tab and generate it (cloud AI on de-identified text; not available in Local-only mode). Click any quote to see it in the CV. Consistency flags are for you to check and never change the score.

## Jobs and matching (M3)

- **Jobs** (sidebar): load the five sample jobs, or create one from a pasted description, a title, a file or a blank profile (the AI drafts it; nothing is saved until you click Create). On a candidate page, "Find more like this" drafts a job from that profile in code.
- **Profile:** edit criteria, must-haves and weights (they always total 100%). Fairness warnings appear while you type, for example on "native speaker", graduation years or a maximum experience.
- **Market check:** how many people in your archive meet the must-haves, and what relaxing one would change.
- **Matching:** knock-outs in code, a ranked shortlist, then (with an API key and Local-only off) an AI score per criterion with quotes from the CV. Tiers, hidden gems and the Match Score are computed in code and are suggestions: you decide. Saving a new version re-scores in the background.
- **Job description:** generate the Arabic and English advert and download it as DOCX.

## Comparing and insights (M4)

- **Compare:** tick 2–5 candidates in a job's match results and click Compare. The room shows a radar, side-by-side columns and the evidence for every criterion. "Evaluate missing" scores the rest (with an API key, Local-only off).
- **Tie-breaker:** when two scores are within 5 points, run a head-to-head; it names the criterion that separates them, or says it is unclear.
- **Decision memo:** generate a recommendation memo, then download it as PDF or Word. You decide; the memo shows the model, prompt version and confidence.
- **Insights** (sidebar): gap heatmap for open jobs with strategic options, pool analytics, and the skills trend; download everything as Excel. All computed locally.

## Hiring workflow and assistant (M5)

- **Pipeline** (sidebar): one Kanban board per job (New → Screened → Shortlisted → Interview → Offer → Hired / Rejected / On hold). Add people from match results, a candidate page or "Past applicants worth a look". Drag a card or click Move; every stage change asks for a reason and is kept in the decision log, which cannot be edited.
- **Candidate page → Workflow:** pipelines, notes with a 1–5 rating, reminders (due ones appear on the Dashboard), emails and the full timeline.
- **Candidate page → Interview kit:** questions aimed at the candidate's gaps and claims for one job, what a strong answer looks like, red flags, follow-ups and a 1–4 scorecard; download as Word. Questions on protected topics are removed automatically.
- **Email:** after moving someone to Interview or Rejected, the board offers an invitation or regret draft (Arabic or English). Nothing is sent until you tick the approval box and click Send, or "Approve and copy" to send from your own mail program. Set up SMTP in Settings → Outgoing mail (the password goes to the system keychain) and edit the templates there.
- **Assistant** (sidebar): ask about your candidates and jobs; answers cite records ([C1], [J1]) that link to the candidate or job. Questions beyond your data, or that filter on age, gender, religion, nationality or marital status, are refused. In Local-only mode it lists the records it found without writing an answer.

## Privacy, fairness and audit (M6)

- **Candidate page → Privacy:** consent (status, date, note), a legal hold date, where the CV came from, voluntary self-identification (only if the candidate chose to give it; never used for scoring), and "Export personal data (ZIP)". "Erase" removes the person everywhere.
- **Privacy & fairness** (sidebar): the retention plan (who is due, who is kept and why, apply now), the fairness monitor per job (selection rates per self-declared group, four-fifths warnings, snapshots) and the audit log (filter, verify integrity, export CSV).
- **Settings → Privacy:** blind review (hides names, contact details, page images, graduation dates and optionally universities), retention period and action (anonymize or delete), automatic retention, and the auto-lock delay.
- Compliance notes for GDPR, Lebanon Law 81/2018, Saudi PDPL, UAE PDPL and the EU AI Act: [`docs/COMPLIANCE.md`](docs/COMPLIANCE.md) (not legal advice).

## Backups, demo and updates (M7)

- **Settings → Backups:** daily encrypted backups (on by default, keep 7, folder of your choice), "Back up now", and restore with a check of the file and password first; the previous data is kept in `pre-restore-<time>/`. The lock screen also offers "Restore from a backup" (new computer) and "Try the demo".
- **Demo Mode:** 300 synthetic candidates, five sample jobs and a pipeline in a throwaway database, deleted when you leave it.
- **Settings → Updates:** signed updates through the Tauri updater in release builds that carry an update key (see the admin guide for setting it up).
- **Dashboard → Needs attention:** retention deadlines, backups, failed files and the AI budget.

## Users, roles and sync (M8, optional)

- **Settings → Users and roles:** turn on user accounts (Admin, HR Manager, Recruiter, Hiring Manager). Each user has a key slot in `vault.json`. The engine checks the role on every request, and hiring managers get read-only access to the jobs assigned to them.
- **Settings → Sync between computers:** a shared folder holds encrypted change files and daily encrypted snapshots. Merging is per column, and the later edit wins. A new computer joins from the lock screen. See the admin guide, ADR-055 and ADR-056.

## Evaluation

```bash
make eval
```

Generates the synthetic 60-CV corpus (`engine/evaluation/corpus/`, not committed) and writes `reports/eval_<date>.md`: text accuracy, language, injection detection, identifier leaks, evidence location, dates and duplicates; since M2 it also runs the 20 gold search queries and the 50,000-profile latency benchmark (`--search-n 0` skips it), and since M3 the matching evaluation: nDCG@10 of the code ranking for the five sample jobs, fairness pairs and latency on 20,000 profiles (`--match-n 0` skips it), and since M4 the heatmap against the ground truth, insight latency, the tie-breaker's position-bias guard and export checks (`--decide-n 0` skips it), and since M5 the assistant's scope and refusals on gold questions, the decision-log and email-approval guards against a local SMTP sink, and pipeline latency (`--workflow-n 0` skips it), and since M6 the paired-CV fairness test, prompt-injection detection on a development and a held-out corpus, erasure and anonymization completeness, audit-chain tampering and the fairness monitor (`--privacy-n 0` skips it), and since M7 the Section 9 performance checks: engine cold start and memory, local import work for a two-page PDF and deep-ranking orchestration for 100 candidates (`--no-perf` skips it; `--sidecar PATH` measures a packaged engine), and since M8 the sync convergence test: three computers over the real API with 600 random concurrent edits each and late file delivery, a late joiner, every shared table compared row by row (`--sync-ops 0` skips it). With `ANTHROPIC_API_KEY` set, `make eval-ai` also reports extraction F1, the AI re-ranking and score stability over three runs.

## Tests

```bash
cd engine && .venv/bin/pytest
```

```bash
cd apps/desktop && npm run typecheck && npm test && npm run e2e
```

```bash
cd apps/desktop/src-tauri && cargo test
```

## Packaging

```bash
engine/.venv/bin/python scripts/build_sidecar.py
```

On Windows this builds a one-folder engine (`binaries/talentlens-engine-<triple>.exe` plus `binaries/_internal/`, bundled as a resource by `tauri.windows.conf.json`); elsewhere a one-file engine. `--onefile` / `--onedir` override the default (ADR-054).

```bash
cd apps/desktop && npx tauri build
```

Windows (NSIS/MSI) and macOS (DMG) installers are built by GitHub Actions (`.github/workflows/ci.yml`) and attached to each run as artifacts; the package job also measures the packaged engine's start-up and memory. Pushing a `v*` tag runs `.github/workflows/release.yml`, which builds the installers and drafts a GitHub release, with signed update bundles and `latest.json` when the update key is configured (ADR-051, [`docs/ADMIN_GUIDE.md`](docs/ADMIN_GUIDE.md)). Installers are not code-signed until signing certificates are provided (ADR-011).

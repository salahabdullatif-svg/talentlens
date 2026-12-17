# TalentLens

Desktop AI talent-intelligence system for CV management, evaluation, matching and workforce planning.
Arabic and English, local-first, encrypted, with human decisions and evidence behind every AI output.

- Architecture: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)
- Roadmap and acceptance criteria: [`docs/ROADMAP.md`](docs/ROADMAP.md)
- Decisions (ADRs): [`docs/DECISIONS.md`](docs/DECISIONS.md)
- Changes per milestone: [`CHANGELOG.md`](CHANGELOG.md)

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

## Evaluation

```bash
make eval
```

Generates the synthetic 60-CV corpus (`engine/evaluation/corpus/`, not committed) and writes `reports/eval_<date>.md`: text accuracy, language, injection detection, identifier leaks, evidence location, dates and duplicates; since M2 it also runs the 20 gold search queries and the 50,000-profile latency benchmark (`--search-n 0` skips it), and since M3 the matching evaluation: nDCG@10 of the code ranking for the five sample jobs, fairness pairs and latency on 20,000 profiles (`--match-n 0` skips it), and since M4 the heatmap against the ground truth, insight latency, the tie-breaker's position-bias guard and export checks (`--decide-n 0` skips it). With `ANTHROPIC_API_KEY` set, `make eval-ai` also reports extraction F1, the AI re-ranking and score stability over three runs.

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

```bash
cd apps/desktop && npx tauri build
```

Windows (NSIS/MSI) and macOS (DMG) installers are built by GitHub Actions (`.github/workflows/ci.yml`) and attached to each run as artifacts. Builds are unsigned until signing certificates are provided (ADR-011).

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

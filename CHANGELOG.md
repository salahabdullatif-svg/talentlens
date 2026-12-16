# Changelog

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

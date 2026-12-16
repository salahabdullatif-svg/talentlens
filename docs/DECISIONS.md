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

## ADR-009 Secrets handed to sidecar over stdin
**Decision:** Rust generates the session token and unwraps the DB key, then writes both to the sidecar's stdin as one JSON line at spawn. **Consequences:** Nothing sensitive in argv, environment or files.

## ADR-010 Embedding model delivered on first use
**Decision:** BGE-M3 int8 ONNX is downloaded once (checksum-verified) instead of bundled. **Consequences:** Installer stays small; offline installs need a side-loaded model file (documented in admin guide).

## ADR-011 Builds through CI
**Context:** Development container is Linux. **Decision:** GitHub Actions matrix builds Windows (NSIS/MSI) and macOS artifacts; unsigned until the organization supplies signing certificates. **Consequences:** Windows SmartScreen warnings on dev builds.

## ADR-012 Model names configurable
**Decision:** Two tiers in Settings: `fast` (bulk extraction) and `deep` (evaluation/comparison), defaulting to current Claude Haiku-class and Opus-class model IDs respectively; never hard-coded in business logic.

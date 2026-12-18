# TalentLens — Roadmap

Every milestone ends with: runnable app, green CI (pytest + Vitest + Playwright), changelog entry, and a report (built / how to run / tests & evals / limitations / next).

| # | Scope | Acceptance criteria |
|---|---|---|
| **M0** Skeleton | Monorepo layout; Tauri 2 + React shell with Arabic/English RTL/LTR switching and dark/light themes; navigation for all 10 sections (empty states only); Python sidecar with health endpoint, session-token auth, 127.0.0.1 binding; SQLCipher DB with migrations; master-password unlock (Argon2id); Settings screen storing the Anthropic API key in the OS keychain; `LLMProvider` interface + Anthropic implementation + connection test; CI on Linux/Windows/macOS | App launches; sidecar health check green in UI; DB file unreadable without key (test); API key never on disk in plaintext (test); RTL Playwright snapshot passes; CI builds an unsigned Windows installer artifact |
| **M1** Ingestion ✅ | Drop files/folders/ZIP, watched folders, IMAP connector, CSV/Excel importer with column mapping; parsing + OCR; Arabic normalizer; injection scan; de-identification; structured extraction with spans; dedup + versioning with diff; Review Queue with side-by-side correction; persistent queue with pause/resume; synthetic 60-CV corpus generator + gold labels | 60-CV corpus imports without UI freeze; extraction field-level F1 reported in `reports/`; restart mid-import resumes |
| **M2** Search & cards ✅ | ISCO/ESCO classification; FTS5 + BGE-M3 vectors + filters with RRF; NL search (ar/en) → filters; saved searches, tags, pools; Candidate Intelligence Card with general profile score, consistency flags, clickable evidence in CV viewer | 20 gold NL queries (10 ar, 10 en) pass; hybrid search < 500 ms on 50k synthetic records |
| **M3** Jobs & matching ✅ | Job Profile Studio (from text/file/title/clone), weights summing to 100, proxy-bias warnings, versioning; 3-stage matching with streaming results; tiers; hidden gems; reverse matching; market-reality check | 5 sample jobs ranked; nDCG@10 and score-stability (≤ 3 pts over 3 runs) reported |
| **M4** Decide & insight ✅ | Compare room (2–5, radar, evidence table), pairwise tie-breaker, decision memo PDF/DOCX, gap heatmap, pool analytics dashboard, strategic recommendations, skills trend radar | Exports open correctly in Word/Excel/PDF readers with Arabic shaping |
| **M5** Workflow ✅ | Kanban pipeline, notes, reminders, timeline, decision log (mandatory reason), interview kit, bilingual email templates with explicit send approval, talent re-discovery, RAG assistant with citations | End-to-end hiring flow on demo data via Playwright; assistant refuses out-of-data questions |
| **M6** Responsible AI ✅ | Blind mode, fairness monitor (four-fifths), retention + anonymization, erasure/export, full audit log, injection hardening, `COMPLIANCE.md` | Paired-CV fairness test: protected-attribute changes alter scores by 0; injection detection rate reported ≥ 95 % on corpus |
| **M7** Ship ✅ (except Windows engine cold start: 3.5 s, ADR-052) | Packaging (NSIS/MSI, DMG), auto-update, encrypted backups/restore, performance tuning, user guides ar/en, admin guide, Demo Mode | Installers built in CI; performance targets in §9 measured and met |
| **M8** (opt.) | Multi-user roles + encrypted multi-machine sync | Two machines converge under concurrent edits |

## Dev-environment note
Development happens in a Linux container: the UI is tested in browser mode against the real engine, and Windows/macOS installers are produced by GitHub Actions.

# TalentLens — Compliance notes

> **Not legal advice, not a certification.** This document describes what TalentLens does and
> how its features map to obligations in the laws below. Whether a given use is lawful depends
> on the organization using it, its purposes, its notices and contracts, and local guidance.
> TalentLens has not been audited or certified against any of these laws. Have counsel review
> your deployment, and check the current text and dates of each law: several are new and their
> implementing rules are still being issued.

TalentLens is a desktop tool. The organization that installs it decides why and how candidate
data is processed, so under every law below **the organization is the controller** and is
responsible for compliance. The software helps by building the safeguards in. When cloud AI is
used, the AI provider (Anthropic) processes de-identified CV text on the organization's behalf
and is a processor or service provider under the organization's own agreement with it.

## 1. What the software does with personal data

| Data | Where it lives | Leaves the computer? |
|---|---|---|
| CV files and extracted text | Encrypted database (SQLCipher, key from the master password via Argon2id) | Never as files |
| Name, contact details, ID numbers, address | Separate `candidate_identity` table | Never. Removed and replaced by placeholders before any AI call |
| Protected attributes written in the CV (date of birth, gender, marital status, religion, nationality, photo, health) | `candidate_identity.protected` only | Never. Removed before any AI call and never read by scoring |
| Voluntary self-identification (gender, age band, nationality, disability), only if the candidate chose to give it | `candidate_self_id`, read only by the fairness monitor, erasure and export | Never |
| Profile, scores, evidence, notes, decisions, emails | Encrypted database | De-identified profile text and job criteria go to the AI provider when cloud AI is on. Emails go only to the recipient, only after a person approves them |
| Audit log | Encrypted database, hash-chained | Only if exported by a user |

**Local-only mode** (Settings → Privacy) blocks every cloud AI call. Search, the code ranking,
the pipeline, insights, privacy features and the assistant's record retrieval keep working.

## 2. Built-in safeguards

| Safeguard | What it does | Where |
|---|---|---|
| Human decision | No feature rejects, moves or emails a candidate on its own. Every stage change needs a reason and goes to an append-only decision log | Pipeline, ADR-040 |
| Explanations with evidence | Every AI score shows each criterion, the quote it rests on (located in the original CV) and its confidence. Unverified quotes are marked | Matching, comparison room |
| Protected attributes excluded | Removed before any model call, never read by scoring, and refused as filters by search and the assistant. The paired-CV test in `make eval` checks that changing them changes nothing a model receives | ADR-004, ADR-027, `make eval` |
| Proxy-bias guard | Warns when a job criterion can stand in for a protected attribute (age limits, "native speaker", graduation year, nationality, photo, marital status) | Job studio, ADR-030 |
| Blind review mode | Hides name, contact details, photo and page images, masks identity in the CV text, hides graduation dates and (optionally) university names | Settings → Privacy, ADR-047 |
| Fairness monitor | Selection rates per self-declared group for each job, with the four-fifths rule as a warning and a minimum group size; snapshots are kept. Works for recruiter decisions and AI tiers | Privacy & fairness page, ADR-046 |
| Consent and source | Consent status, date and note per candidate; where each CV came from (upload, watched folder, mailbox) | Candidate → Privacy |
| Retention | Configurable period (default 24 months after last activity); anonymize (keep statistics only) or delete; withdrawn consent always means full erasure; legal holds and open hiring processes are kept; runs daily | Settings, Privacy & fairness page, ADR-045 |
| Access and portability | One-click export of everything held about a person (JSON + original files, ZIP) | Candidate → Privacy |
| Erasure | One click removes the person from every table, the search index, AI caches and files; only the audit entry with the record ID remains. Verified in `make eval` by scanning every table | Candidate page, ADR-045 |
| Access control (M8, optional) | User accounts with four roles enforced by the engine on every request; hiring managers see only the jobs assigned to them, view-only; the audit log records the user name; each computer in a synced workspace keeps its own hash chain | Settings → Users and roles, ADR-055, ADR-056 |
| Audit log | Every view, export, decision, setting change, AI call and erasure, hash-chained so edits, deletions and forged entries are detected; filter, verify and export as CSV | Privacy & fairness page, ADR-044 |
| Prompt-injection defense | CV text is always passed as data inside delimiters with an explicit instruction; hidden text (white, microscopic, off-page, hidden Word runs) is removed from what the model sees; instruction phrases are detected after undoing disguises; flagged CVs go to a person first | ADR-048 |
| Security | Encrypted database; password-derived key (Argon2id); key in the OS keychain only if chosen; localhost-only engine with a per-launch token; sandboxed file parsing; auto-lock after inactivity; increasing delays after wrong passwords | ADR-009, ADR-049 |

## 3. Mapping to the laws

### 3.1 EU — General Data Protection Regulation (GDPR, Regulation (EU) 2016/679)

| Obligation | How TalentLens helps | The organization must |
|---|---|---|
| Principles: purpose limitation, minimization, storage limitation (Art. 5) | Only CV data is processed; identifiers never reach the AI; retention period with automatic anonymization or deletion | Define the purposes and the retention period, and document them |
| Lawful basis (Art. 6); special categories (Art. 9) | Consent status per candidate; special-category data written in a CV is isolated and never used; self-identification is voluntary and used only for equality monitoring | Choose and document the lawful basis; check the Art. 9 condition for equality monitoring under national law |
| Information to candidates (Art. 13–14) | Source of each CV recorded; this document describes the processing | Give candidates a privacy notice, including the use of AI assistance |
| Access, rectification, erasure, portability (Art. 15–17, 20) | Export ZIP; editable profiles with version history; one-click erasure | Verify the requester's identity and answer within the legal deadline |
| Automated decisions (Art. 22) | No decision is automated: AI scores are advice, people decide and must write a reason | Keep a person genuinely in the loop; tell candidates how AI is used |
| Privacy by design and by default (Art. 25) | Local-only storage, encryption, de-identification, blind mode, local-only mode | Configure the defaults appropriately |
| Records of processing (Art. 30) | Audit log and this document | Maintain the record of processing activities |
| Security (Art. 32) | Encryption, access control by master password, auto-lock, audit | Protect devices, backups and the master password |
| Data protection impact assessment (Art. 35) | This document, the evaluation reports and the ADRs are inputs | Carry out a DPIA: AI-assisted candidate evaluation is likely to require one |
| International transfers (Chapter V) | Only de-identified text is sent, and only when cloud AI is on; local-only mode sends nothing | Put a transfer mechanism in place with the AI provider, or use local-only mode |

### 3.2 EU — Artificial Intelligence Act (Regulation (EU) 2024/1689)

AI systems used to recruit or select people, in particular to place targeted job ads, analyse
and filter applications, and evaluate candidates, are **high-risk** (Annex III, point 4(a)).
The obligations for these systems were scheduled to apply from 2 August 2026; changes to that
timetable have been proposed at EU level, so check the date currently in force. TalentLens
does not perform emotion recognition or biometric categorization (Art. 5 prohibitions).

| Requirement | How TalentLens helps | Remaining responsibility |
|---|---|---|
| Risk management (Art. 9) | Known risks and mitigations in `docs/ARCHITECTURE.md` §8 and the ADRs; evaluation on every milestone | The deployer assesses risks in its own context |
| Data and bias (Art. 10) | Protected attributes excluded; proxy-bias guard; paired-CV test; fairness monitor | Monitor real outcomes with the fairness monitor; investigate warnings |
| Technical documentation (Art. 11) | `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`, prompts with versions, `reports/eval_*.md` | Formal technical documentation and conformity assessment if the organization places the system on the market |
| Record-keeping (Art. 12) | Hash-chained audit log of AI calls (model, prompt version), views, exports and decisions | Keep logs for the required period (deployers: at least six months, Art. 26) |
| Transparency (Art. 13) | Every AI output shows model, prompt version, time, confidence and evidence; limitations listed below | Instruct users; inform candidates that AI assists the evaluation |
| Human oversight (Art. 14) | No automatic rejection or movement; reason required for each decision; scores can be challenged with "Report error"; AI can be switched off (local-only mode) | Train the people who use it; make sure they do not rely on scores blindly |
| Accuracy, robustness, cybersecurity (Art. 15) | Measured accuracy per milestone (`make eval`); score-stability check; prompt-injection detection with reported rates; encryption | Re-run the evaluation on representative data before relying on it |
| Deployer duties (Art. 26) | Logs, oversight features, instructions in the README | Use as instructed, inform workers' representatives and candidates, keep logs |

### 3.3 Lebanon — Law No. 81 of 10 October 2018 on Electronic Transactions and Personal Data

| Obligation | How TalentLens helps | The organization must |
|---|---|---|
| Lawful, fair processing for specified purposes; data adequate and not excessive | Minimization; identifiers kept apart; AI receives de-identified text | Define purposes; inform candidates |
| Data kept no longer than needed | Retention with anonymization or deletion | Set the period to match its purposes |
| Rights of access, correction and deletion | Export, editable profile, erasure | Answer requests |
| Security and confidentiality | Encryption, password, audit, auto-lock | Protect devices and passwords |
| Declaration or licence for certain processing with the competent ministry; stricter rules for sensitive data (e.g. health, religion) | Sensitive data written in CVs is isolated and never processed by scoring | Check whether a declaration or licence is required and file it |

### 3.4 Saudi Arabia — Personal Data Protection Law (Royal Decree M/19 of 1443H, as amended) and its Implementing Regulations

| Obligation | How TalentLens helps | The organization must |
|---|---|---|
| Purpose limitation and minimization | Only CV data; de-identification before AI | Define and record purposes |
| Rights: to be informed, access, copy, correction, destruction | Source tracking, export, editing, erasure | Respond to requests within the regulation's deadlines |
| Destruction when no longer needed | Retention policy with deletion or anonymization; legal hold | Configure the period |
| Sensitive data (e.g. ethnic origin, religion, health) | Isolated, never scored, never sent to AI | Avoid collecting it beyond what candidates volunteer |
| Records of processing and security incident notification (to SDAIA, 72 hours) | Audit log supports investigation | Maintain records; notify incidents |
| Transfers outside the Kingdom are restricted | Local-only mode keeps all processing on the computer; otherwise only de-identified text leaves | Check whether the transfer conditions are met, or use local-only mode |

### 3.5 United Arab Emirates — Federal Decree-Law No. 45 of 2021 on the Protection of Personal Data

The federal law does not apply in the financial free zones (DIFC and ADGM), which have their own
data protection laws; organizations there should map against those instead.

| Obligation | How TalentLens helps | The organization must |
|---|---|---|
| Lawful processing, purpose limitation, minimization, accuracy, storage limitation | De-identification, editable profiles, retention | Define purposes and lawful basis |
| Rights: information, access, portability, correction, erasure, objection to automated processing | Export, editing, erasure, no automated decisions | Respond to requests |
| Security measures and breach notification | Encryption, audit log, auto-lock | Notify the authority and affected persons where required |
| Cross-border transfer conditions | Local-only mode, or only de-identified text leaves | Check the transfer conditions (executive regulations) |

## 4. Known limitations

- **Audit chain:** detects edits, deletions and forged entries made outside the app. It is
  tamper-evident, not tamper-proof: someone who has the master password and rewrites the whole
  log could rebuild the chain. Export the log (or note the head hash shown by "Verify
  integrity") regularly and keep the copy elsewhere if this matters.
- **Blind review** masks identifiers it can recognise (labelled lines, emails, phone numbers,
  links, the extracted name). Unusual layouts can leave a name or a revealing detail visible;
  page images are hidden for this reason.
- **Fairness monitor** depends on candidates choosing to self-identify. Groups under five
  people are not compared, and a warning is a prompt to review the process, not proof of
  discrimination. It does not see people who never entered the system.
- **Prompt-injection detection** is heuristic. Measured rates are in `make eval` (development
  set and a held-out set). A new technique can get through; the main defense remains that CV text
  is always treated as data and that people review every decision.
- **AI accuracy** is measured on synthetic CVs. Re-run the evaluation on representative
  (lawfully obtained) data before relying on scores.
- **Wrong-password delays** are kept in memory; they reset when the app restarts. Each attempt
  is still slowed by Argon2id.
- **Removed users:** deactivating a user deletes their key slot, but someone who signed in
  before could have kept the database key; there is no re-keying. Treat a departing user's
  computer and any copies as exposed.
- **Sync folder:** change files and snapshots are encrypted, but anyone who can read the folder
  and knows any active user's password (or the master password) can open the data. Restrict access
  to the folder. Erasure on one computer reaches the others at their next sync; until then
  a copy remains there.
- **Concurrent edits:** when two people change the same field, the later change wins; the earlier
  one remains only in the audit log.
- **Backups** are encrypted from M7; until then, copies of the data folder are only as safe as
  the master password.

## 5. Checklist before going live

1. Write the privacy notice for candidates (purposes, AI assistance, retention, rights, contact).
2. Choose and record the lawful basis; decide whether to ask for voluntary self-identification.
3. Set the retention period and action (Settings → Privacy); keep "apply automatically" on.
4. Decide on cloud AI: sign the provider's data processing terms and check transfer rules, or
   use local-only mode.
5. Carry out a DPIA / risk assessment; train users on human oversight and blind review.
6. Review the fairness monitor and export the audit log on a fixed schedule.

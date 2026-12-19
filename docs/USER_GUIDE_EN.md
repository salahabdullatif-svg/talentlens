# TalentLens — User guide

TalentLens keeps your candidates' CVs on your computer, encrypted, and helps you search,
compare and decide. The AI suggests and explains; **a person always makes the decision**.

The app works in Arabic and English (Settings → General → Language). This guide uses the
English labels.

---

## 1. First start

1. **Create a master password.** At least 10 characters, mixing letters, digits or symbols.
   It encrypts the whole database. **It cannot be recovered if you lose it** — write it down
   somewhere safe, or keep a backup you can open (see §9).
2. *Remember on this device* stores the key in the system keychain so TalentLens opens
   without the password on this computer. Leave it off on shared computers.
3. **Just looking?** On the lock screen choose **Try the demo (synthetic data)**. You get 300
   invented candidates, five sample jobs and a hiring pipeline. Everything is deleted when you
   choose **Leave demo**. Your real data is never opened at the same time.

The **Dashboard** shows a setup checklist, AI spending, the import queue, the pipeline, your
reminders and a **Needs attention** list (retention deadlines, backups, failed files, AI
budget).

## 2. Connecting the AI (optional)

TalentLens uses Claude for reading CVs, deep evaluation, comparisons and the assistant.

1. Settings → AI → paste your Anthropic API key → **Save key**. The key goes to the system
   keychain, never to the database or logs.
2. **Test connection** checks it and shows the model, time and cost.
3. Set a **monthly cap**: AI calls stop when it is reached.
4. **Local-only mode** (Settings → Privacy) turns all cloud AI off. Search, filters, the
   pipeline and code-based ranking still work.

**Keeping AI costs low.** The app costs nothing to run without AI (local-only mode). With AI,
you pay Anthropic per use; to keep that small:

- The **Lowest cost (Claude Haiku)** button does all of the following in one click.
- Put `claude-haiku-5-5`, the lowest-cost model, in both **Fast model** and **Deep model**.
  `claude-sonnet-5-5` is a middle option for the deep model. The default deep model,
  `claude-opus-5-5`, gives the best evaluations and costs the most.
- Set **Effort** to `low` for both.
- Set a small **Monthly spending cap (USD)**, for example 5. AI calls stop when it is reached;
  everything else keeps working.
- Results are cached, so the same CV or comparison is not paid for twice.
- Run deep evaluation only on the top candidates of a match.

Before any text goes to the AI, names, e-mails, phone numbers, addresses, ID numbers, photos
and protected attributes (age, gender, religion, nationality, marital status…) are removed.

## 3. Importing CVs

- **Import CVs** on the Candidates page: drop PDF, Word, ODT, RTF, TXT, images or ZIP files
  (up to 25 MB each). Scans are read with OCR (Tesseract must be installed; see the admin
  guide).
- **Spreadsheet import** (CSV/Excel): map the columns, then import.
- **Watched folders and mailboxes** (Settings → Sources): new CVs are picked up automatically.
- The **queue** shows progress; you can pause, resume and retry failed files.
- **Review queue:** CVs with low confidence, OCR problems or suspected hidden instructions are
  sent here for a person to check. Correct fields next to the original page and approve.
- Duplicates are detected by e-mail and phone: a new CV of the same person becomes a new
  version, never a silent merge.

## 4. Searching

- Type a question in plain Arabic or English (*"accountants with IFRS in the Gulf, 5+ years"*):
  TalentLens turns it into filters you can see and change.
- Combine filters (role, years, country, language level, skills, education, employer).
- Save searches, tag candidates and build pools/shortlists.
- The **Intelligence Card** on each candidate summarizes career, strengths and gaps, with a
  link from every claim to the line of the CV it came from.

## 5. Jobs and matching

1. **Jobs → New job**: write the job, paste a description, upload a file, or start from a
   sample. Each criterion has a weight; must-haves are checked in code.
   **Add 14 AI & data jobs** adds ready-made jobs: AI application developer, AI engineer,
   generative AI / LLM engineer, machine-learning engineer, MLOps engineer, data scientist,
   NLP engineer (Arabic and English), computer-vision engineer, data engineer, data analyst,
   AI research scientist, AI product manager, AI solutions architect and responsible-AI
   specialist. Edit them like any other job; pressing the button again adds nothing twice.
2. TalentLens warns about criteria that can act as proxies for protected attributes
   (for example age limits or "native speaker").
3. **Match** ranks candidates in three stages: filters and search (instant), a code score,
   then an optional deep AI evaluation of the top candidates (results appear one by one).
   Each score shows the criteria, the evidence quoted from the CV and the gaps.
4. **Hidden gems** are candidates the code ranked low but whose evidence is strong.
5. Nobody is rejected automatically. Tiers and scores are suggestions.

## 6. Comparing and insights

- **Compare** two to five candidates side by side for a job, with a tie-breaker that checks
  its own position bias, and produce a **decision memo** (PDF, Word or Excel).
- **Insights**: gap heat-map per job, pool analytics, skill trends and recommendations.

## 7. Hiring pipeline

- **Pipeline**: drag candidates through New → Screened → Shortlisted → Interview → Offer →
  Hired / Rejected / On hold. Every stage change asks for a reason and is logged.
- Notes, ratings and reminders per candidate; the timeline shows everything that happened.
- **Interview kit** and **scorecard** generated from the job's criteria.
- **E-mail**: bilingual templates; every message is a draft until you approve it.
- **Assistant**: ask questions about your pool; answers cite their sources and the assistant
  refuses questions about protected attributes.

## 8. Privacy and fairness

- **Candidate → Privacy**: consent (status, date, note), a legal hold, the CV's source,
  voluntary self-identification (never used for scoring), **Export personal data (ZIP)** and
  **Erase**.
- **Privacy & fairness** page: the retention plan (who is due and why), the fairness monitor
  (selection rates per self-declared group, four-fifths warnings) and the tamper-evident
  audit log (filter, verify, export).
- **Blind review** (Settings → Privacy) hides names, contacts, photos, page images and
  graduation dates, and optionally university names.
- TalentLens locks itself after 15 minutes without input (Settings → Privacy → *Lock after
  inactivity*). After five wrong passwords each attempt waits longer.

## 9. Backups and restore

Settings → **Backups**:

- **Back up automatically every day** is on by default; TalentLens keeps the last 7 (change
  *Backups to keep*). Choose a **backup folder** on another drive or a synced folder if you
  can — a backup on the same disk does not protect against a disk failure.
- **Back up now** makes one immediately.
- A backup is a single `.tlbackup` file. It stays encrypted: it opens only with the master
  password that was in use **when the backup was made**.

To restore:

1. Settings → Backups → **Restore** next to a backup, or type the path of a `.tlbackup` file.
   From the lock screen use **Restore from a backup** (for example on a new computer).
2. Enter the backup's master password and choose **Check backup** — this proves the file is
   intact and the password right without changing anything.
3. Tick *I understand that the current data will be replaced* and choose **Restore**.

Your current data is not deleted: it is moved to a `pre-restore-<date>` folder next to the
database (see the admin guide). The backup's password becomes the master password.
"Remember on this device" is switched off; turn it on again at the next unlock if you want it.

## 10. Updates

Settings → **Updates** → **Check for updates**. If a newer version is out, press **Install and
restart**: TalentLens downloads the installer from its GitHub releases, checks it, closes, installs
and opens again. Your data is kept. Make a backup first. Builds without an update channel say
so; your administrator installs new versions instead.

## 10a. Several users and several computers (optional)

**Accounts.** If your Admin has turned on user accounts, sign in with your user name and your
own password. What you see depends on your role. Recruiters do the day-to-day work. HR Managers
also see the privacy centre and the audit log. Hiring Managers see only the jobs assigned to them,
and cannot change anything. Change your password in Settings → **My account**.

**Working from several computers.** An Admin turns on Settings → **Sync between computers** and
picks a shared folder. On another computer, choose **Join a workspace from a sync folder** on the
first screen. Changes travel every minute, or straight away with **Sync now**. If two people
change the same field, the later change wins.

## 11. Common questions

| Question | Answer |
|---|---|
| I forgot the master password. | It cannot be recovered. Restore a backup whose password you know. |
| The AI stopped working. | Check Settings → AI (key, test, monthly cap) and that local-only mode is off. |
| A CV shows a red "suspicious instructions" banner. | The file contains text addressed to an AI (often hidden). It was not scored automatically; review it. |
| A scanned CV has no text. | OCR needs Tesseract; see the admin guide. |
| Can I use TalentLens on two computers? | Not at the same time yet. Move data with a backup and restore. |

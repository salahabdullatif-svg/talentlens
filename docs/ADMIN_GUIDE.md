# TalentLens — Administrator guide

For the person who installs, updates and supports TalentLens. End users: see
[`USER_GUIDE_EN.md`](USER_GUIDE_EN.md) / [`USER_GUIDE_AR.md`](USER_GUIDE_AR.md).

## 1. What gets installed

| Part | What it is |
|---|---|
| Desktop shell | Tauri 2 app (WebView2 on Windows, WKWebView on macOS) |
| Engine | One executable started by the shell (`talentlens-engine`), listening on `127.0.0.1` on a random port with a per-launch session token |
| Data | One encrypted SQLite database (SQLCipher) plus `vault.json` (salt and KDF settings only, no secret) |

System requirements: Windows 10 22H2+ or macOS 12+ (Apple silicon builds from CI), 8 GB RAM
recommended, 1 GB free disk plus about 300 MB if the semantic-search model is installed.

## 2. Installing

- **Windows:** `TalentLens_<version>_x64-setup.exe` (NSIS, Arabic or English installer, per
  user) or the `.msi` (for deployment tools such as Intune or Group Policy).
- **macOS:** open the `.dmg` and drag TalentLens to Applications.

Builds are **not code-signed yet** (ADR-011). Windows SmartScreen shows "unknown publisher"
(More info → Run anyway); macOS Gatekeeper refuses the first launch (right-click → Open, or
System Settings → Privacy & Security → Open anyway). Sign the installers with your
organization's certificates before a wide roll-out.

### Optional components

| Component | Needed for | Install |
|---|---|---|
| Tesseract OCR 5 with `ara`, `eng`, `fra` data | Scanned CVs and images | Windows: UB-Mannheim installer, tick Arabic and French; macOS: `brew install tesseract tesseract-lang`. TalentLens finds it on `PATH` or in `C:\Program Files\Tesseract-OCR`; the dashboard shows *OCR: Tesseract ✓* when found |
| LibreOffice | Old `.doc` files | Standard installer; found on `PATH` |
| Semantic-search model (BGE-M3, int8, ~300 MB) | Meaning-based search | Settings → Semantic search → Install; downloaded once from `huggingface.co` with a checksum |

## 3. Where data lives

The data folder is the app's data directory:

| OS | Folder |
|---|---|
| Windows | `%APPDATA%\app.talentlens.desktop\` |
| macOS | `~/Library/Application Support/app.talentlens.desktop/` |
| Linux (development) | `~/.local/share/app.talentlens.desktop/` |

| Inside | Content |
|---|---|
| `talentlens.db` (+ `-wal`, `-shm`) | The encrypted database: candidates, files, jobs, decisions, audit log, settings |
| `vault.json` | Salt and Argon2id parameters (not secret) |
| `backups/` | Default backup folder (`TalentLens-YYYYMMDD-HHMMSS.tlbackup`) |
| `models/` | Semantic-search model (public weights, not personal data) |
| `pre-restore-<time>/` | The data that was current before a restore; delete it once the restore is confirmed |
| `demo/` | Demo-mode workspace; removed when the demo is left or at the next start |

Secrets are kept in the OS keychain (Windows Credential Manager, macOS Keychain) under the
service `TalentLens`: the Anthropic API key, mailbox and SMTP passwords, and the database key
only if a user chose "Remember on this device".

## 4. Network

TalentLens works fully offline in local-only mode. With cloud AI and features turned on it
contacts only:

| Host | Why |
|---|---|
| `api.anthropic.com` | AI calls (de-identified text only) |
| `huggingface.co` (+ its CDN) | One-time semantic model download |
| Your mail servers (IMAP/SMTP) | Watched mailboxes and approved e-mails, if configured |
| `github.com` | Update checks and downloads, only in builds with an update channel |

The engine listens on loopback only and refuses requests without the session token or from
other web origins.

## 5. Backups

- Daily automatic backups are on by default (Settings → Backups), keeping 7. They run in the
  background while TalentLens is unlocked; a backup is taken the first time it is unlocked on
  a given day.
- A `.tlbackup` file is a ZIP holding the database (still SQLCipher-encrypted with the same
  key), `vault.json` and a manifest (format, app and schema version, time, size, SHA-256). It
  is useless without the master password that was in use when it was made.
- Point the backup folder at a second disk, a network share or a synced folder. Backups only
  prune their own `TalentLens-*.tlbackup` files; other files in the folder are left alone.
- The dashboard warns when automatic backups are off or none was made in two days.
- **Restore** (Settings → Backups, or the lock screen): the file and its checksum are checked
  and the password is proven before anything changes; the current database is moved to
  `pre-restore-<time>/`. Restoring a backup made by a newer version is refused (update first).
  Wrong passwords count toward the unlock back-off.
- **Moving to a new computer:** install TalentLens, choose *Restore from a backup* on the
  lock screen, point to the `.tlbackup`, enter its password.

Not backed up: the semantic model (re-download), the keychain entries (re-enter the API key
and mail passwords after restoring on another computer).

## 6. Updates

TalentLens updates through the Tauri updater: the app downloads `latest.json` from the
GitHub release, then the installer, and **verifies its signature with the public key built
into the app** before installing (ADR-051). Users start it from Settings → Updates.

Builds without an updater public key have no update channel and never contact a server.

### Turning on signed updates (once)

1. Generate the update key pair on a trusted machine and keep the private key and its
   password in your password manager:

   ```bash
   cd apps/desktop && npx tauri signer generate -w ~/.tauri/talentlens.key
   ```

2. Store them in the GitHub repository (Settings → Secrets and variables → Actions):

   ```bash
   gh variable set TAURI_UPDATER_PUBKEY --body "$(cat ~/.tauri/talentlens.key.pub)"
   ```

   ```bash
   gh secret set TAURI_SIGNING_PRIVATE_KEY < ~/.tauri/talentlens.key
   ```

   ```bash
   gh secret set TAURI_SIGNING_PRIVATE_KEY_PASSWORD
   ```

3. Release: bump the version in `apps/desktop/src-tauri/tauri.conf.json`, `Cargo.toml`,
   `package.json`, `engine/pyproject.toml` and `engine/src/talentlens_engine/__init__.py`,
   then push a tag:

   ```bash
   git tag v0.8.0 && git push origin v0.8.0
   ```

   The **Release** workflow builds the Windows and macOS installers, signs the update
   bundles, uploads `latest.json` and leaves a **draft** release. Publishing the draft makes
   the update visible to users.

Losing the private key means existing installs can no longer be updated automatically; they
must install the next version by hand.

## 7. Performance (Section 9 targets)

Measured by `make eval` (section "M7 — Performance") and, for the packaged engine, by the CI
package job:

| Target | How it is met |
|---|---|
| Cold start < 3 s | Window appears at once. Packaged engine ready in 1.4 s on macOS and about 2.1 s on Linux; **3.5 s on the Windows CI runner (target not met yet)** because the one-file engine unpacks itself at every start and antivirus scans it. Adding an antivirus exclusion for the install folder helps; a one-folder engine is planned (ADR-052) |
| Idle RAM < 400 MB (model excluded) | Engine about 90 MB locked, 145 MB unlocked and idle; the WebView adds 100–200 MB depending on the OS |
| Two-page PDF < 15 s online | Local work about 20 ms; the rest is one fast-model call |
| Search 50k < 500 ms | Measured in the M2 section of the report |
| Deep ranking of 100 < 3 min | 10 calls in parallel; meets the target while each AI call takes under about 18 s; results stream as they finish |

## 8. Troubleshooting

| Symptom | Check |
|---|---|
| "Cannot reach the local engine" | Security software blocking `talentlens-engine` or loopback connections; antivirus quarantine of the one-file engine |
| Slow first start on Windows | Antivirus scanning the engine on first launch; add an exclusion for the install folder |
| AI calls fail | Settings → AI → Test connection; firewall access to `api.anthropic.com`; monthly cap |
| Scans have no text | Tesseract installed with Arabic data; the dashboard's Database card shows whether OCR was found |
| User forgot the master password | Not recoverable by design. Restore a backup with a known password |
| Disk full | Old backups in the backup folder; `pre-restore-*` folders after confirmed restores |

## 9. Uninstalling

Uninstalling removes the program, not the data folder. To remove all data, delete the data
folder (§3), the backup folder and the `TalentLens` entries in the OS keychain.

"""Encrypted backups and restore (Section 5).

A backup is one `.tlbackup` file (a ZIP) holding:

- `talentlens.db`: a compact, consistent copy made with `VACUUM INTO`. SQLCipher writes it
  encrypted with the same key, so the file is unreadable without the master password that
  was in use when the backup was made;
- `vault.json`: the salt and KDF parameters needed to derive that key from the password
  (no secret);
- `manifest.json`: format, app and schema version, time, size and SHA-256 of the database.
  No personal data and no counts.

Restore checks the archive and the hash, opens the copy with the password to prove it is
right, keeps the current data in a `pre-restore-<time>` folder and only then swaps files.
Models and caches outside the database are not backed up (they are downloaded again).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
import zipfile
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path
from typing import Any

from . import __version__, audit
from .db.database import DB_FILE, Database
from .errors import EngineError
from .security.vault import VAULT_FILE, Vault

FORMAT = "talentlens-backup/1"
SUFFIX = ".tlbackup"
_NAME = re.compile(r"^TalentLens-\d{8}-\d{6}(?:-\d+)?\.tlbackup$")


class BackupError(EngineError):
    status_code = 422
    code = "invalid_backup"


def _now() -> datetime:
    return datetime.now(UTC)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _latest_schema() -> str:
    pkg = resources.files("talentlens_engine.db.migrations")
    return max(f.name for f in pkg.iterdir() if f.name.endswith(".sql"))


def default_dir(data_dir: Path) -> Path:
    return data_dir / "backups"


def create(db: Database, data_dir: Path, dest_dir: Path, *, reason: str = "manual",
           keep: int | None = None) -> dict[str, Any]:  # fmt: skip
    """Write a backup into `dest_dir`; with `keep`, remove the oldest automatic ones."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    stamp = _now().strftime("%Y%m%d-%H%M%S")
    target = dest_dir / f"TalentLens-{stamp}{SUFFIX}"
    n = 1
    while target.exists():
        n += 1
        target = dest_dir / f"TalentLens-{stamp}-{n}{SUFFIX}"
    with tempfile.TemporaryDirectory(dir=dest_dir) as tmp:
        snap = Path(tmp) / DB_FILE
        # The copy is consistent (one read transaction) and stays encrypted with the same key.
        db.execute("VACUUM INTO ?", (str(snap),))
        manifest = {
            "format": FORMAT,
            "app_version": __version__,
            "schema": db.schema_version(),
            "created_at": _now().isoformat(timespec="seconds"),
            "reason": reason,
            "db_size": snap.stat().st_size,
            "db_sha256": _sha256(snap),
        }
        partial = target.with_suffix(".partial")
        # Stored, not deflated: the encrypted database does not compress.
        with zipfile.ZipFile(partial, "w", zipfile.ZIP_STORED) as z:
            z.writestr("manifest.json", json.dumps(manifest, indent=2))
            z.write(data_dir / VAULT_FILE, VAULT_FILE)
            z.write(snap, DB_FILE)
        os.replace(partial, target)
    audit.record(db, "backup.created", details={"file": target.name, "reason": reason,
                                                 "size": target.stat().st_size})  # fmt: skip
    removed = prune(dest_dir, keep) if keep else []
    return {**describe(target), "removed": removed}


def prune(dest_dir: Path, keep: int) -> list[str]:
    """Keep the newest `keep` backups made by the app (named TalentLens-…); never touches
    other files in the folder."""
    ours = sorted((p for p in dest_dir.glob(f"*{SUFFIX}") if _NAME.match(p.name)),
                  key=lambda p: p.name, reverse=True)  # fmt: skip
    removed = []
    for old in ours[keep:]:
        old.unlink(missing_ok=True)
        removed.append(old.name)
    return removed


def read_manifest(path: Path) -> dict[str, Any]:
    try:
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
            if not {"manifest.json", VAULT_FILE, DB_FILE} <= names:
                raise BackupError("This file is not a TalentLens backup.")
            manifest = json.loads(z.read("manifest.json"))
    except (zipfile.BadZipFile, OSError, ValueError, KeyError) as exc:
        raise BackupError("This file is not a TalentLens backup.") from exc
    if manifest.get("format") != FORMAT:
        raise BackupError("This backup was made by an unsupported version.")
    return manifest


def describe(path: Path) -> dict[str, Any]:
    m = read_manifest(path)
    return {"file": path.name, "path": str(path), "size": path.stat().st_size,
            "created_at": m["created_at"], "app_version": m["app_version"],
            "schema": m["schema"], "reason": m.get("reason", "manual")}  # fmt: skip


def list_backups(dest_dir: Path) -> list[dict[str, Any]]:
    out = []
    for p in sorted(dest_dir.glob(f"*{SUFFIX}"), key=lambda p: p.name, reverse=True):
        try:
            out.append(describe(p))
        except BackupError:
            continue
    return out


def _extract(path: Path, into: Path) -> dict[str, Any]:
    manifest = read_manifest(path)
    with zipfile.ZipFile(path) as z:
        for name in (VAULT_FILE, DB_FILE):  # fixed names only: no path from the archive is used
            with z.open(name) as src, (into / name).open("wb") as dst:
                shutil.copyfileobj(src, dst)
    if _sha256(into / DB_FILE) != manifest["db_sha256"]:
        raise BackupError("The backup is damaged: its database does not match its checksum.")
    return manifest


def verify(path: Path, password: str, username: str | None = None) -> dict[str, Any]:
    """Check the archive, the checksum and the password without touching current data."""
    with tempfile.TemporaryDirectory() as tmp:
        manifest = _extract(path, Path(tmp))
        key = Vault(Path(tmp)).open(password, username)
        db = Database(Path(tmp) / DB_FILE, key)  # raises InvalidPassword
        try:
            ok = db.query_one("PRAGMA integrity_check")
            integrity = next(iter(ok.values())) if ok else "unknown"
        finally:
            db.close()
    if integrity != "ok":
        raise BackupError("The backup's database failed its integrity check.")
    return {**manifest, "integrity": integrity}


def stage_restore(
    path: Path, password: str, data_dir: Path, username: str | None = None
) -> tuple[Path, bytes]:
    """Unpack and prove a backup next to the data folder. Returns the staging folder and the
    key; nothing current is touched yet."""
    if (read_manifest(path).get("schema") or "") > _latest_schema():
        raise BackupError("This backup was made by a newer TalentLens. Update the app first.")
    staging = Path(tempfile.mkdtemp(prefix="restore-", dir=data_dir))
    try:
        _extract(path, staging)
        key = Vault(staging).open(password, username)
        Database(staging / DB_FILE, key).close()  # raises InvalidPassword
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return staging, key


def swap_in(staging: Path, data_dir: Path) -> Path:
    """Move the current database and vault aside, then move the staged ones in.
    The vault must be locked (no open connection)."""
    keep = data_dir / f"pre-restore-{_now().strftime('%Y%m%d-%H%M%S')}"
    keep.mkdir()
    for name in (DB_FILE, f"{DB_FILE}-wal", f"{DB_FILE}-shm", VAULT_FILE):
        if (data_dir / name).exists():
            os.replace(data_dir / name, keep / name)
    os.replace(staging / VAULT_FILE, data_dir / VAULT_FILE)
    os.replace(staging / DB_FILE, data_dir / DB_FILE)
    shutil.rmtree(staging, ignore_errors=True)
    return keep


def due(last_at: str | None, now: datetime | None = None) -> bool:
    """An automatic backup is due once a day."""
    if not last_at:
        return True
    now = now or _now()
    return (now - datetime.fromisoformat(last_at)).total_seconds() >= 24 * 3600

"""Encrypted backups and restore (M7)."""

import zipfile
from datetime import UTC, datetime, timedelta

import pytest

from talentlens_engine import audit, backup
from talentlens_engine.db.database import DB_FILE
from talentlens_engine.errors import InvalidPassword
from talentlens_engine.privacy import maintenance
from talentlens_engine.security import secrets as sk

from .conftest import PASSWORD


def _set(client, **kw):
    r = client.put("/settings", json={**client.get("/settings").json(), **kw})
    assert r.status_code == 200, r.text


def test_backup_is_encrypted_listed_and_verified(client, unlocked):
    r = client.post("/backups")
    assert r.status_code == 200, r.text
    made = r.json()
    path = made["path"]
    assert path.endswith(backup.SUFFIX)
    with zipfile.ZipFile(path) as z:
        assert sorted(z.namelist()) == ["manifest.json", "talentlens.db", "vault.json"]
        raw = z.read("talentlens.db")
    assert not raw.startswith(b"SQLite format 3")  # never a plaintext copy
    listing = client.get("/backups").json()
    assert listing["auto"] is True and listing["keep"] == 7
    assert [i["path"] for i in listing["items"]] == [path]
    v = client.post("/backups/verify", json={"path": path, "password": PASSWORD})
    assert v.status_code == 200 and v.json()["integrity"] == "ok"
    assert any(e["action"] == "backup.created" for e in audit.entries(unlocked.db)["items"])


def test_prune_keeps_the_newest_and_only_touches_backups(tmp_path, unlocked):
    dest = tmp_path / "b"
    for _ in range(4):
        backup.create(unlocked.db, unlocked.data_dir, dest)
    (dest / "notes.txt").write_text("mine")
    removed = backup.prune(dest, 2)
    assert len(removed) == 2
    assert len(backup.list_backups(dest)) == 2
    assert (dest / "notes.txt").exists()


def test_wrong_password_is_refused_and_counted(client, unlocked):
    path = client.post("/backups").json()["path"]
    r = client.post("/backups/verify", json={"path": path, "password": "wrong-password-1"})
    assert r.status_code == 401
    assert unlocked.failed_unlocks == 1
    r = client.post("/backups/restore", json={"path": path, "password": "wrong-password-1"})
    assert r.status_code == 401 and unlocked.failed_unlocks == 2
    assert unlocked.unlocked  # nothing changed


def test_damaged_or_foreign_files_are_rejected(client, unlocked, tmp_path):
    path = client.post("/backups").json()["path"]
    bad = tmp_path / "TalentLens-20260101-000000.tlbackup"
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(bad, "w") as dst:
        for n in src.namelist():
            data = src.read(n)
            dst.writestr(n, data[:-10] + b"x" * 10 if n == DB_FILE else data)
    r = client.post("/backups/verify", json={"path": str(bad), "password": PASSWORD})
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_backup"
    other = tmp_path / "x.zip"
    other.write_bytes(b"PK")
    r = client.post("/backups/verify", json={"path": str(other), "password": PASSWORD})
    assert r.status_code == 422
    fake = tmp_path / "y.tlbackup"
    fake.write_bytes(b"not a zip")
    r = client.post("/backups/restore", json={"path": str(fake), "password": PASSWORD})
    assert r.status_code == 422
    assert unlocked.unlocked


def test_restore_round_trip_keeps_previous_data(client, unlocked, secret_store):
    _set(client, blind_mode=False)
    path = client.post("/backups").json()["path"]
    _set(client, blind_mode=True)
    secret_store.set(sk.DB_KEY, "00")
    r = client.post("/backups/restore", json={"path": path, "password": PASSWORD})
    assert r.status_code == 200, r.text
    kept = r.json()["previous_data"]
    assert client.get("/settings").json()["blind_mode"] is False
    assert (unlocked.data_dir / kept.split("/")[-1].split("\\")[-1] / DB_FILE).exists()
    assert secret_store.get(sk.DB_KEY) is None
    actions = [e["action"] for e in audit.entries(unlocked.db)["items"]]
    assert "backup.restored" in actions
    # the restored vault opens with the same password after a lock
    unlocked.lock()
    unlocked.unlock(PASSWORD, remember=False)
    assert unlocked.unlocked


def test_restore_works_while_locked(client, unlocked):
    path = client.post("/backups").json()["path"]
    unlocked.lock()
    r = client.post("/backups/restore", json={"path": path, "password": PASSWORD})
    assert r.status_code == 200, r.text
    assert client.get("/vault/status").json()["unlocked"] is True


def test_restore_with_wrong_password_raises_before_touching_data(unlocked):
    path = backup.create(unlocked.db, unlocked.data_dir, unlocked.data_dir / "backups")["path"]
    with pytest.raises(InvalidPassword):
        unlocked.restore(backup.Path(path), "wrong-password-1")
    assert not list(unlocked.data_dir.glob("pre-restore-*"))
    assert not list(unlocked.data_dir.glob("restore-*"))


def test_automatic_backup_runs_once_a_day(unlocked):
    s = unlocked.settings()
    first = maintenance.run_once(unlocked.db, s, unlocked.data_dir)
    assert first["backups"] == 1
    assert maintenance.run_once(unlocked.db, s, unlocked.data_dir)["backups"] == 0
    off = s.model_copy(update={"backup_auto": False})
    dest = maintenance.backup_dir(s, unlocked.data_dir)
    assert len(backup.list_backups(dest)) == 1
    assert maintenance.run_once(unlocked.db, off, unlocked.data_dir)["backups"] == 0
    now = datetime.now(UTC)
    assert backup.due((now - timedelta(hours=25)).isoformat(), now)
    assert not backup.due((now - timedelta(hours=1)).isoformat(), now)


def test_backups_need_an_unlocked_vault(client, state):
    assert client.get("/backups").status_code == 409


def test_backup_from_a_newer_schema_is_refused(client, unlocked, tmp_path):
    import json

    path = client.post("/backups").json()["path"]
    newer = tmp_path / "TalentLens-20990101-000000.tlbackup"
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(newer, "w") as dst:
        for n in src.namelist():
            data = src.read(n)
            if n == "manifest.json":
                data = json.dumps({**json.loads(data), "schema": "9999_future.sql"}).encode()
            dst.writestr(n, data)
    r = client.post("/backups/restore", json={"path": str(newer), "password": PASSWORD})
    assert r.status_code == 422 and "newer" in r.json()["error"]["message"]


def test_dashboard_alerts_cover_backups_and_retention(client, corpus):
    from datetime import UTC, datetime, timedelta

    from talentlens_engine.api import routes_alerts

    state, _ = corpus
    kinds = {a["kind"]: a for a in client.get("/alerts").json()["items"]}
    assert kinds["backup_stale"]["since"] is None  # no backup yet
    client.post("/backups")
    kinds = {a["kind"] for a in client.get("/alerts").json()["items"]}
    assert "backup_stale" not in kinds
    later = datetime.now(UTC) + timedelta(days=3)
    assert "backup_stale" in {a["kind"] for a in routes_alerts.collect(state, later)}
    _set(client, backup_auto=False)
    assert "backup_off" in {a["kind"] for a in client.get("/alerts").json()["items"]}
    # synthetic profiles were created now: nothing due; within a short policy, due soon / now
    _set(client, retention_months=1, retention_auto=False)
    far = datetime.now(UTC) + timedelta(days=40)
    got = {a["kind"]: a for a in routes_alerts.collect(state, far)}
    assert got["retention_due"]["count"] > 0 and got["retention_due"]["severity"] == "warn"
    soon = {
        a["kind"]: a for a in routes_alerts.collect(state, datetime.now(UTC) + timedelta(days=5))
    }
    assert soon["retention_soon"]["count"] > 0 and "retention_due" not in soon

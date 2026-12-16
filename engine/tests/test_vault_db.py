import pytest

from talentlens_engine.db.database import DB_FILE
from talentlens_engine.errors import InvalidPassword, VaultAlreadyInitialized, WeakPassword
from talentlens_engine.security import secrets as sk
from talentlens_engine.state import EngineState

from .conftest import PASSWORD


def test_database_file_is_encrypted(unlocked):
    unlocked.db.execute("CREATE TABLE probe(x TEXT)")
    unlocked.db.execute("INSERT INTO probe VALUES ('ahmad@example.com')")
    unlocked.lock()
    raw = (unlocked.data_dir / DB_FILE).read_bytes()
    assert not raw.startswith(b"SQLite format 3")
    assert b"ahmad@example.com" not in raw


def test_wrong_password_is_rejected_and_right_one_opens(unlocked, handshake, secret_store):
    unlocked.lock()
    other = EngineState(handshake, secret_store=secret_store)
    with pytest.raises(InvalidPassword):
        other.unlock("wrong-password-1", remember=False)
    assert not other.unlocked
    other.unlock(PASSWORD, remember=False)
    assert other.unlocked
    other.lock()


def test_migrations_and_extensions(unlocked):
    db = unlocked.db
    assert db.schema_version() == "0002_ingestion.sql"
    caps = db.capabilities()
    assert caps["sqlcipher"] and caps["sqlite_vec"]
    db.execute("CREATE VIRTUAL TABLE t_fts USING fts5(body)")
    db.execute("CREATE VIRTUAL TABLE t_vec USING vec0(embedding float[4])")
    assert db.migrate() == []  # idempotent


def test_setup_twice_and_weak_password(state):
    with pytest.raises(WeakPassword):
        state.setup("short", remember=False)
    state.setup(PASSWORD, remember=False)
    with pytest.raises(VaultAlreadyInitialized):
        state.setup(PASSWORD, remember=False)


def test_remember_on_device_auto_unlocks(state, handshake, secret_store):
    state.setup(PASSWORD, remember=True)
    assert secret_store.get(sk.DB_KEY)
    state.lock()
    again = EngineState(handshake, secret_store=secret_store)
    assert again.try_auto_unlock()
    again.lock(forget_device=True)
    assert secret_store.get(sk.DB_KEY) is None
    assert not EngineState(handshake, secret_store=secret_store).try_auto_unlock()


def test_audit_trail_records_vault_events(unlocked):
    actions = [r["action"] for r in unlocked.db.query("SELECT action FROM audit_log ORDER BY at")]
    assert actions == ["vault.created"]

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
    assert db.schema_version() == "0008_users_sync.sql"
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


def test_repeated_wrong_passwords_back_off(unlocked, handshake, secret_store):
    from talentlens_engine.errors import TooManyAttempts

    unlocked.lock()
    other = EngineState(handshake, secret_store=secret_store)
    now = [1000.0]
    other.clock = lambda: now[0]
    for i in range(other.FREE_ATTEMPTS):
        with pytest.raises(InvalidPassword):
            other.unlock(f"wrong-password-{i}", remember=False)
    # The fifth wrong one started a 2 s wait: even the right password must wait.
    with pytest.raises(TooManyAttempts) as exc:
        other.unlock(PASSWORD, remember=False)
    assert exc.value.retry_after == 2 and exc.value.status_code == 429
    now[0] += 2
    with pytest.raises(InvalidPassword):
        other.unlock("wrong-again", remember=False)
    with pytest.raises(TooManyAttempts) as exc:
        other.unlock(PASSWORD, remember=False)
    assert exc.value.retry_after == 4  # doubles
    now[0] += 4
    other.unlock(PASSWORD, remember=False)
    assert other.unlocked and other.failed_unlocks == 0
    entry = other.db.query_one(
        "SELECT details_json FROM audit_log WHERE action = 'vault.failed_unlocks'"
    )
    assert entry and '"count": 6' in entry["details_json"]
    other.lock()

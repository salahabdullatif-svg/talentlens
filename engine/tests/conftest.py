from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient

from talentlens_engine.api.app import create_app, new_session_token
from talentlens_engine.config import Handshake
from talentlens_engine.security import vault as vault_mod
from talentlens_engine.security.secrets import MemorySecretStore
from talentlens_engine.state import EngineState

PASSWORD = "correct-horse-42"


@dataclass(frozen=True)
class FastKdf(vault_mod.KdfParams):
    """Cheap Argon2id parameters so the suite stays fast (production uses 64 MiB, t=3)."""

    time_cost: int = 1
    memory_cost_kib: int = 8 * 1024
    parallelism: int = 1


@pytest.fixture(autouse=True)
def fast_kdf(monkeypatch):
    monkeypatch.setattr(vault_mod, "KdfParams", FastKdf)


@pytest.fixture
def secret_store():
    return MemorySecretStore()


@pytest.fixture
def handshake(tmp_path):
    return Handshake(token=new_session_token(), data_dir=tmp_path / "data", keyring="memory")


@pytest.fixture
def state(handshake, secret_store):
    s = EngineState(handshake, secret_store=secret_store)
    s.autostart_workers = False  # tests drive the queue with process_next()
    yield s
    s.lock()


@pytest.fixture
def unlocked(state):
    state.setup(PASSWORD, remember=False)
    return state


@pytest.fixture
def client(state, handshake):
    c = TestClient(create_app(state))
    c.headers["Authorization"] = f"Bearer {handshake.token}"
    return c


# --- synthetic search corpus shared by the job and comparison tests ---------------------------

CORPUS_N = 800


@pytest.fixture(scope="module")
def records():
    from evaluation.search_corpus import generate

    return generate(CORPUS_N)


@pytest.fixture
def corpus(unlocked, records):
    from evaluation.search_corpus import load

    ids = load(unlocked.db, records)
    truth = {cid: t for cid, (_, _, t) in zip(ids, records, strict=True)}
    return unlocked, truth

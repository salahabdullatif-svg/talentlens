"""Demo Mode (M7): a throwaway synthetic workspace that never touches real data."""

from talentlens_engine.db.database import DB_FILE

from .conftest import PASSWORD


def test_demo_opens_a_synthetic_workspace_and_is_deleted_on_lock(client, state):
    r = client.post("/vault/demo", json={"language": "ar"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["demo"] is True and body["unlocked"] is True
    assert body["counts"]["candidates"] == 300 and body["counts"]["jobs"] == 5
    assert (state.data_dir / "demo" / DB_FILE).exists()
    assert not (state.data_dir / DB_FILE).exists()  # the real vault is untouched
    assert client.get("/settings").json()["local_only"] is True
    assert client.get("/settings").json()["language"] == "ar"
    assert len(client.get("/jobs").json()["items"]) == 5
    res = client.post("/search", json={"text": "accountant"}).json()
    assert res["total"] > 0
    # backups, restore and email are refused in the demo
    assert client.post("/backups").json()["error"]["code"] == "demo_mode"
    assert client.get("/backups").json()["items"] == []
    client.post("/vault/lock", json={})
    assert not (state.data_dir / "demo").exists()
    assert client.get("/vault/status").json() == {
        "initialized": False,
        "unlocked": False,
        "keychain": True,
        "demo": False,
        "multi_user": False,
        "user": None,
    }


def test_demo_needs_a_locked_vault(client, unlocked):
    r = client.post("/vault/demo", json={})
    assert r.status_code == 409 and r.json()["error"]["code"] == "demo_mode"


def test_real_data_survives_a_demo_session(client, unlocked):
    client.put("/settings", json={**client.get("/settings").json(), "blind_mode": True})
    unlocked.lock()
    assert client.post("/vault/demo", json={}).status_code == 200
    assert client.get("/settings").json()["blind_mode"] is False
    unlocked.lock()
    unlocked.unlock(PASSWORD, remember=False)
    assert client.get("/settings").json()["blind_mode"] is True
    actions = [e["action"] for e in client.get("/audit").json()["items"]]
    assert not any(a.startswith("demo") for a in actions)

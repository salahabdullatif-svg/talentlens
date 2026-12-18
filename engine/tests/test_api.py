from talentlens_engine.db.database import DB_FILE
from talentlens_engine.security import secrets as sk

from .conftest import PASSWORD

API_KEY = "sk-ant-test-0123456789abcdefWXYZ"


def test_token_is_required(client):
    assert client.get("/health", headers={"Authorization": ""}).status_code == 401
    assert client.get("/health", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert client.get("/health").status_code == 200


def test_cors_preflight_for_desktop_origin(client):
    r = client.options(
        "/health",
        headers={
            "Origin": "tauri://localhost",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        },
    )
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == "tauri://localhost"
    r = client.options(
        "/health",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
    )
    assert "access-control-allow-origin" not in r.headers


def test_locked_vault_flow(client):
    body = client.get("/health").json()
    assert body["vault"] == {
        "initialized": False,
        "unlocked": False,
        "keychain": True,
        "demo": False,
        "multi_user": False,
        "user": None,
    }
    r = client.get("/settings")
    assert r.status_code == 409 and r.json()["error"]["code"] == "vault_not_initialized"
    assert client.post("/vault/setup", json={"password": PASSWORD}).json()["unlocked"] is True
    assert client.get("/health").json()["database"]["schema"] == "0008_users_sync.sql"
    client.post("/vault/lock", json={})
    r = client.get("/settings")
    assert r.status_code == 423 and r.json()["error"]["code"] == "vault_locked"
    r = client.post("/vault/unlock", json={"password": "bad-password-9"})
    assert r.status_code == 401 and r.json()["error"]["code"] == "invalid_password"
    assert client.post("/vault/unlock", json={"password": PASSWORD}).status_code == 200


def test_settings_round_trip(client):
    client.post("/vault/setup", json={"password": PASSWORD})
    s = client.get("/settings").json()
    assert s["language"] == "ar" and s["local_only"] is False
    assert s["llm"]["deep_model"] == "claude-opus-5-5"
    s["language"] = "en"
    s["llm"]["monthly_cap_usd"] = 12.5
    assert client.put("/settings", json=s).status_code == 200
    assert client.get("/settings").json()["llm"]["monthly_cap_usd"] == 12.5
    s["llm"]["monthly_cap_usd"] = -1
    assert client.put("/settings", json=s).status_code == 422


def test_api_key_goes_to_keychain_only(client, state, secret_store):
    client.post("/vault/setup", json={"password": PASSWORD})
    assert client.get("/secrets/llm").json() == {"configured": False, "hint": None}
    r = client.put("/secrets/llm", json={"api_key": API_KEY})
    assert r.json() == {"configured": True, "hint": "…WXYZ"}
    assert secret_store.get(sk.ANTHROPIC_API_KEY) == API_KEY
    # Not in the database (even before encryption) and not in any file under data_dir.
    rows = state.db.query("SELECT value_json FROM settings")
    assert all(API_KEY not in r["value_json"] for r in rows)
    state.lock()
    for f in state.data_dir.rglob("*"):
        if f.is_file():
            assert API_KEY.encode() not in f.read_bytes()
    state.unlock(PASSWORD, remember=False)
    assert client.delete("/secrets/llm").json()["configured"] is False
    assert (state.data_dir / DB_FILE).exists()


def test_no_os_keychain_degrades_cleanly(tmp_path):
    from fastapi.testclient import TestClient

    from talentlens_engine.api.app import create_app, new_session_token
    from talentlens_engine.config import Handshake
    from talentlens_engine.security.secrets import UnavailableSecretStore
    from talentlens_engine.state import EngineState

    hs = Handshake(token=new_session_token(), data_dir=tmp_path, keyring="memory")
    state = EngineState(hs, secret_store=UnavailableSecretStore("No keychain"))
    c = TestClient(create_app(state))
    c.headers["Authorization"] = f"Bearer {hs.token}"
    assert c.get("/health").json()["vault"]["keychain"] is False
    r = c.post("/vault/setup", json={"password": PASSWORD, "remember": True})
    assert r.status_code == 503 and r.json()["error"]["code"] == "keychain_unavailable"
    assert not state.vault.initialized  # nothing half-created
    # Without "remember" the vault works; storing an API key reports the missing keychain.
    assert c.post("/vault/setup", json={"password": PASSWORD}).status_code == 200
    r = c.put("/secrets/llm", json={"api_key": API_KEY})
    assert r.status_code == 503 and r.json()["error"]["code"] == "keychain_unavailable"
    state.lock()


def test_llm_test_without_key_is_a_clear_error(client):
    client.post("/vault/setup", json={"password": PASSWORD})
    r = client.post("/llm/test")
    assert r.status_code == 409 and r.json()["error"]["code"] == "llm_not_configured"


def test_llm_usage(client):
    client.post("/vault/setup", json={"password": PASSWORD})
    u = client.get("/llm/usage").json()
    assert u == {
        "last_successful_test_at": None,
        "month_to_date_usd": 0.0,
        "monthly_cap_usd": 50.0,
        "runs_this_month": 0,
        "local_only": False,
    }

import json
import subprocess
import sys

import httpx
import pytest

from talentlens_engine.api.app import new_session_token
from talentlens_engine.prompts import PromptLibrary, find_prompts_dir


def test_prompt_library_loads_versioned_prompt():
    p = PromptLibrary(find_prompts_dir()).get("connection_check", 1)
    assert p.version == 1 and p.tier == "fast" and "<data>" in p.text


def test_prompt_front_matter_must_match(tmp_path):
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "v2.md").write_text("---\nname: x\nversion: 1\n---\nhi", encoding="utf-8")
    with pytest.raises(ValueError):
        PromptLibrary(tmp_path).get("x", 2)


def test_sidecar_handshake_health_and_exit_on_stdin_close(tmp_path):
    token = new_session_token()
    proc = subprocess.Popen(
        [sys.executable, "-m", "talentlens_engine"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        proc.stdin.write(
            json.dumps({"token": token, "data_dir": str(tmp_path), "keyring": "memory"}) + "\n"
        )
        proc.stdin.flush()
        ready = json.loads(proc.stdout.readline())
        assert ready["event"] == "ready" and ready["port"] > 0
        base = f"http://127.0.0.1:{ready['port']}"
        r = httpx.get(f"{base}/health", headers={"Authorization": f"Bearer {token}"}, timeout=5)
        assert r.status_code == 200 and r.json()["status"] == "ok"
        assert httpx.get(f"{base}/health").status_code == 401
        proc.stdin.close()
        assert proc.wait(timeout=10) == 0
    finally:
        if proc.poll() is None:
            proc.kill()

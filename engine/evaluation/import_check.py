"""Import one synthetic CV through a packaged engine and report where it stops.

Used by CI on the installed Windows build: startup alone does not prove that the
sandboxed reader can start in a frozen app. The CV is synthetic; no real data.
Exit code 1 if the document is not read (status other than waiting/done).
"""

from __future__ import annotations

import json
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import pymupdf


def main(exe: str, limit_s: float = 600.0, like_app: bool = False) -> int:
    """like_app: start the engine the way the desktop shell does on Windows (no console
    window, stderr inherited from a parent that has none - run this under pythonw)."""
    with tempfile.TemporaryDirectory() as tmp:
        token = secrets.token_urlsafe(32)
        hs = {"token": token, "data_dir": str(Path(tmp) / "data"), "keyring": "memory"}
        log = Path("engine-import.log").resolve()  # kept after the run for CI artifacts
        with log.open("w") as err:
            flags = 0x0800_0000 if like_app and sys.platform == "win32" else 0
            proc = subprocess.Popen(
                [exe],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=None if like_app else err,
                text=True,
                creationflags=flags,
            )
            assert proc.stdin and proc.stdout
            proc.stdin.write(json.dumps(hs) + "\n")
            proc.stdin.flush()
            port = json.loads(proc.stdout.readline())["port"]
            c = httpx.Client(
                base_url=f"http://127.0.0.1:{port}",
                headers={"Authorization": f"Bearer {token}"},
                timeout=60,
            )
            for _ in range(300):
                try:
                    if c.get("/health").status_code == 200:
                        break
                except httpx.HTTPError:
                    time.sleep(0.1)
            c.post("/vault/setup", json={"password": "perf-check-2026!", "remember": False})
            doc = pymupdf.open()
            page = doc.new_page()
            page.insert_text(
                (72, 72),
                "Sami Example\nSoftware Engineer\n5 years Python, SQL, Docker\nBSc Computer Science",
                fontsize=12,
            )
            t0 = time.perf_counter()
            r = c.post(
                "/documents/upload",
                files=[("files", ("synthetic.pdf", doc.tobytes(), "application/pdf"))],
            )
            print("upload:", r.status_code, r.text[:300])
            status: dict = {}
            errors = 0
            while time.perf_counter() - t0 < limit_s:
                try:
                    q = c.get("/queue").json()
                    errors = 0
                except httpx.HTTPError as exc:
                    errors += 1
                    print("request failed:", exc, "engine exit code:", proc.poll())
                    if errors >= 3 or proc.poll() is not None:
                        break
                    time.sleep(2)
                    continue
                status = q.get("documents", {})
                print(
                    f"{time.perf_counter() - t0:6.1f}s", status, q.get("jobs"), q.get("last_error")
                )
                if any(k in status for k in ("waiting", "done", "failed")):
                    break
                time.sleep(5)
            for path in ("/documents",):
                try:
                    print(path, c.get(path).text[:1500])
                except httpx.HTTPError as exc:
                    print(path, exc)
            try:
                proc.stdin.close()
            except OSError:
                pass
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
        print("--- engine log (tail) ---")
        print("\n".join(log.read_text(errors="replace").splitlines()[-80:]))
        ok = any(k in status for k in ("waiting", "done"))
        print(
            f"RESULT: {'read' if ok else 'NOT read'} in {time.perf_counter() - t0:.1f}s -> {status}"
        )
        return 0 if ok else 1


if __name__ == "__main__":
    args = sys.argv[1:]
    like_app = "--like-app" in args
    if "--report" in args:  # pythonw has no stdout
        sys.stdout = open(args[args.index("--report") + 1], "w", buffering=1)  # noqa: SIM115
    sys.exit(main(args[0], like_app=like_app))

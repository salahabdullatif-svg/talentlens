"""Run extraction in a separate process with a hard timeout (Section 5: sandboxed parsing).

A malformed or hostile file can hang or crash a parser; isolating it keeps the engine up.

The worker is a plain child process (not `multiprocessing`): the engine runs itself with
`--extract-worker` (packaged app) or `-m talentlens_engine.ingest.sandbox` (source), sends
one JSON header line and the file bytes on stdin, and reads one JSON line from stdout.
This avoids the spawn machinery, which hung inside the packaged Windows app.
"""

from __future__ import annotations

import json
import subprocess
import sys
from typing import Any

from .extract import ExtractionError, extract
from .model import ExtractedDocument

DEFAULT_TIMEOUT = 180  # seconds; OCR of a multi-page scan is the slow case
WORKER_FLAG = "--extract-worker"
_NO_WINDOW = 0x0800_0000  # CREATE_NO_WINDOW: no console flashes up on Windows


def worker_command() -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, WORKER_FLAG]
    return [sys.executable, "-m", "talentlens_engine.ingest.sandbox"]


def _run(header: dict[str, Any], data: bytes) -> dict[str, Any]:
    try:
        doc = extract(data, header.get("filename") or "", header.get("tesseract"))
        return {"status": "ok", "doc": doc.model_dump()}
    except ExtractionError as exc:
        return {"status": "error", "code": exc.code, "message": exc.message}
    except Exception as exc:  # parser bug or hostile input
        return {
            "status": "error",
            "code": "parse_failed",
            "message": f"{type(exc).__name__}: {exc}"[:300],
        }


def worker_main() -> int:
    """Child side: header line + bytes on stdin, one JSON line on stdout."""
    out = sys.stdout
    sys.stdout = sys.stderr  # a parser's stray print must not corrupt the reply
    stdin = sys.stdin.buffer
    header = json.loads(stdin.readline() or b"{}")
    result = _run(header, stdin.read())
    out.write(json.dumps(result) + "\n")  # ASCII-only: safe on any console code page
    out.flush()
    return 0


def extract_isolated(
    data: bytes, filename: str = "", tesseract: str | None = None, timeout: int = DEFAULT_TIMEOUT
) -> ExtractedDocument:
    header = json.dumps({"filename": filename, "tesseract": tesseract}).encode() + b"\n"
    try:
        proc = subprocess.run(
            worker_command(),
            input=header + data,
            capture_output=True,
            timeout=timeout,
            creationflags=_NO_WINDOW if sys.platform == "win32" else 0,
        )
    except subprocess.TimeoutExpired:
        raise ExtractionError("timeout", f"Parsing took longer than {timeout} s.") from None
    except OSError as exc:
        raise ExtractionError("worker_crashed", f"The file reader could not start: {exc}") from None
    lines = [ln for ln in proc.stdout.decode("ascii", "replace").splitlines() if ln.strip()]
    try:
        result = json.loads(lines[-1])
    except (IndexError, ValueError):
        tail = proc.stderr.decode("utf-8", "replace").strip()[-300:]
        raise ExtractionError(
            "worker_crashed",
            f"The file reader stopped unexpectedly (exit code {proc.returncode}). {tail}".strip(),
        ) from None
    if result.get("status") != "ok":
        raise ExtractionError(result.get("code", "parse_failed"), result.get("message", ""))
    return ExtractedDocument.model_validate(result["doc"])


if __name__ == "__main__":
    sys.exit(worker_main())

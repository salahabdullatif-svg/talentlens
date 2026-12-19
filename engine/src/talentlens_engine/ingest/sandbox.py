"""Run extraction in a separate process with a hard timeout (Section 5: sandboxed parsing).

A malformed or hostile file can hang or crash a parser; isolating it keeps the engine up.
"""

from __future__ import annotations

import multiprocessing as mp
import os
import queue
import sys
import time
from typing import Any

from .extract import ExtractionError, extract
from .model import ExtractedDocument

DEFAULT_TIMEOUT = 180  # seconds; OCR of a multi-page scan is the slow case


def _worker(data: bytes, filename: str, tesseract: str | None, out: Any) -> None:
    # A GUI parent can leave the worker without stdio; a stray print must not kill it.
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w"))  # noqa: SIM115
    try:
        out.put(("ok", extract(data, filename, tesseract).model_dump()))
    except ExtractionError as exc:
        out.put(("error", (exc.code, exc.message)))
    except Exception as exc:  # parser bug or hostile input
        out.put(("error", ("parse_failed", f"{type(exc).__name__}: {exc}"[:300])))


def extract_isolated(
    data: bytes, filename: str = "", tesseract: str | None = None, timeout: int = DEFAULT_TIMEOUT
) -> ExtractedDocument:
    ctx = mp.get_context("spawn")
    out = ctx.Queue()
    proc = ctx.Process(target=_worker, args=(data, filename, tesseract, out), daemon=True)
    proc.start()
    deadline = time.monotonic() + timeout
    try:
        while True:
            try:
                status, payload = out.get(timeout=1)
                break
            except queue.Empty:
                if not proc.is_alive():
                    try:  # the result may have landed just before the worker exited
                        status, payload = out.get(timeout=2)
                        break
                    except queue.Empty:
                        raise ExtractionError(
                            "worker_crashed",
                            f"The file reader stopped unexpectedly (exit code {proc.exitcode}).",
                        ) from None
                if time.monotonic() > deadline:
                    proc.kill()
                    proc.join(5)
                    raise ExtractionError(
                        "timeout", f"Parsing took longer than {timeout} s."
                    ) from None
    finally:
        if proc.is_alive():
            proc.join(5)
            if proc.is_alive():
                proc.kill()
    if status == "error":
        code, message = payload
        raise ExtractionError(code, message)
    return ExtractedDocument.model_validate(payload)

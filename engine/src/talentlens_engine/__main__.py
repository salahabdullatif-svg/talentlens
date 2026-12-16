"""Sidecar entry point.

Protocol with the desktop shell:
1. The shell writes one JSON line (see `config.Handshake`) to stdin.
2. The engine binds 127.0.0.1 and prints one JSON line to stdout:
   {"event": "ready", "port": <int>, "version": "<str>"}
3. When stdin closes (the shell exited or crashed) the engine exits.
"""

from __future__ import annotations

import json
import logging
import multiprocessing
import os
import socket
import sys
import threading

import uvicorn

from . import __version__
from .api.app import create_app
from .config import Handshake
from .state import EngineState


def _watch_parent() -> None:
    for _ in sys.stdin:
        pass
    os._exit(0)


def main() -> None:
    multiprocessing.freeze_support()  # sandboxed parsing spawns workers (PyInstaller-safe)
    line = sys.stdin.readline()
    if not line:
        print(json.dumps({"event": "error", "message": "no handshake on stdin"}), flush=True)
        sys.exit(2)
    handshake = Handshake.model_validate_json(line)
    logging.basicConfig(
        level=logging.INFO, stream=sys.stderr, format="%(levelname)s %(name)s: %(message)s"
    )

    state = EngineState(handshake)
    state.try_auto_unlock()
    app = create_app(state)

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", handshake.port))
    sock.listen(128)  # listen before announcing: early requests queue instead of failing
    port = sock.getsockname()[1]

    print(json.dumps({"event": "ready", "port": port, "version": __version__}), flush=True)
    threading.Thread(target=_watch_parent, daemon=True).start()

    config = uvicorn.Config(app, log_level="warning", access_log=False)
    uvicorn.Server(config).run(sockets=[sock])


if __name__ == "__main__":
    main()

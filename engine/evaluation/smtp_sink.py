"""A minimal local SMTP server that accepts mail and keeps it (tests and the end-to-end demo).
It never relays anything. Run `python -m evaluation.smtp_sink PORT DIR` to write each message
to DIR as an .eml file."""

from __future__ import annotations

import socketserver
import sys
import threading
from email import message_from_bytes, policy
from email.message import EmailMessage
from pathlib import Path


class _Handler(socketserver.StreamRequestHandler):
    def _say(self, line: str) -> None:
        self.wfile.write((line + "\r\n").encode())

    def handle(self) -> None:
        self._say("220 talentlens-sink ESMTP")
        mail_from, rcpt = "", []
        while True:
            raw = self.rfile.readline()
            if not raw:
                return
            cmd = raw.decode("utf-8", "replace").strip()
            verb = cmd.split(" ", 1)[0].upper()
            if verb in ("EHLO", "HELO"):
                self._say("250-talentlens-sink")
                self._say("250 8BITMIME")
            elif verb == "MAIL":
                mail_from, rcpt = cmd[10:].strip("<> "), []
                self._say("250 OK")
            elif verb == "RCPT":
                rcpt.append(cmd[8:].strip("<> "))
                self._say("250 OK")
            elif verb == "DATA":
                self._say("354 End data with <CR><LF>.<CR><LF>")
                lines = []
                while True:
                    ln = self.rfile.readline()
                    if ln in (b".\r\n", b".\n", b""):
                        break
                    lines.append(ln[1:] if ln.startswith(b"..") else ln)
                self.server.sink.keep(mail_from, rcpt, b"".join(lines))  # type: ignore[attr-defined]
                self._say("250 OK queued")
            elif verb in ("RSET", "NOOP"):
                self._say("250 OK")
            elif verb == "QUIT":
                self._say("221 Bye")
                return
            else:
                self._say("502 Command not implemented")


class _Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True


class SmtpSink:
    def __init__(self, port: int = 0, out_dir: Path | None = None):
        self.messages: list[EmailMessage] = []
        self.envelopes: list[tuple[str, list[str]]] = []
        self.out_dir = out_dir
        self._server = _Server(("127.0.0.1", port), _Handler)
        self._server.sink = self  # type: ignore[attr-defined]
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def keep(self, mail_from: str, rcpt: list[str], data: bytes) -> None:
        msg = message_from_bytes(data, policy=policy.default)
        self.messages.append(msg)  # type: ignore[arg-type]
        self.envelopes.append((mail_from, rcpt))
        if self.out_dir:
            self.out_dir.mkdir(parents=True, exist_ok=True)
            (self.out_dir / f"{len(self.messages):04d}.eml").write_bytes(data)

    def __enter__(self) -> SmtpSink:
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._server.shutdown()
        self._server.server_close()


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 2525
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else None
    with SmtpSink(port, out) as sink:
        print(f"smtp sink on 127.0.0.1:{sink.port}", flush=True)
        threading.Event().wait()

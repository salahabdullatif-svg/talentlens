"""Encrypted SQLite (SQLCipher) access with FTS5 and sqlite-vec loaded."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from importlib import resources
from pathlib import Path
from typing import Any

import sqlcipher3
import sqlite_vec

from ..errors import InvalidPassword

DB_FILE = "talentlens.db"


class Database:
    """One serialized connection shared by the engine.

    The engine is single-user (ADR-001); a lock keeps the connection safe across the
    FastAPI worker threads. Background workers (M1) get their own connections.
    """

    def __init__(self, path: Path, key: bytes):
        self.path = path
        self._lock = threading.RLock()
        self._conn = self._open(path, key)

    @staticmethod
    def _open(path: Path, key: bytes) -> Any:
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlcipher3.connect(str(path), check_same_thread=False, isolation_level=None)
        # Raw 256-bit key: no second KDF inside SQLCipher (Argon2id already ran).
        conn.execute(f"PRAGMA key = \"x'{key.hex()}'\"")
        try:
            conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
        except sqlcipher3.DatabaseError as exc:
            conn.close()
            raise InvalidPassword("The master password is not correct.") from exc
        conn.row_factory = sqlcipher3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA secure_delete = ON")
        conn.enable_load_extension(True)
        sqlite_vec.load(conn)
        conn.enable_load_extension(False)
        return conn

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def execute(self, sql: str, params: tuple | dict = ()) -> Any:
        with self._lock:
            return self._conn.execute(sql, params)

    def query(self, sql: str, params: tuple | dict = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, params).fetchall()]

    def query_one(self, sql: str, params: tuple | dict = ()) -> dict[str, Any] | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    @contextmanager
    def transaction(self) -> Iterator[Any]:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            else:
                self._conn.execute("COMMIT")

    # --- migrations -----------------------------------------------------------------

    def migrate(self) -> list[str]:
        """Apply pending numbered migrations in order; returns the names applied."""
        self.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            " name TEXT PRIMARY KEY,"
            " applied_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')))"
        )
        done = {r["name"] for r in self.query("SELECT name FROM schema_migrations")}
        files = sorted(
            f
            for f in resources.files("talentlens_engine.db.migrations").iterdir()
            if f.name.endswith(".sql")
        )
        applied: list[str] = []
        for f in files:
            if f.name in done:
                continue
            sql = f.read_text(encoding="utf-8")
            with self.transaction() as conn:
                for statement in _split_sql(sql):
                    conn.execute(statement)
                conn.execute("INSERT INTO schema_migrations(name) VALUES (?)", (f.name,))
            applied.append(f.name)
        return applied

    def schema_version(self) -> str | None:
        row = self.query_one("SELECT max(name) AS v FROM schema_migrations")
        return row["v"] if row else None

    def capabilities(self) -> dict[str, str]:
        return {
            "sqlite": self.query_one("SELECT sqlite_version() AS v")["v"],
            "sqlcipher": self.query_one("PRAGMA cipher_version")["cipher_version"],
            "sqlite_vec": self.query_one("SELECT vec_version() AS v")["v"],
        }


def _split_sql(script: str) -> list[str]:
    """Split a migration script into statements; a trigger body (with inner `;`) stays whole."""
    import sqlite3

    lines = [ln for ln in script.splitlines() if not ln.strip().startswith("--")]
    out: list[str] = []
    buf = ""
    for piece in "\n".join(lines).split(";"):
        buf += piece + ";"
        if sqlite3.complete_statement(buf):
            if buf.strip(" \n;"):
                out.append(buf.strip().rstrip(";").strip())
            buf = ""
    if buf.strip(" \n;"):
        out.append(buf.strip().rstrip(";").strip())
    return out

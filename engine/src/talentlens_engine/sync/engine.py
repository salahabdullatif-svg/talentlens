"""Encrypted multi-machine sync through a shared folder (M8, ADR-056).

The folder (a network share, or a OneDrive, Dropbox or Google Drive folder) holds:

    workspace.json                      workspace id and format (no secret)
    keys/<device>.json                  copy of that machine's vault.json (key slots only)
    changes/<device>/<seq>.tlsync       that machine's changes, AES-256-GCM, in order
    snapshots/<device>-<time>.tlsnap    whole database (SQLCipher-encrypted) for new machines

Each machine writes only its own files, so file-sync services never see two writers of one
file. Changes are merged per column, last writer wins by hybrid logical clock; a delete wins
over concurrent edits and is never undone by them; two rows created with the same unique key
(a tag name, a job's version number) are merged into the one with the smaller key. Every
machine applies the same rules to the same changes, so all of them end with the same data
whatever order the files arrive in.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import tempfile
import zlib
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import sqlcipher3
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from ..db.database import DB_FILE, Database
from ..errors import InvalidPassword, SyncError
from ..search.index import index_candidate
from ..security.vault import VAULT_FILE, Vault
from .tables import INSERT_ONLY, KEEP_BOTH, TableInfo, all_info

FORMAT = 1
MAGIC = b"TLSYNC1\n"
CHANGE_SUFFIX = ".tlsync"
SNAP_SUFFIX = ".tlsnap"
MAX_CHANGES_PER_FILE = 2000
MAX_BYTES_PER_FILE = 32 * 1024 * 1024
SNAPSHOTS_KEPT = 2  # per machine
_SEQ_NAME = re.compile(r"^(\d{12})\.tlsync$")
_DEVICE = re.compile(r"^[0-9a-f]{16}$")


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


# --- keys and files ---------------------------------------------------------------------


def sync_key(db_key: bytes, workspace_id: str) -> bytes:
    """A separate key for change files, derived from the database key."""
    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=workspace_id.encode(),
        info=b"talentlens-sync-v1",
    ).derive(db_key)


def _aad(workspace_id: str, device: str, seq: int) -> bytes:
    return f"{workspace_id}|{device}|{seq}".encode()


def seal(key: bytes, workspace_id: str, device: str, seq: int, payload: dict) -> bytes:
    raw = zlib.compress(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode())
    nonce = os.urandom(12)
    return MAGIC + nonce + AESGCM(key).encrypt(nonce, raw, _aad(workspace_id, device, seq))


def unseal(key: bytes, workspace_id: str, device: str, seq: int, blob: bytes) -> dict:
    if not blob.startswith(MAGIC):
        raise SyncError("A change file in the sync folder is not a TalentLens file.")
    nonce, body = blob[len(MAGIC) : len(MAGIC) + 12], blob[len(MAGIC) + 12 :]
    try:
        raw = AESGCM(key).decrypt(nonce, body, _aad(workspace_id, device, seq))
    except InvalidTag as exc:
        raise SyncError(
            "A change file could not be decrypted: it was altered, moved or belongs to another"
            " workspace."
        ) from exc
    return json.loads(zlib.decompress(raw))


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _enc(value: Any) -> Any:
    if isinstance(value, bytes | bytearray | memoryview):
        return {"$b": base64.b64encode(bytes(value)).decode()}
    return value


def _dec(value: Any) -> Any:
    if isinstance(value, dict) and "$b" in value:
        return base64.b64decode(value["$b"])
    return value


def _hlc_parts(hlc: str) -> tuple[int, int]:
    wall, counter, _ = hlc.split("-", 2)
    return int(wall), int(counter)


# --- local metadata -----------------------------------------------------------------------


def local_get(conn: Any, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM local_meta WHERE key = ?", (key,)).fetchone()
    return row[0] if row else default


def local_set(conn: Any, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO local_meta(key, value) VALUES (?, ?)"
        " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def workspace_id(conn: Any) -> str | None:
    row = conn.execute("SELECT value FROM workspace_meta WHERE key = 'workspace_id'").fetchone()
    return row[0] if row else None


# --- the folder ------------------------------------------------------------------------------


@dataclass
class Folder:
    root: Path

    @property
    def manifest(self) -> Path:
        return self.root / "workspace.json"

    def read_manifest(self) -> dict | None:
        try:
            data = json.loads(self.manifest.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as exc:
            raise SyncError("The sync folder's workspace.json cannot be read.") from exc
        if data.get("app") != "TalentLens" or data.get("format") != FORMAT:
            raise SyncError("The sync folder was made by another program or version.")
        return data

    def create(self, wid: str) -> None:
        body = {"app": "TalentLens", "format": FORMAT, "workspace": wid, "created_at": _now()}
        _write_atomic(self.manifest, json.dumps(body, indent=2).encode())

    def devices(self) -> list[str]:
        base = self.root / "changes"
        if not base.is_dir():
            return []
        return sorted(p.name for p in base.iterdir() if p.is_dir() and _DEVICE.match(p.name))

    def change_path(self, device: str, seq: int) -> Path:
        return self.root / "changes" / device / f"{seq:012d}{CHANGE_SUFFIX}"

    def change_seqs(self, device: str) -> list[int]:
        base = self.root / "changes" / device
        if not base.is_dir():
            return []
        out = []
        for p in base.iterdir():
            m = _SEQ_NAME.match(p.name)
            if m:
                out.append(int(m.group(1)))
        return sorted(out)

    def keys_path(self, device: str) -> Path:
        return self.root / "keys" / f"{device}.json"

    def key_files(self) -> list[dict]:
        base = self.root / "keys"
        out = []
        for p in base.glob("*.json") if base.is_dir() else []:
            try:
                out.append(json.loads(p.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
        return sorted(out, key=lambda k: k.get("published_at", ""), reverse=True)

    def snapshots(self) -> list[dict]:
        base = self.root / "snapshots"
        out = []
        for p in base.glob("*.json") if base.is_dir() else []:
            try:
                meta = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if (base / meta.get("file", "")).is_file():
                out.append(meta)
        return sorted(out, key=lambda m: m.get("created_at", ""), reverse=True)


# --- exporting this machine's changes -----------------------------------------------------


def _pk_text(conn: Any, values: Iterable[Any]) -> str:
    vals = list(values)
    marks = ", ".join("?" * len(vals))
    return conn.execute(f"SELECT json_array({marks})", vals).fetchone()[0]


def _where(info: TableInfo) -> str:
    return " AND ".join(f"{c} = ?" for c in info.pk)


def _clocks(conn: Any, tbl: str, pk: str) -> dict[str, str]:
    rows = conn.execute("SELECT col, hlc FROM sync_clock WHERE tbl = ? AND pk = ?", (tbl, pk))
    return {r[0]: r[1] for r in rows.fetchall()}


def export(db: Database, folder: Folder, key: bytes, wid: str) -> int:
    """Write queued local changes to this machine's next change files. Returns how many
    rows were written. The file is written before the queue is cleared, so a crash can only
    repeat changes, which applying again ignores."""
    total = 0
    while True:
        with db.transaction() as conn:
            device = local_get(conn, "device_id")
            rows = conn.execute(
                "SELECT seq, tbl, pk, op, cols FROM sync_outbox ORDER BY seq LIMIT ?",
                (MAX_CHANGES_PER_FILE * 4,),
            ).fetchall()
            if not rows:
                return total
            infos = all_info(conn)
            names = Applier(conn, infos)
            groups: dict[tuple[str, str], dict[str, Any]] = {}
            for r in rows:
                # A key queued before a merge is sent under the key it has now.
                queued = r["pk"]
                if r["tbl"] in infos:
                    queued = names._translate_pk(infos[r["tbl"]], queued)  # noqa: SLF001
                g = groups.setdefault(
                    (r["tbl"], queued), {"full": False, "cols": set(), "seqs": []}
                )
                g["seqs"].append(r["seq"])
                if r["op"] == "upsert":
                    if r["cols"] is None:
                        g["full"] = True
                    else:
                        g["cols"].update(json.loads(r["cols"]))
            changes, size, last = [], 0, rows[-1]["seq"]
            for (tbl, pk), g in groups.items():
                info = infos.get(tbl)
                if info is None:
                    continue
                keys = json.loads(pk)
                row = conn.execute(f"SELECT * FROM {tbl} WHERE {_where(info)}", keys).fetchone()
                if row is None:
                    tomb = conn.execute(
                        "SELECT hlc FROM sync_tombstones WHERE tbl = ? AND pk = ?", (tbl, pk)
                    ).fetchone()
                    if tomb:
                        changes.append({"t": tbl, "k": pk, "d": tomb[0]})
                    continue
                clocks = _clocks(conn, tbl, pk)
                star = clocks.get("*", "")
                cols = info.columns if g["full"] else [c for c in info.columns if c in g["cols"]]
                values = {c: [_enc(row[c]), max(clocks.get(c, ""), star)] for c in cols}
                change: dict[str, Any] = {"t": tbl, "k": pk, "v": values}
                if g["full"]:
                    change["i"] = star
                changes.append(change)
                size += sum(len(str(v[0])) for v in values.values())
                if size > MAX_BYTES_PER_FILE or len(changes) >= MAX_CHANGES_PER_FILE:
                    # Stop at this key: what is left of the queue goes in the next file.
                    last = _cut(rows, groups, (tbl, pk))
                    break
            seq = int(local_get(conn, "sync_seq", "0")) + 1
            schema = conn.execute("SELECT max(name) FROM schema_migrations").fetchone()[0]
            payload = {"format": FORMAT, "device": device, "seq": seq, "schema": schema,
                       "created_at": _now(), "changes": changes}  # fmt: skip
            _write_atomic(folder.change_path(device, seq), seal(key, wid, device, seq, payload))
            conn.execute("DELETE FROM sync_outbox WHERE seq <= ?", (last,))
            local_set(conn, "sync_seq", str(seq))
            total += len(changes)


def _cut(rows: list, groups: dict, upto: tuple[str, str]) -> int:
    """The outbox position that covers every group up to and including `upto` and nothing
    of the groups after it. Rows of finished groups that come after an unfinished one stay
    queued; sending them again later is harmless."""
    order = list(groups)
    later = [seq for key in order[order.index(upto) + 1 :] for seq in groups[key]["seqs"]]
    return min(later) - 1 if later else rows[-1]["seq"]


# --- applying changes from other machines ------------------------------------------------


@dataclass
class ApplyResult:
    applied: int = 0
    candidates: set[str] = field(default_factory=set)
    users: bool = False
    max_hlc: str = ""


class Applier:
    """Applies change records inside one transaction, with foreign keys off (rows from
    different machines can arrive before their parents)."""

    def __init__(self, conn: Any, infos: dict[str, TableInfo] | None = None):
        self.conn = conn
        self.infos = infos or all_info(conn)
        self.result = ApplyResult()

    # helpers
    def _alias(self, tbl: str, pk: str) -> str:
        seen = set()
        while pk not in seen:
            seen.add(pk)
            row = self.conn.execute(
                "SELECT winner FROM sync_alias WHERE tbl = ? AND pk = ?", (tbl, pk)
            ).fetchone()
            if not row:
                return pk
            pk = row[0]
        return pk

    def _translate_fk(self, info: TableInfo, col: str, value: Any) -> Any:
        parent = info.fks.get(col)
        if parent is None or value is None or parent not in self.infos:
            return value
        if len(self.infos[parent].pk) != 1:
            return value
        winner = self._alias(parent, _pk_text(self.conn, [value]))
        return json.loads(winner)[0]

    def _translate_pk(self, info: TableInfo, pk: str) -> str:
        vals = json.loads(pk)
        if not any(c in info.fks for c in info.pk):
            return self._alias(info.name, pk)
        vals = [self._translate_fk(info, c, v) for c, v in zip(info.pk, vals, strict=True)]
        return self._alias(info.name, _pk_text(self.conn, vals))

    def _tombstone(self, tbl: str, pk: str) -> str | None:
        row = self.conn.execute(
            "SELECT hlc FROM sync_tombstones WHERE tbl = ? AND pk = ?", (tbl, pk)
        ).fetchone()
        return row[0] if row else None

    def _row(self, info: TableInfo, pk: str) -> Any:
        return self.conn.execute(
            f"SELECT * FROM {info.name} WHERE {_where(info)}", json.loads(pk)
        ).fetchone()

    def _note(self, info: TableInfo, pk: str, row: Any = None) -> None:
        self.result.applied += 1
        t = info.name
        if t == "users" or t == "workspace_meta":
            self.result.users = True
        if t in ("candidates", "candidate_identity"):
            self.result.candidates.add(json.loads(pk)[0])
        elif t == "candidate_versions" and row is not None:
            self.result.candidates.add(row["candidate_id"])

    def _see(self, hlc: str) -> None:
        if hlc and hlc > self.result.max_hlc:
            self.result.max_hlc = hlc

    # deletes
    def delete(self, tbl: str, pk: str, hlc: str) -> None:
        info = self.infos.get(tbl)
        if info is None or tbl in INSERT_ONLY:
            return
        self._see(hlc)
        pk = self._translate_pk(info, pk)
        row = self._row(info, pk)
        if row is not None and _clocks(self.conn, tbl, pk).get("*", "") > hlc:
            return  # the row was added again after this delete: the newer insert stays
        old = self._tombstone(tbl, pk)
        self.conn.execute(
            "INSERT OR REPLACE INTO sync_tombstones(tbl, pk, hlc) VALUES (?, ?, ?)",
            (tbl, pk, max(old or "", hlc)),
        )
        if row is not None:
            self._note(info, pk, row)
            self.conn.execute(f"DELETE FROM {tbl} WHERE {_where(info)}", json.loads(pk))
        self.conn.execute("DELETE FROM sync_clock WHERE tbl = ? AND pk = ?", (tbl, pk))
        self.conn.execute("DELETE FROM sync_pending WHERE tbl = ? AND pk = ?", (tbl, pk))

    # inserts and edits
    def upsert(self, tbl: str, pk: str, values: dict[str, list], star: str | None) -> None:
        info = self.infos.get(tbl)
        if info is None:
            return
        pk = self._translate_pk(info, pk)
        vals = {
            c: (self._translate_fk(info, c, _dec(v)), h)
            for c, (v, h) in values.items()
            if c in info.columns  # a column from a newer version is ignored
        }
        for _, h in vals.values():
            self._see(h)
        self._see(star or "")
        tomb = self._tombstone(tbl, pk)
        if tomb is not None and (star is None or star <= tomb):
            return  # deleted: the delete wins over edits and over older inserts
        if tbl in INSERT_ONLY:
            if star is not None and self._row(info, pk) is None:
                self._insert(info, pk, {c: v for c, (v, _) in vals.items()})
                self.conn.execute(
                    "INSERT OR REPLACE INTO sync_clock(tbl, pk, col, hlc) VALUES (?, ?, '*', ?)",
                    (tbl, pk, star),
                )
                self._note(info, pk)
            return
        row = self._row(info, pk)
        if row is not None:
            self._merge(info, pk, vals, star)
            return
        if star is None:
            # Edits to a row whose insert has not arrived yet (from a third machine).
            for c, (v, h) in vals.items():
                cur = self.conn.execute(
                    "SELECT hlc FROM sync_pending WHERE tbl = ? AND pk = ? AND col = ?",
                    (tbl, pk, c),
                ).fetchone()
                if cur is None or h > cur[0]:
                    self.conn.execute(
                        "INSERT OR REPLACE INTO sync_pending(tbl, pk, col, value, hlc)"
                        " VALUES (?, ?, ?, ?, ?)",
                        (tbl, pk, c, json.dumps(_enc(v)), h),
                    )
            return
        if tomb is not None:
            self.conn.execute("DELETE FROM sync_tombstones WHERE tbl = ? AND pk = ?", (tbl, pk))
        for p in self.conn.execute(
            "SELECT col, value, hlc FROM sync_pending WHERE tbl = ? AND pk = ?", (tbl, pk)
        ).fetchall():
            if p["col"] in info.columns and p["hlc"] > vals.get(p["col"], (None, ""))[1]:
                vals[p["col"]] = (_dec(json.loads(p["value"])), p["hlc"])
        self.conn.execute("DELETE FROM sync_pending WHERE tbl = ? AND pk = ?", (tbl, pk))
        conflict = self._unique_conflict(info, pk, vals)
        if conflict is not None and tbl in KEEP_BOTH:
            col = KEEP_BOTH[tbl]
            if conflict < pk:
                vals[col] = (disambiguate(vals[col][0], pk), vals[col][1])
            else:
                self._rename(info, conflict, col)
            conflict = None
        if conflict is not None and conflict < pk:
            # The row already here wins; this one becomes another name for it.
            self.conn.execute(
                "INSERT OR REPLACE INTO sync_alias(tbl, pk, winner) VALUES (?, ?, ?)",
                (tbl, pk, conflict),
            )
            self._redirect_children(info, json.loads(pk), json.loads(conflict))
            self._merge(info, conflict, self._data_only(info, vals), None)
            return
        loser = None
        if conflict is not None:
            loser = self._retire(info, conflict, winner=pk)
        self._insert(info, pk, {c: v for c, (v, _) in vals.items()})
        self.conn.execute(
            "INSERT OR REPLACE INTO sync_clock(tbl, pk, col, hlc) VALUES (?, ?, '*', ?)",
            (tbl, pk, star),
        )
        for c, (_, h) in vals.items():
            if h > star:
                self.conn.execute(
                    "INSERT OR REPLACE INTO sync_clock(tbl, pk, col, hlc) VALUES (?, ?, ?, ?)",
                    (tbl, pk, c, h),
                )
        if loser is not None:
            self._merge(info, pk, self._data_only(info, loser), None)
        self._note(info, pk, self._row(info, pk))

    def _rename(self, info: TableInfo, pk: str, col: str) -> None:
        """The row loses a contested name: it keeps it with a suffix (every machine alike;
        the clock is not changed, so a later rename still wins)."""
        row = self._row(info, pk)
        if row is not None:
            self.conn.execute(
                f"UPDATE {info.name} SET {col} = ? WHERE {_where(info)}",
                (disambiguate(row[col], pk), *json.loads(pk)),
            )

    def _data_only(self, info: TableInfo, vals: dict) -> dict:
        unique_cols = {c for u in info.uniques for c in u}
        return {c: v for c, v in vals.items() if c not in info.pk and c not in unique_cols}

    def _merge(self, info: TableInfo, pk: str, vals: dict, star: str | None) -> None:
        clocks = _clocks(self.conn, info.name, pk)
        base = clocks.get("*", "")
        changes: dict[str, Any] = {}
        for c, (v, h) in vals.items():
            if c in info.pk:
                continue
            if h > max(clocks.get(c, ""), base):
                changes[c] = v
                self.conn.execute(
                    "INSERT OR REPLACE INTO sync_clock(tbl, pk, col, hlc) VALUES (?, ?, ?, ?)",
                    (info.name, pk, c, h),
                )
        if star and star > base:
            self.conn.execute(
                "INSERT OR REPLACE INTO sync_clock(tbl, pk, col, hlc) VALUES (?, ?, '*', ?)",
                (info.name, pk, star),
            )
        if changes:
            sets = ", ".join(f"{c} = ?" for c in changes)
            try:
                self.conn.execute(
                    f"UPDATE {info.name} SET {sets} WHERE {_where(info)}",
                    (*changes.values(), *json.loads(pk)),
                )
            except sqlcipher3.IntegrityError:
                if info.name not in KEEP_BOTH or KEEP_BOTH[info.name] not in changes:
                    # An edit that would collide with another row's unique key: the row
                    # stays as it is (the same happens on every machine).
                    return
                col = KEEP_BOTH[info.name]
                holder = self.conn.execute(
                    f"SELECT {info.pk[0]} FROM {info.name} WHERE {col} = ?", (changes[col],)
                ).fetchone()
                other = _pk_text(self.conn, [holder[0]]) if holder else None
                if other is not None and other < pk:
                    changes[col] = disambiguate(changes[col], pk)
                elif other is not None:
                    self._rename(info, other, col)
                self.conn.execute(
                    f"UPDATE {info.name} SET {sets} WHERE {_where(info)}",
                    (*changes.values(), *json.loads(pk)),
                )
            self._note(info, pk, self._row(info, pk))

    def _insert(self, info: TableInfo, pk: str, values: dict[str, Any]) -> None:
        data = dict(zip(info.pk, json.loads(pk), strict=True))
        data.update({c: v for c, v in values.items() if c not in info.pk})
        cols = list(data)
        self.conn.execute(
            f"INSERT INTO {info.name}({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
            [data[c] for c in cols],
        )

    def _unique_conflict(self, info: TableInfo, pk: str, vals: dict) -> str | None:
        """Another row with the same unique key: returns its primary key."""
        best: str | None = None
        for cols in info.uniques:
            if not all(c in vals for c in cols):
                continue
            key = [vals[c][0] for c in cols]
            if any(v is None for v in key):
                continue
            where = " AND ".join(f"{c} = ?" for c in cols)
            row = self.conn.execute(
                f"SELECT {', '.join(info.pk)} FROM {info.name} WHERE {where}", key
            ).fetchone()
            if row is not None:
                other = _pk_text(self.conn, list(row))
                if other != pk and (best is None or other < best):
                    best = other
        return best

    def _retire(self, info: TableInfo, loser: str, winner: str) -> dict:
        """Replace the row `loser` by `winner`: children follow, the old key redirects.
        Returns the old row's values with their clocks, to merge into the winner."""
        row = self._row(info, loser)
        clocks = _clocks(self.conn, info.name, loser)
        base = clocks.get("*", "")
        vals = {c: (row[c], max(clocks.get(c, ""), base)) for c in info.columns}
        loser_key = json.loads(loser)
        winner_key = json.loads(winner)
        self._redirect_children(info, loser_key, winner_key)
        self.conn.execute(f"DELETE FROM {info.name} WHERE {_where(info)}", loser_key)
        self.conn.execute("DELETE FROM sync_clock WHERE tbl = ? AND pk = ?", (info.name, loser))
        self.conn.execute(
            "INSERT OR REPLACE INTO sync_alias(tbl, pk, winner) VALUES (?, ?, ?)",
            (info.name, loser, winner),
        )
        return vals

    def _redirect_children(self, info: TableInfo, loser_key: list, winner_key: list) -> None:
        """Rows that point to the retired key point to the winner (also rows that arrived
        before their parent, which never existed here under the retired key)."""
        if len(info.pk) != 1:
            return
        for child in self.infos.values():
            for col, parent in child.fks.items():
                if parent != info.name:
                    continue
                if col in child.pk:
                    self._rekey_children(child, col, loser_key[0], winner_key[0])
                else:
                    self.conn.execute(
                        f"UPDATE {child.name} SET {col} = ? WHERE {col} = ?",
                        (winner_key[0], loser_key[0]),
                    )

    def _rekey_children(self, child: TableInfo, col: str, loser: Any, winner: Any) -> None:
        """Children whose own key contains the retired parent key (a tag's members): each
        moves to the winner's key with its clocks, or merges into the row already there;
        tombstones and early edits move too, exactly as another machine translates them."""
        idx = child.pk.index(col)

        def moved(pk: str) -> str | None:
            vals = json.loads(pk)
            if vals[idx] != loser:
                return None
            vals[idx] = winner
            return _pk_text(self.conn, vals)

        for r in self.conn.execute(
            f"SELECT * FROM {child.name} WHERE {col} = ?", (loser,)
        ).fetchall():
            old = _pk_text(self.conn, [r[c] for c in child.pk])
            new = moved(old)
            clocks = _clocks(self.conn, child.name, old)
            base = clocks.get("*", "")
            vals = {c: (r[c], max(clocks.get(c, ""), base)) for c in child.columns}
            self.conn.execute(f"DELETE FROM {child.name} WHERE {_where(child)}", json.loads(old))
            self.conn.execute("DELETE FROM sync_clock WHERE tbl = ? AND pk = ?", (child.name, old))
            if self._row(child, new) is not None:
                self._merge(child, new, vals, base or None)
            else:
                self._insert(child, new, {c: v for c, (v, _) in vals.items()})
                for c, h in clocks.items():
                    self.conn.execute(
                        "INSERT OR REPLACE INTO sync_clock(tbl, pk, col, hlc) VALUES (?, ?, ?, ?)",
                        (child.name, new, c, h),
                    )
        for t in self.conn.execute(
            "SELECT pk, hlc FROM sync_tombstones WHERE tbl = ?", (child.name,)
        ).fetchall():
            new = moved(t["pk"])
            if new is None:
                continue
            self.conn.execute(
                "DELETE FROM sync_tombstones WHERE tbl = ? AND pk = ?", (child.name, t["pk"])
            )
            cur = self._tombstone(child.name, new)
            self.conn.execute(
                "INSERT OR REPLACE INTO sync_tombstones(tbl, pk, hlc) VALUES (?, ?, ?)",
                (child.name, new, max(cur or "", t["hlc"])),
            )
        for p in self.conn.execute(
            "SELECT pk, col, value, hlc FROM sync_pending WHERE tbl = ?", (child.name,)
        ).fetchall():
            new = moved(p["pk"])
            if new is None:
                continue
            self.conn.execute(
                "DELETE FROM sync_pending WHERE tbl = ? AND pk = ? AND col = ?",
                (child.name, p["pk"], p["col"]),
            )
            cur = self.conn.execute(
                "SELECT hlc FROM sync_pending WHERE tbl = ? AND pk = ? AND col = ?",
                (child.name, new, p["col"]),
            ).fetchone()
            if cur is None or p["hlc"] > cur[0]:
                self.conn.execute(
                    "INSERT OR REPLACE INTO sync_pending(tbl, pk, col, value, hlc)"
                    " VALUES (?, ?, ?, ?, ?)",
                    (child.name, new, p["col"], p["value"], p["hlc"]),
                )

    def collect_orphans(self) -> int:
        """Rows whose parent was deleted on another machine while they were being added:
        removed (or their link cleared), the same way on every machine."""
        removed = 0
        while True:
            round_removed = 0
            for child in self.infos.values():
                for col, parent, action in child.cascade:
                    pinfo = self.infos.get(parent)
                    if pinfo is None or len(pinfo.pk) != 1 or child.name in INSERT_ONLY:
                        continue
                    rows = self.conn.execute(
                        f"SELECT c.*, t.hlc AS _tomb FROM {child.name} c"
                        f" JOIN sync_tombstones t ON t.tbl = ? AND t.pk = json_array(c.{col})"
                        f" WHERE NOT EXISTS (SELECT 1 FROM {parent} p WHERE p.{pinfo.pk[0]} = c.{col})",
                        (parent,),
                    ).fetchall()
                    for r in rows:
                        cpk = _pk_text(self.conn, [r[c] for c in child.pk])
                        if action == "CASCADE":
                            self.conn.execute(
                                f"DELETE FROM {child.name} WHERE {_where(child)}",
                                json.loads(cpk),
                            )
                            self.conn.execute(
                                "INSERT OR REPLACE INTO sync_tombstones(tbl, pk, hlc)"
                                " VALUES (?, ?, ?)",
                                (child.name, cpk, r["_tomb"]),
                            )
                            self.conn.execute(
                                "DELETE FROM sync_clock WHERE tbl = ? AND pk = ?", (child.name, cpk)
                            )
                            self._note(child, cpk, r)
                            round_removed += 1
                        elif action == "SET NULL":
                            self.conn.execute(
                                f"UPDATE {child.name} SET {col} = NULL WHERE {_where(child)}",
                                json.loads(cpk),
                            )
                            round_removed += 1
            removed += round_removed
            if not round_removed:
                return removed


def disambiguate(value: str, pk: str) -> str:
    return f"{value} ({hashlib.sha256(pk.encode()).hexdigest()[:4]})"


def apply_file(db: Database, payload: dict, device: str, seq: int) -> ApplyResult:
    """Apply one machine's change file and record how far that machine has been read."""
    with db._lock:  # noqa: SLF001 - pragmas must be set outside the transaction
        conn = db._conn  # noqa: SLF001
        conn.execute("PRAGMA foreign_keys = OFF")
        try:
            with db.transaction() as conn:
                conn.execute("UPDATE sync_apply SET active = 1 WHERE id = 1")
                applier = Applier(conn)
                for ch in payload.get("changes", []):
                    if "d" in ch:
                        applier.delete(ch["t"], ch["k"], ch["d"])
                    else:
                        applier.upsert(ch["t"], ch["k"], ch.get("v", {}), ch.get("i"))
                applier.collect_orphans()
                for cid in sorted(applier.result.candidates):
                    index_candidate(conn, cid)
                _observe(conn, applier.result.max_hlc)
                conn.execute(
                    "INSERT INTO sync_peers(device_id, last_seq, last_seen) VALUES (?, ?, ?)"
                    " ON CONFLICT(device_id) DO UPDATE SET last_seq = excluded.last_seq,"
                    " last_seen = excluded.last_seen",
                    (device, seq, payload.get("created_at")),
                )
                conn.execute("UPDATE sync_apply SET active = 0 WHERE id = 1")
        finally:
            conn.execute("PRAGMA foreign_keys = ON")
    return applier.result


def _observe(conn: Any, hlc: str) -> None:
    """Hybrid logical clock: after seeing another machine's clock, local changes are
    stamped later than it even if this computer's clock is behind."""
    if not hlc:
        return
    wall, counter = _hlc_parts(hlc)
    conn.execute(
        "UPDATE sync_apply SET counter = CASE WHEN ? > wall THEN ? + 1"
        " WHEN ? = wall THEN max(counter, ?) + 1 ELSE counter END,"
        " wall = max(wall, ?) WHERE id = 1",
        (wall, counter, wall, counter, wall),
    )


def import_changes(db: Database, folder: Folder, key: bytes, wid: str,
                   schema: str) -> ApplyResult:  # fmt: skip
    """Apply every new change file from the other machines, each machine in order. A gap
    (a file not yet copied by the sync service) stops that machine until the next run."""
    total = ApplyResult()
    with db.transaction() as conn:
        me = local_get(conn, "device_id")
        peers = {
            r[0]: r[1]
            for r in conn.execute("SELECT device_id, last_seq FROM sync_peers").fetchall()
        }
    for device in folder.devices():
        if device == me:
            continue
        seq = peers.get(device, 0)
        for n in folder.change_seqs(device):
            if n <= seq:
                continue
            if n != seq + 1:
                break  # wait for the missing file
            blob = folder.change_path(device, n).read_bytes()
            payload = unseal(key, wid, device, n, blob)
            if payload.get("schema", "") > schema:
                raise SyncError(
                    "Another computer uses a newer TalentLens. Update this computer to keep"
                    " syncing.",
                    code="sync_update_needed",
                )
            res = apply_file(db, payload, device, n)
            total.applied += res.applied
            total.candidates |= res.candidates
            total.users = total.users or res.users
            seq = n
    return total


# --- snapshots and joining ------------------------------------------------------------------


def write_snapshot(db: Database, folder: Folder) -> dict:
    """A copy of the whole database for machines that join later. SQLCipher writes it
    encrypted with the same key; nothing is decrypted on disk."""
    with db._lock:  # noqa: SLF001
        device = local_get(db._conn, "device_id")  # noqa: SLF001
        stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
        name = f"{device}-{stamp}{SNAP_SUFFIX}"
        with tempfile.TemporaryDirectory() as tmp:
            local = Path(tmp) / name
            db.execute("VACUUM INTO ?", (str(local),))
            digest = hashlib.sha256(local.read_bytes()).hexdigest()
            dest = folder.root / "snapshots" / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            part = dest.with_name(f".{name}.tmp")
            shutil.copyfile(local, part)
            os.replace(part, dest)
        schema = db.schema_version()
    meta = {"file": name, "device": device, "created_at": _now(), "schema": schema,
            "sha256": digest}  # fmt: skip
    _write_atomic(dest.with_suffix(".json"), json.dumps(meta, indent=2).encode())
    _prune_snapshots(folder, device)
    return meta


def _prune_snapshots(folder: Folder, device: str) -> None:
    mine = [m for m in folder.snapshots() if m.get("device") == device]
    for meta in mine[SNAPSHOTS_KEPT:]:
        base = folder.root / "snapshots"
        for p in (base / meta["file"], (base / meta["file"]).with_suffix(".json")):
            p.unlink(missing_ok=True)


def publish_keys(folder: Folder, device: str, vault_path: Path) -> None:
    """Copy this machine's key slots (vault.json) to the folder, for machines that join."""
    meta = json.loads(vault_path.read_text(encoding="utf-8"))
    body = {"device": device, "published_at": _now(), "vault": meta}
    path = folder.keys_path(device)
    try:
        if json.loads(path.read_text(encoding="utf-8")).get("vault") == meta:
            return
    except (OSError, ValueError):
        pass
    _write_atomic(path, json.dumps(body, indent=2).encode())


def open_with_folder_keys(folder: Folder, password: str, username: str | None,
                          tmp: Path) -> tuple[bytes, dict]:  # fmt: skip
    """Find the database key with the password (and user name), using the key slots the
    machines of this workspace published."""
    last: Exception | None = None
    for entry in folder.key_files():
        (tmp / VAULT_FILE).write_text(json.dumps(entry["vault"]), encoding="utf-8")
        try:
            return Vault(tmp).open(password, username), entry["vault"]
        except InvalidPassword as exc:
            last = exc
    if last is None:
        raise SyncError("The sync folder has no TalentLens keys yet.")
    raise last


LOCAL_ONLY_RESET = (
    "DELETE FROM sync_outbox",
    "DELETE FROM sync_peers",
    "DELETE FROM jobs",
    "DELETE FROM source_seen",
    "DELETE FROM sources",
    "DELETE FROM ai_runs",
    "DELETE FROM settings WHERE key <> 'search.index_version'",
)


def join(folder: Folder, data_dir: Path, password: str, username: str | None) -> bytes:
    """Set up this computer from the newest snapshot in the folder. Returns the key."""
    if (data_dir / VAULT_FILE).exists():
        raise SyncError("This computer already has TalentLens data. Joining needs a new one.")
    manifest = folder.read_manifest()
    if manifest is None:
        raise SyncError("This folder is not a TalentLens sync folder.")
    snaps = folder.snapshots()
    if not snaps:
        raise SyncError("The sync folder has no snapshot yet. Sync once from the first computer.")
    data_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=data_dir) as tmp:
        key, vault_meta = open_with_folder_keys(folder, password, username, Path(tmp))
        snap = snaps[0]
        staged = Path(tmp) / DB_FILE
        shutil.copyfile(folder.root / "snapshots" / snap["file"], staged)
        if hashlib.sha256(staged.read_bytes()).hexdigest() != snap["sha256"]:
            raise SyncError("The snapshot in the sync folder is incomplete. Try again later.")
        db = Database(staged, key)  # raises InvalidPassword if the key does not fit
        try:
            db.migrate()
            with db.transaction() as conn:
                origin = local_get(conn, "device_id")
                origin_seq = int(local_get(conn, "sync_seq", "0"))
                peers = conn.execute("SELECT device_id, last_seq FROM sync_peers").fetchall()
                peers = [(r[0], r[1]) for r in peers] + [(origin, origin_seq)]
                for sql in LOCAL_ONLY_RESET:
                    conn.execute(sql)
                local_set(conn, "device_id", os.urandom(8).hex())
                local_set(conn, "sync_seq", "0")
                conn.execute("DELETE FROM local_meta WHERE key = 'sync_snapshot_at'")
                conn.executemany(
                    "INSERT OR REPLACE INTO sync_peers(device_id, last_seq) VALUES (?, ?)", peers
                )
        finally:
            db.close()
        (Path(tmp) / VAULT_FILE).write_text(json.dumps(vault_meta, indent=2), encoding="utf-8")
        os.replace(staged, data_dir / DB_FILE)
        os.replace(Path(tmp) / VAULT_FILE, data_dir / VAULT_FILE)
    return key

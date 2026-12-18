"""Master-password vault: derives the SQLCipher key with Argon2id.

Format 1 (single user): `vault.json` holds only the salt and KDF parameters (no secret);
the database key is derived from the master password. Whether a password is right is decided
by SQLCipher itself: a wrong key cannot read the database header. Optionally the derived key
is kept in the OS keychain ("remember on this device").

Format 2 (user accounts, M8, ADR-055): the database key stays the same, and `vault.json`
holds one key slot per active user: the key encrypted with AES-256-GCM under a key derived
from that user's password with Argon2id. A slot is found by a salted hash of the user name,
so the file does not list who has an account. The slots are copies of the `users` table
(which is encrypted and synchronised); the file is rewritten from it.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets as pysecrets
from dataclasses import dataclass
from pathlib import Path

from argon2.low_level import Type, hash_secret_raw
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from ..errors import (
    InvalidPassword,
    UsernameRequired,
    VaultAlreadyInitialized,
    VaultNotInitialized,
    WeakPassword,
)

VAULT_FILE = "vault.json"
VAULT_FORMAT = 1
USERS_FORMAT = 2
MIN_PASSWORD_LENGTH = 10


@dataclass(frozen=True)
class KdfParams:
    time_cost: int = 3
    memory_cost_kib: int = 64 * 1024
    parallelism: int = 4
    key_len: int = 32


def derive_key(password: str, salt: bytes, params: KdfParams) -> bytes:
    return hash_secret_raw(
        secret=password.encode("utf-8"),
        salt=salt,
        time_cost=params.time_cost,
        memory_cost=params.memory_cost_kib,
        parallelism=params.parallelism,
        hash_len=params.key_len,
        type=Type.ID,
    )


def check_password_strength(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise WeakPassword(f"Master password must have at least {MIN_PASSWORD_LENGTH} characters.")
    classes = sum(
        [
            any(c.isalpha() for c in password),
            any(c.isdigit() for c in password),
            any(not c.isalnum() for c in password),
        ]
    )
    if classes < 2:
        raise WeakPassword("Use a mix of letters, digits or symbols.")


def normalize_username(username: str) -> str:
    return " ".join(username.strip().split()).casefold()


def user_tag(lookup_salt: str, username: str) -> str:
    """Salted hash that finds a user's slot without writing the name in the file."""
    raw = bytes.fromhex(lookup_salt) + normalize_username(username).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def make_slot(username: str, password: str, key: bytes, lookup_salt: str,
              params: KdfParams | None = None) -> dict:  # fmt: skip
    """Encrypt the database key under a key derived from this user's password."""
    check_password_strength(password)
    p = params or KdfParams()
    salt = pysecrets.token_bytes(16)
    nonce = pysecrets.token_bytes(12)
    tag = user_tag(lookup_salt, username)
    kek = derive_key(password, salt, p)
    wrapped = AESGCM(kek).encrypt(nonce, key, f"talentlens-slot|{tag}".encode())
    return {
        "user": tag, "salt": salt.hex(), "nonce": nonce.hex(), "key": wrapped.hex(),
        "time_cost": p.time_cost, "memory_cost_kib": p.memory_cost_kib,
        "parallelism": p.parallelism, "key_len": p.key_len,
    }  # fmt: skip


def open_slot(slot: dict, password: str) -> bytes:
    params = KdfParams(
        time_cost=slot["time_cost"],
        memory_cost_kib=slot["memory_cost_kib"],
        parallelism=slot["parallelism"],
        key_len=slot["key_len"],
    )
    kek = derive_key(password, bytes.fromhex(slot["salt"]), params)
    try:
        return AESGCM(kek).decrypt(
            bytes.fromhex(slot["nonce"]),
            bytes.fromhex(slot["key"]),
            f"talentlens-slot|{slot['user']}".encode(),
        )
    except InvalidTag as exc:
        raise InvalidPassword("The user name or password is not correct.") from exc


def find_slot(slots: list[dict], lookup_salt: str, username: str) -> dict | None:
    tag = user_tag(lookup_salt, username)
    return next((s for s in slots if s.get("user") == tag), None)


class Vault:
    def __init__(self, data_dir: Path, params: KdfParams | None = None):
        self.data_dir = data_dir
        self.path = data_dir / VAULT_FILE
        self._default_params = params or KdfParams()

    @property
    def initialized(self) -> bool:
        return self.path.exists()

    def create(self, password: str) -> bytes:
        if self.initialized:
            raise VaultAlreadyInitialized("The vault already exists.")
        check_password_strength(password)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        salt = pysecrets.token_bytes(16)
        p = self._default_params
        meta = {
            "format": VAULT_FORMAT,
            "kdf": "argon2id",
            "salt": salt.hex(),
            "time_cost": p.time_cost,
            "memory_cost_kib": p.memory_cost_kib,
            "parallelism": p.parallelism,
            "key_len": p.key_len,
        }
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(meta, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)
        return derive_key(password, salt, p)

    def meta(self) -> dict:
        if not self.initialized:
            raise VaultNotInitialized("Create a master password first.")
        return json.loads(self.path.read_text(encoding="utf-8"))

    @property
    def multi_user(self) -> bool:
        return self.initialized and self.meta().get("format") == USERS_FORMAT

    def open(self, password: str, username: str | None = None) -> bytes:
        """The database key for this password (format 1) or user and password (format 2)."""
        meta = self.meta()
        if meta.get("format") != USERS_FORMAT:
            return self.derive(password)
        if not username or not username.strip():
            raise UsernameRequired("Enter your user name.")
        slot = find_slot(meta.get("slots", []), meta["lookup_salt"], username)
        if slot is None:
            # Same cost and answer as a wrong password, so names cannot be probed.
            derive_key(password, b"\0" * 16, KdfParams())
            raise InvalidPassword("The user name or password is not correct.")
        return open_slot(slot, password)

    def write_slots(self, lookup_salt: str, slots: list[dict]) -> None:
        """Switch to (or refresh) format 2. The key itself never changes."""
        meta = {"format": USERS_FORMAT, "kdf": "argon2id", "lookup_salt": lookup_salt,
                "slots": sorted(slots, key=lambda s: s["user"])}  # fmt: skip
        self.data_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(meta, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    def derive(self, password: str) -> bytes:
        meta = self.meta()
        if meta.get("format") == USERS_FORMAT:
            raise UsernameRequired("Enter your user name.")
        params = KdfParams(
            time_cost=meta["time_cost"],
            memory_cost_kib=meta["memory_cost_kib"],
            parallelism=meta["parallelism"],
            key_len=meta["key_len"],
        )
        return derive_key(password, bytes.fromhex(meta["salt"]), params)

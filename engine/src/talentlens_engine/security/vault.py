"""Master-password vault: derives the SQLCipher key with Argon2id.

`vault.json` holds only the salt and KDF parameters (no secret). Whether a password is
right is decided by SQLCipher itself: a wrong key cannot read the database header.
Optionally the derived key is kept in the OS keychain ("remember on this device").
"""

from __future__ import annotations

import json
import os
import secrets as pysecrets
from dataclasses import dataclass
from pathlib import Path

from argon2.low_level import Type, hash_secret_raw

from ..errors import VaultAlreadyInitialized, VaultNotInitialized, WeakPassword

VAULT_FILE = "vault.json"
VAULT_FORMAT = 1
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

    def derive(self, password: str) -> bytes:
        if not self.initialized:
            raise VaultNotInitialized("Create a master password first.")
        meta = json.loads(self.path.read_text(encoding="utf-8"))
        params = KdfParams(
            time_cost=meta["time_cost"],
            memory_cost_kib=meta["memory_cost_kib"],
            parallelism=meta["parallelism"],
            key_len=meta["key_len"],
        )
        return derive_key(password, bytes.fromhex(meta["salt"]), params)

"""OS keychain access (Windows Credential Manager, macOS Keychain, Secret Service).

Secrets never touch the database, logs or plain files. In development and tests a
process-local in-memory store is used instead: it is lost on exit, by design.
"""

from __future__ import annotations

import threading
from typing import Protocol

from ..errors import SecretStoreUnavailable

SERVICE = "TalentLens"

# Well-known secret names.
ANTHROPIC_API_KEY = "llm.anthropic.api_key"
DB_KEY = "vault.db_key"


class SecretStore(Protocol):
    def get(self, name: str) -> str | None: ...
    def set(self, name: str, value: str) -> None: ...
    def delete(self, name: str) -> None: ...


class MemorySecretStore:
    def __init__(self) -> None:
        self._data: dict[str, str] = {}
        self._lock = threading.Lock()

    def get(self, name: str) -> str | None:
        with self._lock:
            return self._data.get(name)

    def set(self, name: str, value: str) -> None:
        with self._lock:
            self._data[name] = value

    def delete(self, name: str) -> None:
        with self._lock:
            self._data.pop(name, None)


class KeyringSecretStore:
    """Thin wrapper over `keyring` that turns backend failures into one clear error."""

    def __init__(self) -> None:
        import keyring
        from keyring.backends.fail import Keyring as FailKeyring

        self._keyring = keyring
        if isinstance(keyring.get_keyring(), FailKeyring):
            raise SecretStoreUnavailable(
                "No operating-system keychain is available on this machine."
            )

    def get(self, name: str) -> str | None:
        try:
            return self._keyring.get_password(SERVICE, name)
        except Exception as exc:  # backend-specific errors
            raise SecretStoreUnavailable(f"Keychain read failed: {type(exc).__name__}") from exc

    def set(self, name: str, value: str) -> None:
        try:
            self._keyring.set_password(SERVICE, name, value)
        except Exception as exc:
            raise SecretStoreUnavailable(f"Keychain write failed: {type(exc).__name__}") from exc

    def delete(self, name: str) -> None:
        try:
            self._keyring.delete_password(SERVICE, name)
        except self._keyring.errors.PasswordDeleteError:
            pass
        except Exception as exc:
            raise SecretStoreUnavailable(f"Keychain delete failed: {type(exc).__name__}") from exc


class UnavailableSecretStore:
    """Used when the OS has no keychain: the vault still works with the password,
    but nothing can be remembered and no API key can be stored (clear 503 errors)."""

    def __init__(self, reason: str) -> None:
        self.reason = reason

    def get(self, name: str) -> str | None:
        return None

    def set(self, name: str, value: str) -> None:
        raise SecretStoreUnavailable(self.reason)

    def delete(self, name: str) -> None:
        return None


def make_secret_store(kind: str) -> SecretStore:
    if kind == "memory":
        return MemorySecretStore()
    try:
        return KeyringSecretStore()
    except SecretStoreUnavailable as exc:
        return UnavailableSecretStore(exc.message)

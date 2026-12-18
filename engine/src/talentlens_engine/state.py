"""Process-wide engine state: vault, database, secrets, prompts, AI service."""

from __future__ import annotations

import math
import os
import shutil
import threading
import time
from pathlib import Path

from . import audit, backup, users
from .config import Handshake
from .db.database import DB_FILE, Database
from .errors import (
    DemoMode,
    InvalidPassword,
    LLMNotConfigured,
    SecretStoreUnavailable,
    TooManyAttempts,
    VaultLocked,
    VaultNotInitialized,
)
from .extraction.extractor import PROMPT_NAME, PROMPT_VERSION, Extractor
from .library.queue import ProcessingQueue
from .llm.provider import LLMProvider
from .llm.service import LLMService
from .privacy.maintenance import Maintenance
from .prompts import PromptLibrary, find_prompts_dir
from .search.embeddings import EmbeddingWorker, ModelManager
from .search.engine import SearchContext
from .search.index import rebuild_if_stale
from .search.vectors import VectorIndex
from .security import secrets as sk
from .security.secrets import SecretStore, UnavailableSecretStore, make_secret_store
from .security.vault import Vault
from .settings_store import AppSettings, SettingsStore
from .sources import SourceManager
from .workflow.mail import smtp_transport


class EngineState:
    def __init__(self, handshake: Handshake, secret_store: SecretStore | None = None):
        self.handshake = handshake
        self.data_dir = handshake.data_dir
        self.secrets: SecretStore = secret_store or make_secret_store(handshake.keyring)
        self.vault = Vault(self.data_dir)
        self.prompts = PromptLibrary(find_prompts_dir(handshake.prompts_dir))
        self._db: Database | None = None
        self._lock = threading.Lock()
        self.provider_factory = self._default_provider
        self.mail_transport = smtp_transport  # replaced in tests by a local SMTP sink
        self.clock = time.monotonic
        self.failed_unlocks = 0
        self._retry_at = 0.0
        self.autostart_workers = True  # tests drive the queue synchronously
        self.queue: ProcessingQueue | None = None
        self.sources: SourceManager | None = None
        # Public model weights, not personal data: stored outside the encrypted database.
        self.models = ModelManager(self.data_dir / "models")
        self.vectors: VectorIndex | None = None
        self.embedding: EmbeddingWorker | None = None
        self.indexing = False
        # Demo Mode: a throwaway database with a random in-memory key, removed on lock.
        self.demo = False
        shutil.rmtree(self.demo_dir, ignore_errors=True)  # left over from a crash
        # User accounts (M8): the person signed in, and the key while unlocked (new users'
        # key slots wrap it). None in single-user mode.
        self.user_id: str | None = None
        self._key: bytes | None = None
        self.sync = None  # SyncService while sync is on (M8)

    # --- vault ----------------------------------------------------------------------

    @property
    def unlocked(self) -> bool:
        return self._db is not None

    @property
    def keychain_available(self) -> bool:
        return not isinstance(self.secrets, UnavailableSecretStore)

    def _check_remember(self, remember: bool) -> None:
        if remember and isinstance(self.secrets, UnavailableSecretStore):
            raise SecretStoreUnavailable(self.secrets.reason)

    def setup(self, password: str, remember: bool) -> None:
        self._check_remember(remember)
        with self._lock:
            key = self.vault.create(password)
            self._open(key, remember)
            audit.record(self.db, "vault.created")

    # Wrong passwords: the first FREE_ATTEMPTS are free, then each attempt waits twice as
    # long (2 s, 4 s ... up to 5 min). Argon2id already makes each guess slow; this stops a
    # local process from hammering the endpoint. Kept in memory: the log is encrypted and
    # cannot be written while the vault is locked.
    FREE_ATTEMPTS = 5
    MAX_BACKOFF_S = 300

    def _check_backoff(self) -> None:
        wait = self._retry_at - self.clock()
        if wait > 0:
            raise TooManyAttempts(math.ceil(wait))

    def unlock(self, password: str, remember: bool, username: str | None = None) -> None:
        multi = self.vault.initialized and self.vault.multi_user
        if multi:
            remember = False  # with accounts, every session belongs to a signed-in person
        self._check_remember(remember)
        with self._lock:
            if self._db is not None:
                return
            self._check_backoff()
            try:
                key = self.vault.open(password, username)
                self._open(key, remember)
                if multi:
                    self._sign_in(username or "")
            except InvalidPassword:
                self._note_failure()
                raise
            failed, self.failed_unlocks, self._retry_at = self.failed_unlocks, 0, 0.0
            if failed:
                audit.record(self.db, "vault.failed_unlocks", details={"count": failed})
            audit.record(self.db, "vault.unlocked", details={"method": "password"})

    def _sign_in(self, username: str) -> None:
        row = users.by_name(self._db, username)
        if row is None or not row["active"]:
            self._close()
            raise InvalidPassword("The user name or password is not correct.")
        self.signed_in(row["id"], row["username"])

    def signed_in(self, uid: str, username: str) -> None:
        self.user_id = uid
        audit.set_actor(username)

    def current_user(self) -> dict | None:
        """The signed-in account, read fresh (an Admin or sync may change the role)."""
        if self.user_id is None or self._db is None:
            return None
        row = users.get(self._db, self.user_id)
        if row is None or not row["active"]:
            self.lock()
            raise VaultLocked("This account was turned off.")
        return {k: row[k] for k in ("id", "username", "display_name", "role")}

    def _close(self) -> None:
        if self._db is not None:
            self._stop_workers()
            self._db.close()
            self._db = None
        self._key = None

    def _note_failure(self) -> None:
        self.failed_unlocks += 1
        extra = self.failed_unlocks - self.FREE_ATTEMPTS
        if extra >= 0:
            self._retry_at = self.clock() + min(2 ** (extra + 1), self.MAX_BACKOFF_S)

    def verify_backup(self, path: Path, password: str, username: str | None = None) -> dict:
        """Check a backup and its password; a wrong password counts like a failed unlock."""
        with self._lock:
            self._check_backoff()
            try:
                return backup.verify(path, password, username)
            except InvalidPassword:
                self._note_failure()
                raise

    def restore(self, path: Path, password: str, username: str | None = None) -> Path:
        """Replace the data with a backup. The password is the one in use when the backup
        was made; it becomes the master password. The current data is kept aside first."""
        self.refuse_in_demo("Restoring a backup")
        with self._lock:
            self._check_backoff()
            try:
                staging, key = backup.stage_restore(path, password, self.data_dir, username)
            except InvalidPassword:
                self._note_failure()
                raise
            if self._db is not None:
                self._stop_workers()
                audit.record(self._db, "backup.restore_started", details={"file": path.name})
                self._db.close()
                self._db = None
            kept = backup.swap_in(staging, self.data_dir)
            self.secrets.delete(sk.DB_KEY)  # the remembered key belongs to the old data
            self.failed_unlocks, self._retry_at = 0, 0.0
            self.user_id = None
            audit.set_actor(None)
            self._open(key, remember=False)
            if self.vault.multi_user:
                self._sign_in(username or "")
        audit.record(self.db, "backup.restored",
                     details={"file": path.name, "previous_data": kept.name})  # fmt: skip
        return kept

    def try_auto_unlock(self) -> bool:
        """Unlock with a key remembered in the OS keychain, if any."""
        if not self.vault.initialized or self.vault.multi_user:
            return False
        stored = self.secrets.get(sk.DB_KEY)
        if not stored:
            return False
        with self._lock:
            try:
                self._open(bytes.fromhex(stored), remember=True)
            except Exception:
                self.secrets.delete(sk.DB_KEY)  # stale key, e.g. after a password reset
                return False
        audit.record(self.db, "vault.unlocked", details={"method": "keychain"})
        return True

    def lock(self, forget_device: bool = False) -> None:
        with self._lock:
            if self._db is not None:
                self._stop_workers()
                if not self.demo:
                    audit.record(self._db, "vault.locked")
                self._db.close()
                self._db = None
            self._key, self.user_id = None, None
            audit.set_actor(None)
            if self.demo:
                self.demo = False
                shutil.rmtree(self.demo_dir, ignore_errors=True)
            if forget_device:
                self.secrets.delete(sk.DB_KEY)

    # --- demo mode --------------------------------------------------------------------

    @property
    def demo_dir(self) -> Path:
        return self.data_dir / "demo"

    def start_demo(self, language: str = "en") -> dict:
        """Open a fresh synthetic workspace. Only from the lock screen, so real data is never
        open at the same time; local-only is on so the demo spends nothing by default."""
        from .demo.seed import seed

        with self._lock:
            if self._db is not None:
                raise DemoMode("Lock TalentLens before opening the demo.")
            shutil.rmtree(self.demo_dir, ignore_errors=True)
            self.demo_dir.mkdir(parents=True)
            db = Database(self.demo_dir / DB_FILE, os.urandom(32))
            try:
                db.migrate()
                counts = seed(db)
                store = SettingsStore(db)
                store.save(
                    store.load().model_copy(
                        update={"local_only": True, "backup_auto": False, "language": language}
                    )
                )
            except Exception:
                db.close()
                shutil.rmtree(self.demo_dir, ignore_errors=True)
                raise
            self._db, self.demo = db, True
            self.user_id = None
            self._start_workers()
            return counts

    def refuse_in_demo(self, what: str) -> None:
        if self.demo:
            raise DemoMode(f"{what} is turned off in the demo.")

    def _open(self, key: bytes, remember: bool) -> None:
        db = Database(self.data_dir / DB_FILE, key)
        db.migrate()
        audit.seal_legacy(db)
        self._db, self._key = db, key
        users.write_vault(db, self.vault)  # slots changed by sync while this machine was off
        self._start_workers()
        if remember:
            self.secrets.set(sk.DB_KEY, key.hex())
        else:
            self.secrets.delete(sk.DB_KEY)

    def _start_workers(self) -> None:
        settings = self.settings()
        # A card still "running" from an earlier session was interrupted (app closed).
        self.db.execute(
            "UPDATE candidate_cards SET status = 'failed', error_code = 'interrupted',"
            " error_message = 'Generation was interrupted. Try again.' WHERE status = 'running'"
        )
        self.vectors = VectorIndex(self.db)
        self.embedding = EmbeddingWorker(self.db, self.models.embedder, vectors=self.vectors)
        if self.autostart_workers:
            threading.Thread(target=self._prepare_search, name="search-index", daemon=True).start()
            threading.Thread(target=_warm_ai_sdk, name="warm-sdk", daemon=True).start()
        else:
            rebuild_if_stale(self.db)
        self.queue = ProcessingQueue(
            self.db,
            self.extractor,
            tesseract=settings.tesseract_path,
            workers=settings.queue_workers,
        )
        self.sources = SourceManager(self.db, self.secrets, on_added=self.queue.wake)
        self.maintenance = Maintenance(
            self.db, self.settings, data_dir=None if self.demo else self.data_dir
        )
        if self.autostart_workers:
            self.queue.start()
            self.sources.start()
            self.maintenance.start()
        if settings.sync_enabled and settings.sync_folder and not self.demo:
            self._start_sync(settings)

    def _start_sync(self, settings: AppSettings) -> None:
        from .sync.service import SyncService

        self.sync = SyncService(
            self.db,
            self.key,
            Path(settings.sync_folder),
            self.vault.path,
            settings.sync_interval_s,
            on_users=lambda: users.write_vault(self.db, self.vault),
            on_candidates=self._synced_candidates,
        )
        if self.autostart_workers:
            self.sync.start()

    def _synced_candidates(self, ids: set[str]) -> None:
        """Profiles changed by another machine: re-read vectors, embed new versions."""
        if self.vectors:
            self.vectors.invalidate()
        if self.embedding:
            self.embedding.wake()

    def join_workspace(self, folder: Path, password: str, username: str | None) -> None:
        """Set up this computer from a sync folder (new installation only)."""
        from .sync import engine as se

        with self._lock:
            if self.vault.initialized:
                raise se.SyncError("This computer already has TalentLens data.")
            self._check_backoff()
            try:
                key = se.join(se.Folder(folder), self.data_dir, password, username)
            except InvalidPassword:
                self._note_failure()
                raise
            self._open(key, remember=False)
            if self.vault.multi_user:
                self._sign_in(username or "")
            store = SettingsStore(self.db)
            store.save(store.load().model_copy(
                update={"sync_enabled": True, "sync_folder": str(folder)}))  # fmt: skip
            self._start_sync(self.settings())
        audit.record(self.db, "sync.joined", details={"folder": str(folder)})

    def _prepare_search(self) -> None:
        """After unlock: bring the index up to date (taxonomy or format changes), then
        start embedding profiles if the model is installed."""
        db, embedding = self._db, self.embedding
        if db is None or embedding is None:
            return
        self.indexing = True
        try:
            rebuild_if_stale(db)
        except Exception:
            pass  # a locked vault mid-rebuild; the next unlock retries
        finally:
            self.indexing = False
        if self._db is db:
            embedding.start()

    def search_context(self) -> SearchContext:
        return SearchContext(
            db=self.db,
            blind=self.settings().blind_mode,
            embedder=self.models.embedder(),
            vectors=self.vectors,
        )

    def _stop_workers(self) -> None:
        if self.sync:
            self.sync.stop()
        self.sync = None
        if self.embedding:
            self.embedding.stop()
        self.embedding = None
        if self.vectors:
            self.vectors.invalidate()
        self.vectors = None
        if self.sources:
            self.sources.stop()
        if getattr(self, "maintenance", None):
            self.maintenance.stop()
        self.maintenance = None
        if self.queue:
            self.queue.stop()
        self.queue = self.sources = None

    def extractor(self) -> Extractor:
        return Extractor(self.llm(), self.prompts.get(PROMPT_NAME, PROMPT_VERSION))

    @property
    def key(self) -> bytes:
        _ = self.db
        if self._key is None:
            raise VaultLocked("Unlock TalentLens with the master password.")
        return self._key

    def require_unlocked(self) -> None:
        _ = self.db

    @property
    def db(self) -> Database:
        if self._db is None:
            if not self.vault.initialized:
                raise VaultNotInitialized("Create a master password first.")
            raise VaultLocked("Unlock TalentLens with the master password.")
        return self._db

    # --- settings & AI --------------------------------------------------------------

    def settings(self) -> AppSettings:
        return SettingsStore(self.db).load()

    def _default_provider(self) -> LLMProvider:
        key = self.secrets.get(sk.ANTHROPIC_API_KEY)
        if not key:
            raise LLMNotConfigured("Add an Anthropic API key in Settings.")
        # Imported on first use: the SDK is ~1 s of the engine's start-up (M7 perf, ADR-052).
        from .llm.anthropic_provider import AnthropicProvider

        return AnthropicProvider(key, refusal_fallback=self.settings().llm.refusal_fallback)

    def llm(self) -> LLMService:
        return LLMService(self.db, self.settings, lambda: self.provider_factory())


def _warm_ai_sdk() -> None:
    """Load the AI SDK in the background after unlock so start-up stays fast and the first
    AI call does not pay the import."""
    try:
        from .llm import anthropic_provider  # noqa: F401
    except Exception:
        pass

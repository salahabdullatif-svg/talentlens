"""Process-wide engine state: vault, database, secrets, prompts, AI service."""

from __future__ import annotations

import math
import threading
import time

from . import audit
from .config import Handshake
from .db.database import DB_FILE, Database
from .errors import (
    InvalidPassword,
    LLMNotConfigured,
    SecretStoreUnavailable,
    TooManyAttempts,
    VaultLocked,
    VaultNotInitialized,
)
from .extraction.extractor import PROMPT_NAME, PROMPT_VERSION, Extractor
from .library.queue import ProcessingQueue
from .llm.anthropic_provider import AnthropicProvider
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

    def unlock(self, password: str, remember: bool) -> None:
        self._check_remember(remember)
        with self._lock:
            if self._db is not None:
                return
            self._check_backoff()
            key = self.vault.derive(password)
            try:
                self._open(key, remember)
            except InvalidPassword:
                self.failed_unlocks += 1
                extra = self.failed_unlocks - self.FREE_ATTEMPTS
                if extra >= 0:
                    self._retry_at = self.clock() + min(2 ** (extra + 1), self.MAX_BACKOFF_S)
                raise
            failed, self.failed_unlocks, self._retry_at = self.failed_unlocks, 0, 0.0
            if failed:
                audit.record(self.db, "vault.failed_unlocks", details={"count": failed})
            audit.record(self.db, "vault.unlocked", details={"method": "password"})

    def try_auto_unlock(self) -> bool:
        """Unlock with a key remembered in the OS keychain, if any."""
        if not self.vault.initialized:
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
                audit.record(self._db, "vault.locked")
                self._db.close()
                self._db = None
            if forget_device:
                self.secrets.delete(sk.DB_KEY)

    def _open(self, key: bytes, remember: bool) -> None:
        db = Database(self.data_dir / DB_FILE, key)
        db.migrate()
        audit.seal_legacy(db)
        self._db = db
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
        else:
            rebuild_if_stale(self.db)
        self.queue = ProcessingQueue(
            self.db,
            self.extractor,
            tesseract=settings.tesseract_path,
            workers=settings.queue_workers,
        )
        self.sources = SourceManager(self.db, self.secrets, on_added=self.queue.wake)
        self.maintenance = Maintenance(self.db, self.settings)
        if self.autostart_workers:
            self.queue.start()
            self.sources.start()
            self.maintenance.start()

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
        return AnthropicProvider(key, refusal_fallback=self.settings().llm.refusal_fallback)

    def llm(self) -> LLMService:
        return LLMService(self.db, self.settings, lambda: self.provider_factory())

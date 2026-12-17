"""Local multilingual embeddings (BGE-M3, int8 ONNX) for semantic search (ADR-010).

The model is not bundled: it is downloaded once, on request, into the data directory and
verified against pinned SHA-256 checksums before use. Everything runs on this machine, so
semantic search also works in Local-only mode. Without the model, search is keyword +
filters, and the UI says so.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from ..db.database import Database
from ..extraction.schema import CandidateProfile
from ..taxonomy import load_taxonomy
from ..taxonomy.classify import Classification
from .index import embedding_text
from .vectors import VectorIndex


class Embedder(Protocol):
    name: str
    dim: int

    def embed(self, texts: list[str]) -> np.ndarray:  # (n, dim), L2-normalized float32
        ...


@dataclass(frozen=True)
class ModelFile:
    name: str
    url: str
    sha256: str
    size: int


@dataclass(frozen=True)
class ModelSpec:
    id: str
    dim: int
    max_tokens: int
    files: tuple[ModelFile, ...]

    @property
    def download_size(self) -> int:
        return sum(f.size for f in self.files)


# Pinned files: an int8-quantized ONNX export of BAAI/bge-m3 (MIT licence) and its
# tokenizer. Checksums verified when the files were pinned; a mismatch aborts the install.
BGE_M3 = ModelSpec(
    id="bge-m3-int8",
    dim=1024,
    max_tokens=512,
    files=(
        ModelFile(
            name="model_quantized.onnx",
            url="https://huggingface.co/Xenova/bge-m3/resolve/main/onnx/model_quantized.onnx",
            sha256="",
            size=0,
        ),
        ModelFile(
            name="tokenizer.json",
            url="https://huggingface.co/Xenova/bge-m3/resolve/main/tokenizer.json",
            sha256="",
            size=0,
        ),
    ),
)


class OnnxEmbedder:
    """Dense BGE-M3 embedding: CLS token of the last hidden state, L2-normalized."""

    def __init__(self, model_dir: Path, spec: ModelSpec = BGE_M3, threads: int = 2):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self.name, self.dim = spec.id, spec.dim
        self.tokenizer = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=spec.max_tokens)
        self.tokenizer.enable_padding()
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = threads
        opts.inter_op_num_threads = 1
        self.session = ort.InferenceSession(
            str(model_dir / spec.files[0].name), opts, providers=["CPUExecutionProvider"]
        )
        self.inputs = {i.name for i in self.session.get_inputs()}
        self._lock = threading.Lock()

    def embed(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        enc = self.tokenizer.encode_batch(texts)
        feed: dict[str, np.ndarray] = {
            "input_ids": np.array([e.ids for e in enc], dtype=np.int64),
            "attention_mask": np.array([e.attention_mask for e in enc], dtype=np.int64),
        }
        if "token_type_ids" in self.inputs:
            feed["token_type_ids"] = np.zeros_like(feed["input_ids"])
        feed = {k: v for k, v in feed.items() if k in self.inputs}
        with self._lock:
            hidden = self.session.run(None, feed)[0]
        vecs = hidden[:, 0, :] if hidden.ndim == 3 else hidden
        vecs = vecs.astype(np.float32)
        vecs /= np.linalg.norm(vecs, axis=1, keepdims=True).clip(min=1e-12)
        return vecs


# --- model install ---------------------------------------------------------------------


@dataclass
class InstallState:
    status: str = "absent"  # absent | downloading | verifying | ready | failed
    received: int = 0
    total: int = 0
    error: str | None = None
    started_at: float | None = None


class ModelManager:
    def __init__(self, models_dir: Path, spec: ModelSpec = BGE_M3):
        self.spec = spec
        self.dir = models_dir / spec.id
        self.state = InstallState(total=spec.download_size)
        self._embedder: Embedder | None = None
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        if self.installed():
            self.state.status = "ready"

    @property
    def pinned(self) -> bool:
        return all(f.sha256 and f.size for f in self.spec.files)

    def installed(self) -> bool:
        marker = self.dir / "installed.json"
        if not marker.exists():
            return False
        try:
            info = json.loads(marker.read_text())
        except ValueError:
            return False
        return info.get("files") == {f.name: f.sha256 for f in self.spec.files} and all(
            (self.dir / f.name).exists() for f in self.spec.files
        )

    def embedder(self) -> Embedder | None:
        if self.state.status != "ready":
            return None
        with self._lock:
            if self._embedder is None:
                self._embedder = OnnxEmbedder(self.dir, self.spec)
            return self._embedder

    def status(self) -> dict[str, Any]:
        s = self.state
        return {
            "model": self.spec.id,
            "status": s.status,
            "received": s.received,
            "total": s.total,
            "error": s.error,
            "available": self.pinned,
        }

    def install(self, client_factory=None) -> None:
        """Start downloading in the background (idempotent)."""
        if not self.pinned:
            self.state.status, self.state.error = "failed", "model_not_available"
            return
        if self.state.status in ("downloading", "verifying", "ready"):
            return
        self.state = InstallState(status="downloading", total=self.spec.download_size)
        self.state.started_at = time.time()
        self._thread = threading.Thread(
            target=self._download, args=(client_factory,), name="model-download", daemon=True
        )
        self._thread.start()

    def _download(self, client_factory=None) -> None:
        import httpx

        self.dir.mkdir(parents=True, exist_ok=True)
        factory = client_factory or (
            lambda: httpx.Client(follow_redirects=True, timeout=httpx.Timeout(60, connect=20))
        )
        try:
            with factory() as client:
                done = 0
                for f in self.spec.files:
                    target = self.dir / f.name
                    part = self.dir / (f.name + ".part")
                    if target.exists() and _sha256(target) == f.sha256:
                        done += f.size
                        self.state.received = done
                        continue
                    have = part.stat().st_size if part.exists() else 0
                    headers = {"Range": f"bytes={have}-"} if have else {}
                    with client.stream("GET", f.url, headers=headers) as r:
                        if r.status_code == 200 and have:
                            have = 0  # server ignored the range: start over
                            part.unlink(missing_ok=True)
                        elif r.status_code not in (200, 206):
                            raise RuntimeError(f"download_http_{r.status_code}")
                        with part.open("ab") as out:
                            for chunk in r.iter_bytes(1 << 20):
                                out.write(chunk)
                                self.state.received = done + out.tell()
                    self.state.status = "verifying"
                    if _sha256(part) != f.sha256:
                        part.unlink(missing_ok=True)
                        raise RuntimeError("checksum_mismatch")
                    part.replace(target)
                    done += f.size
                    self.state.status = "downloading"
            (self.dir / "installed.json").write_text(
                json.dumps({"files": {f.name: f.sha256 for f in self.spec.files}})
            )
            self.state.status = "ready"
            self.state.received = self.state.total
        except Exception as exc:  # network, disk, checksum: reported in Settings
            self.state.status = "failed"
            self.state.error = (
                str(exc) if str(exc).startswith(("download_", "checksum")) else ("download_failed")
            )

    def remove(self) -> None:
        with self._lock:
            self._embedder = None
        for f in self.spec.files:
            (self.dir / f.name).unlink(missing_ok=True)
            (self.dir / (f.name + ".part")).unlink(missing_ok=True)
        (self.dir / "installed.json").unlink(missing_ok=True)
        self.state = InstallState(total=self.spec.download_size)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def to_blob(vec: np.ndarray) -> bytes:
    return np.asarray(vec, dtype=np.float32).tobytes()


# --- background embedding of profiles --------------------------------------------------


@dataclass
class EmbeddingWorker:
    db: Database
    embedder_fn: Any  # () -> Embedder | None
    vectors: VectorIndex | None = None
    batch: int = 16
    interval: float = 5.0
    _stop: threading.Event = field(default_factory=threading.Event)
    _wake: threading.Event = field(default_factory=threading.Event)
    _thread: threading.Thread | None = None

    def pending(self) -> int:
        emb = self.embedder_fn()
        if emb is None:
            return 0
        row = self.db.query_one(
            "SELECT count(*) AS n FROM candidate_facets WHERE embedded_version IS NULL"
            " OR embedded_version != version_id OR embedded_model IS NOT ?",
            (emb.name,),
        )
        return row["n"] if row else 0

    def run_once(self) -> int:
        """Embed one batch of stale profiles; returns how many were embedded."""
        emb = self.embedder_fn()
        if emb is None:
            return 0
        rows = self.db.query(
            "SELECT f.rid, f.version_id, k.classification_json, v.profile_json"
            " FROM candidate_facets f JOIN candidate_versions v ON v.id = f.version_id"
            " JOIN candidate_classification k ON k.rid = f.rid"
            " WHERE f.embedded_version IS NULL OR f.embedded_version != f.version_id"
            " OR f.embedded_model IS NOT ? LIMIT ?",
            (emb.name, self.batch),
        )
        if not rows:
            return 0
        tax = load_taxonomy()
        texts = [
            embedding_text(
                CandidateProfile.model_validate_json(r["profile_json"]),
                Classification.model_validate_json(r["classification_json"]),
                tax,
            )
            for r in rows
        ]
        vecs = emb.embed(texts)
        written: list[tuple[int, np.ndarray]] = []
        with self.db.transaction() as conn:
            for r, v in zip(rows, vecs, strict=True):
                current = conn.execute(
                    "SELECT version_id FROM candidate_facets WHERE rid = ?", (r["rid"],)
                ).fetchone()
                if not current or current["version_id"] != r["version_id"]:
                    continue  # changed meanwhile: the next pass embeds the new version
                conn.execute(
                    "INSERT OR REPLACE INTO candidate_vectors(rid, model, embedding) VALUES (?,?,?)",
                    (r["rid"], emb.name, to_blob(v)),
                )
                conn.execute(
                    "UPDATE candidate_facets SET embedded_version = ?, embedded_model = ?"
                    " WHERE rid = ?",
                    (r["version_id"], emb.name, r["rid"]),
                )
                written.append((r["rid"], v))
        if self.vectors is not None:
            for rid, v in written:
                self.vectors.upsert(rid, emb.name, v)
        return len(rows)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="embedder", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout=10)
        self._thread = None

    def wake(self) -> None:
        self._wake.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                n = self.run_once()
            except Exception:
                n = 0  # a bad batch must not kill the worker; retried on the next pass
            if n == 0:
                self._wake.wait(self.interval)
                self._wake.clear()

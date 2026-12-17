"""Vector store for semantic search.

Float32 embeddings live in the encrypted database (`candidate_vectors`). For speed, an
in-memory index keeps only a 1-bit sign code per dimension (128 bytes per profile, ~6 MB
for 50,000 profiles): Hamming distance on those codes shortlists the nearest profiles, and
the shortlist is rescored exactly with the float vectors (cosine, via sqlite-vec). Small
filtered sets are scored exactly without the shortlist step.

Measured on 50,000 profiles (ADR-024): sqlite-vec vec0 brute-force KNN 124 ms (binary) /
776 ms (float32); this index ~30 ms including rescoring.
"""

from __future__ import annotations

import json
import threading

import numpy as np

from ..db.database import Database

SHORTLIST = 1000
EXACT_MAX = 2000  # pools up to this size skip the binary shortlist


def _code(vec: np.ndarray) -> np.ndarray:
    return np.packbits(vec > 0, axis=-1)


class VectorIndex:
    def __init__(self, db: Database):
        self.db = db
        self._lock = threading.Lock()
        self._codes: dict[int, np.ndarray] = {}
        self._loaded_model: str | None = None
        self._matrix: tuple[np.ndarray, np.ndarray] | None = None  # (rids, codes)

    def _ensure(self, model: str) -> None:
        if self._loaded_model == model:
            return
        rows = self.db.query(
            "SELECT rid, embedding FROM candidate_vectors WHERE model = ?", (model,)
        )
        self._codes = {
            r["rid"]: _code(np.frombuffer(r["embedding"], dtype=np.float32)) for r in rows
        }
        self._loaded_model, self._matrix = model, None

    def upsert(self, rid: int, model: str, vec: np.ndarray) -> None:
        with self._lock:
            if self._loaded_model == model:
                self._codes[rid] = _code(vec)
                self._matrix = None

    def remove(self, rid: int) -> None:
        with self._lock:
            if self._codes.pop(rid, None) is not None:
                self._matrix = None

    def invalidate(self) -> None:
        with self._lock:
            self._codes, self._loaded_model, self._matrix = {}, None, None

    def count(self, model: str) -> int:
        with self._lock:
            self._ensure(model)
            return len(self._codes)

    def _arrays(self) -> tuple[np.ndarray, np.ndarray]:
        if self._matrix is None:
            rids = np.fromiter(self._codes.keys(), dtype=np.int64, count=len(self._codes))
            codes = (
                np.stack(list(self._codes.values()))
                if self._codes
                else np.zeros((0, 0), dtype=np.uint8)
            )
            self._matrix = (rids, codes)
        return self._matrix

    def nearest(
        self, model: str, query: np.ndarray, pool: list[int] | None, k: int
    ) -> list[tuple[int, float]]:
        """(rid, cosine similarity), best first. `pool` restricts the candidates."""
        q = np.asarray(query, dtype=np.float32)
        if pool is not None and len(pool) <= EXACT_MAX:
            return self._exact(model, q, pool)[:k] if pool else []
        with self._lock:
            self._ensure(model)
            rids, codes = self._arrays()
        if len(rids) == 0:
            return []
        if pool is not None:
            mask = np.isin(rids, np.asarray(pool, dtype=np.int64))
            rids, codes = rids[mask], codes[mask]
        dist = np.bitwise_count(np.bitwise_xor(codes, _code(q))).sum(axis=1, dtype=np.int32)
        n = min(max(SHORTLIST, k), len(rids))
        short = rids[np.argpartition(dist, n - 1)[:n]] if n < len(rids) else rids
        return self._exact(model, q, short.tolist())[:k]

    def _exact(self, model: str, q: np.ndarray, rids: list[int]) -> list[tuple[int, float]]:
        rows = self.db.query(
            "SELECT rid, 1.0 - vec_distance_cosine(embedding, ?) AS s FROM candidate_vectors"
            " WHERE model = ? AND rid IN (SELECT value FROM json_each(?)) ORDER BY s DESC",
            (q.tobytes(), model, json.dumps(rids)),
        )
        return [(r["rid"], float(r["s"])) for r in rows]

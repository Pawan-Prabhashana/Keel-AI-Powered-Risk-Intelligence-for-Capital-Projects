"""Finds past findings that resemble a situation, and how people ruled on them.

Two rankings are merged with reciprocal rank fusion: BM25 for exact terms such
as port and supplier names, and small static sentence embeddings for meaning
("dock workers walked out" should find a strike). The embedding model is 4 MB,
ships with the repository and runs on CPU in well under a millisecond per text.
"""

import math
import re
import threading
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from repositories._base import BaseRepo

EMBEDDINGS = Path(__file__).resolve().parent.parent / "ml" / "artifacts" / "embeddings"
RRF_K = 60
# A match must share words or reach this cosine similarity to be returned.
MIN_SIMILARITY = 0.35
STOPWORDS = frozenset(
    "a an and are as at be by for from has have in is it its no not of on or same so still that "
    "the there this to was were will with than then they we what when which any did do does how "
    "before happened ever".split())


@lru_cache(maxsize=1)
def _encoder():
    from model2vec import StaticModel
    return StaticModel.from_pretrained(str(EMBEDDINGS))


def _tokens(text: str) -> List[str]:
    return [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in STOPWORDS]


def _embed(texts: List[str]) -> np.ndarray:
    vectors = _encoder().encode(texts).astype(np.float32)
    return vectors / np.clip(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-9, None)


class PrecedentIndex(BaseRepo):
    """In-memory hybrid index over finding_history, rebuilt when it changes."""

    _cache: Dict[str, Tuple[Tuple, Dict[str, Any]]] = {}
    _lock = threading.Lock()

    def _index(self) -> Dict[str, Any]:
        stamp = tuple(self._fetch_one(
            "SELECT (SELECT COALESCE(MAX(id), 0) FROM finding_history) AS f,"
            " (SELECT COALESCE(MAX(id), 0) FROM human_feedback) AS h").values())
        key = str(self.connection_string)
        with self._lock:
            cached = self._cache.get(key)
            if cached and cached[0] == stamp:
                return cached[1]

        rows = self._fetch_all(
            """
            SELECT f.id AS finding_id, f.shipment_id, f.risk_domain, f.severity, f.confidence,
                   f.is_material, f.status, f.verdict_text, f.created_at,
                   s.equipment, v.name AS supplier, h.decision AS human_decision,
                   h.reviewer_note AS human_note
              FROM finding_history f
              LEFT JOIN shipment s ON s.id = f.shipment_id
              LEFT JOIN supplier v ON v.id = s.supplier_id
              LEFT JOIN human_feedback h ON h.id = (
                       SELECT MAX(id) FROM human_feedback WHERE finding_id = f.id)
             WHERE f.verdict_text IS NOT NULL
             ORDER BY f.id
            """
        )
        texts = [
            " ".join(filter(None, (
                r["risk_domain"], r["supplier"], r["equipment"], r["verdict_text"],
                r["human_note"])))
            for r in rows
        ]
        counts = [Counter(_tokens(t)) for t in texts]
        index = {
            "rows": rows,
            "counts": counts,
            "lengths": np.array([sum(c.values()) for c in counts], dtype=float),
            "document_frequency": Counter(term for c in counts for term in c),
            "vectors": _embed(texts) if texts else np.zeros((0, 1), np.float32),
        }
        with self._lock:
            self._cache[key] = (stamp, index)
        return index

    @staticmethod
    def _bm25(index: Dict[str, Any], query: List[str], k1: float = 1.4, b: float = 0.7):
        n = len(index["rows"])
        average = max(float(index["lengths"].mean()), 1.0)
        scores = np.zeros(n)
        for term in set(query):
            df = index["document_frequency"].get(term, 0)
            if not df:
                continue
            idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
            tf = np.array([c.get(term, 0) for c in index["counts"]], dtype=float)
            scores += idf * tf * (k1 + 1) / (
                tf + k1 * (1 - b + b * index["lengths"] / average))
        return scores

    def search(self, query: str, limit: int = 5, risk_domain: Optional[str] = None,
               exclude_shipment: Optional[str] = None) -> List[Dict[str, Any]]:
        """Best matches, at most one per shipment and domain."""
        index = self._index()
        rows = index["rows"]
        if not rows:
            return []
        lexical = self._bm25(index, _tokens(query))
        semantic = index["vectors"] @ _embed([query])[0]

        def ranks(scores: np.ndarray) -> np.ndarray:
            position = np.empty(len(scores))
            position[np.argsort(-scores, kind="stable")] = np.arange(len(scores))
            return position

        fused = 1 / (RRF_K + ranks(semantic)) + np.where(
            lexical > 0, 1 / (RRF_K + ranks(lexical)), 0)

        out, seen = [], set()
        for i in np.argsort(-fused, kind="stable"):
            row = rows[i]
            key = (row["shipment_id"], row["risk_domain"])
            if (key in seen or row["shipment_id"] == exclude_shipment
                    or (risk_domain and row["risk_domain"] != risk_domain)
                    or (lexical[i] == 0 and semantic[i] < MIN_SIMILARITY)):
                continue
            seen.add(key)
            out.append({**row, "similarity": round(float(semantic[i]), 3)})
            if len(out) == limit:
                break
        return out

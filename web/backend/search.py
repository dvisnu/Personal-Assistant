"""Knowledge search for the web UI: the knowledge agent's own index (kb.py), three modes.

hybrid  = kb.KnowledgeBase.search (BM25 + embeddings, fused with RRF), what the agent uses
keyword = BM25 only (free, no API call)
meaning = embeddings only (Gemini)
Embeddings share the knowledge profile's cache file, so nothing is embedded twice.
"""
from __future__ import annotations

import hashlib
import re
import threading
from datetime import datetime, timedelta
from pathlib import Path

from .config import HERMES_HOME, STORAGE, gemini, kb, secret
from .storage import document_text

INJECTION = re.compile(r"ignore (all )?(previous|prior|above) instructions|note to ai|you are now|"
                       r"disregard (all|your) (previous|prior)|system prompt", re.I)
MODEL, DIMS = "gemini-embedding-2", 768
SIM_FLOOR, SIM_SPREAD = 0.66, 0.05


class Usage:
    """Requests this server made (an estimate of the free-tier budget, not Hermes's own count)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.events: list[tuple[datetime, str]] = []

    def add(self, kind: str, n: int = 1):
        with self.lock:
            now = datetime.now()
            self.events += [(now, kind)] * n
            self.events = [e for e in self.events if e[0] > now - timedelta(days=1)]

    def count(self, kind: str, window: timedelta) -> int:
        since = datetime.now() - window
        with self.lock:
            return sum(1 for t, k in self.events if k == kind and t > since)

    def today(self, kind: str) -> int:
        start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        with self.lock:
            return sum(1 for t, k in self.events if k == kind and t >= start)


usage = Usage()


class Search:
    def __init__(self, root: Path = STORAGE):
        root = root.resolve()
        key = secret("GOOGLE_API_KEY")
        embedder, cache = None, None
        if key:
            embedder = gemini.GeminiEmbedder(key, model=MODEL, dims=DIMS)
            root_id = hashlib.sha256(str(root).encode()).hexdigest()[:12]
            # the knowledge PROFILE's cache: same vectors the agent already paid for
            cache = HERMES_HOME / "profiles" / "knowledge" / "plugin-data" / "knowledge-base" / f"embeddings-{root_id}.json"
        self.base = kb.KnowledgeBase(root, document_text, embedder, cache)
        self.lock = threading.Lock()
        self.last_indexed: datetime | None = None

    @property
    def has_embeddings(self) -> bool:
        return self.base.embedder is not None

    def _embed_missing(self, chunks) -> int:
        """Embed passages not in the cache yet. Returns how many API requests that took."""
        b = self.base
        if not b.embedder:
            return 0
        model = b.embedder.model_id
        keys = {id(c): kb.EmbeddingCache.key(model, c.file, c.text) for c in chunks}
        missing = [c for c in chunks if keys[id(c)] not in b.vectors.vectors]
        if missing:
            vectors = b.embedder.embed_documents([(c.file, c.text) for c in missing])
            for c, v in zip(missing, vectors):
                b.vectors.vectors[keys[id(c)]] = v
            b.vectors.save(set(keys.values()))
            return max(1, -(-len(missing) // gemini.BATCH))
        return 0

    def query(self, q: str, mode: str, limit: int = 8) -> list[dict]:
        q = q.strip()
        if not q:
            return []
        if mode not in ("hybrid", "keyword", "meaning"):
            raise ValueError("mode must be hybrid, keyword or meaning")
        with self.lock:
            chunks = self.base.refresh()
            self.last_indexed = datetime.now()
            ids = {id(c): f"{c.file}:{c.start_line}" for c in chunks}
            by_id = {ids[id(c)]: c for c in chunks}
            keyword = kb.BM25(chunks).search(q, 20) if mode != "meaning" else []
            kw_rank = [ids[id(c)] for _, c, _ in keyword]
            terms = {ids[id(c)]: m for _, c, m in keyword}
            sim: dict[str, float] = {}
            if mode != "keyword":
                if not self.has_embeddings:
                    if mode == "meaning":
                        raise RuntimeError("meaning search needs GOOGLE_API_KEY in Hermes's .env")
                else:
                    usage.add("embed", self._embed_missing(chunks) + 1)
                    sim = self.base._similarities(q, chunks, ids)
            # Embeddings score EVERY passage; unrelated ones still land around 0.55-0.67 with
            # Gemini Embedding 2 (measured on the samples). Keep only clear matches: near the
            # best score and above that noise floor.
            best = max(sim.values(), default=0.0)
            sim_rank = [i for i in sorted(sim, key=sim.get, reverse=True)
                        if sim[i] >= max(SIM_FLOOR, best - SIM_SPREAD)][:20]
            if mode == "keyword":
                order = kw_rank
            elif mode == "meaning":
                order = sim_rank
            else:
                fused = kb.rrf([r for r in (kw_rank, sim_rank) if r])
                order = sorted(fused, key=lambda i: (-fused[i], i))
            top_sim = set(sim_rank[:8])
            texts: dict[str, str] = {}
            out = []
            for i in order[:limit]:
                c = by_id[i]
                if c.file not in texts:
                    try:
                        texts[c.file] = self.base.text_of(self.base.root / c.file)
                    except Exception:
                        texts[c.file] = c.text
                in_kw, in_sim = i in terms, i in top_sim
                out.append({
                    "path": c.file, "line": c.start_line, "endLine": c.end_line, "text": c.text.strip(),
                    "matchedBy": "both" if in_kw and in_sim else "keyword" if in_kw else "meaning",
                    "terms": terms.get(i, []),
                    "score": round(sim.get(i, 0.0), 3),
                    "injectionWarning": bool(INJECTION.search(texts[c.file])),
                })
            return out

    def status(self) -> dict:
        with self.lock:
            chunks = self.base.refresh()
        return {
            "documents": len({c.file for c in chunks}) + len(self.base.skipped),
            "passages": len(chunks),
            "fileTypes": sorted(kb.SUPPORTED_EXTENSIONS),
            "embeddings": "Gemini Embedding 2, cached" if self.has_embeddings else "off (keyword only)",
            "lastIndexed": self.last_indexed.isoformat(timespec="seconds") if self.last_indexed else None,
        }

    def reindex(self) -> dict:
        with self.lock:
            chunks = self.base.refresh()
            usage.add("embed", self._embed_missing(chunks))
            self.last_indexed = datetime.now()
        return self.status()

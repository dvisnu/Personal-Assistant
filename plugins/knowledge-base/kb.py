"""Pure logic for the knowledge-base plugin. No Hermes imports: unit-testable on its own.

Pipeline:  files in root --extract--> text --chunk--> passages (with line ranges)
           --BM25 (exact words)-------\
                                       RRF fusion --> ranked hits
           --embeddings (meaning)-----/   (embeddings optional: without them, BM25 only)

Security rule: every path a model gives us goes through `safe_resolve`, which only ever
returns a file INSIDE the root (no `..`, no absolute paths, no symlink/junction escapes).
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path, PurePath
from typing import Callable, Optional, Protocol, Sequence

TEXT_EXTENSIONS = frozenset({".md", ".txt"})
DOCUMENT_EXTENSIONS = frozenset({".pdf", ".docx"})  # need an extractor (Hermes's read_extract)
SUPPORTED_EXTENSIONS = TEXT_EXTENSIONS | DOCUMENT_EXTENSIONS
MAX_FILE_BYTES = 20 * 1024 * 1024
CHUNK_CHARS = 1200  # a passage is a few paragraphs: big enough for context, small enough to rank

Extractor = Callable[[Path], str]  # path -> plain text; raises on failure


class OutsideRootError(ValueError):
    """The requested path is not inside the knowledge base."""


# ---------------------------------------------------------------- paths (the security boundary)

def safe_resolve(root: Path, relative: str) -> Path:
    """`relative` (as given by a model) -> an absolute path that is guaranteed inside `root`.

    Rejects absolute paths, drive letters, UNC/device paths, `..` escapes, and symlinks or
    junctions that point outside (resolve() follows them, then we check where they landed).
    """
    root = root.resolve()
    text = (relative or "").strip().replace("\\", "/")
    if not text or text == ".":
        return root
    pure = PurePath(text)
    if pure.is_absolute() or pure.drive or text.startswith("/") or ":" in text:
        raise OutsideRootError(f"'{relative}' is not a path inside the knowledge base: use a "
                               f"relative path like 'notes/file.md'")
    candidate = (root / text).resolve()
    if candidate != root and root not in candidate.parents:
        raise OutsideRootError(f"'{relative}' points outside the knowledge base")
    return candidate


def is_hidden(path: Path, root: Path) -> bool:
    """Dot-files/folders (.gitkeep, .obsidian, ...) are not user documents."""
    return any(part.startswith(".") for part in path.relative_to(root).parts)


def iter_documents(root: Path):
    """Every supported, non-hidden file whose REAL location is inside root."""
    root = root.resolve()
    for path in sorted(root.rglob("*")):
        if not path.is_file() or is_hidden(path, root):
            continue
        if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
            continue
        real = path.resolve()
        if real != root and root not in real.parents:  # a link pointing outside: skip it
            continue
        yield path


def rel(path: Path, root: Path) -> str:
    return path.relative_to(root.resolve()).as_posix()


# ---------------------------------------------------------------- text extraction

def read_text_file(path: Path) -> str:
    data = path.read_bytes()
    for encoding in ("utf-8-sig", "cp1252"):  # Windows Notepad files are often cp1252
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def extract(path: Path, document_extractor: Optional[Extractor]) -> str:
    """Plain text of a supported file. Raises with a human-readable reason on failure."""
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError(f"larger than {MAX_FILE_BYTES // (1024 * 1024)} MB")
    if path.suffix.lower() in TEXT_EXTENSIONS:
        return read_text_file(path)
    if document_extractor is None:
        raise ValueError(f"no converter for {path.suffix} files is installed")
    return document_extractor(path)


# ---------------------------------------------------------------- chunking

@dataclass
class Chunk:
    file: str          # path relative to root, forward slashes
    start_line: int    # 1-based, inclusive (lines of the EXTRACTED text: kb_read uses the same)
    end_line: int
    text: str
    tokens: Counter = field(default_factory=Counter)


def chunk_text(text: str, file: str, max_chars: int = CHUNK_CHARS) -> list[Chunk]:
    """Split into passages at blank lines, merging paragraphs up to max_chars.
    A single paragraph longer than max_chars is cut at line boundaries."""
    lines = text.splitlines()
    # 1. paragraphs = runs of non-blank lines: (start_line, end_line), 1-based
    paragraphs, start = [], None
    for i, line in enumerate(lines, start=1):
        if line.strip():
            start = start or i
        elif start:
            paragraphs.append((start, i - 1))
            start = None
    if start:
        paragraphs.append((start, len(lines)))

    # 2. cut over-long paragraphs at line boundaries
    pieces = []
    for a, b in paragraphs:
        size, piece_start = 0, a
        for i in range(a, b + 1):
            size += len(lines[i - 1]) + 1
            if size > max_chars and i > piece_start:
                pieces.append((piece_start, i - 1))
                piece_start, size = i, len(lines[i - 1]) + 1
        pieces.append((piece_start, b))

    # 3. merge neighbouring pieces while they fit
    chunks: list[Chunk] = []
    cur_a = cur_b = None
    for a, b in pieces:
        if cur_a is not None:
            merged = "\n".join(lines[cur_a - 1:b])
            if len(merged) <= max_chars:
                cur_b = b
                continue
            chunks.append(_make_chunk(lines, file, cur_a, cur_b))
        cur_a, cur_b = a, b
    if cur_a is not None:
        chunks.append(_make_chunk(lines, file, cur_a, cur_b))
    return chunks


def _make_chunk(lines: list[str], file: str, a: int, b: int) -> Chunk:
    text = "\n".join(lines[a - 1:b])
    # File-name words count too: "passport" in "travel/passport-renewal.md" is a strong signal.
    return Chunk(file, a, b, text, Counter(tokenize(text) + tokenize(Path(file).stem)))


# ---------------------------------------------------------------- BM25 ranking

TOKEN_RE = re.compile(r"[a-z0-9]+")
# Filler words. In a small collection BM25's IDF can't push them down far enough, so
# "Am I allergic to ANY antibiotics" matched a note containing "I" and "any" (Lesson 8.2).
STOPWORDS = frozenset("""
a an and are as at be been but by can did do does for from had has have how i if in is it
its me my of on or our so than that the their them then there these they this to us was
we were what when where which who why will with you your am any all about into just
""".split())


def tokenize(text: str) -> list[str]:
    """Lower-case words and numbers, minus filler words. Deliberately simple: no stemming or
    synonyms, so 'car' won't match 'vehicle'. That gap is what embeddings (Phase 4.4) are for."""
    return [t for t in TOKEN_RE.findall(text.lower()) if t not in STOPWORDS]


class BM25:
    """Okapi BM25. score = sum over query words of
         IDF(word) * tf*(k1+1) / (tf + k1*(1 - b + b*len/avg_len))
    IDF: rare words (in few passages) count more. tf saturates (k1): saying a word 10 times
    isn't 10x more relevant. b: long passages don't win just by being long."""

    def __init__(self, chunks: list[Chunk], k1: float = 1.5, b: float = 0.75):
        self.chunks, self.k1, self.b = chunks, k1, b
        self.n = len(chunks)
        self.lengths = [sum(c.tokens.values()) for c in chunks]
        self.avg_len = (sum(self.lengths) / self.n) if self.n else 0.0
        doc_freq = Counter(word for c in chunks for word in c.tokens)
        self.idf = {w: math.log(1 + (self.n - df + 0.5) / (df + 0.5)) for w, df in doc_freq.items()}

    def search(self, query: str, limit: int = 5) -> list[tuple[float, Chunk, list[str]]]:
        """(score, chunk, matched words), best first. Matched words show WHY a passage won."""
        words = set(tokenize(query))
        scored = []
        for chunk, length in zip(self.chunks, self.lengths):
            score, matched = 0.0, []
            for word in sorted(words):
                tf = chunk.tokens.get(word, 0)
                if tf:
                    norm = tf + self.k1 * (1 - self.b + self.b * length / (self.avg_len or 1))
                    score += self.idf[word] * tf * (self.k1 + 1) / norm
                    matched.append(word)
            if score > 0:
                scored.append((score, chunk, matched))
        scored.sort(key=lambda hit: (-hit[0], hit[1].file, hit[1].start_line))
        return scored[:limit]


# ---------------------------------------------------------------- embeddings (semantic search)

class Embedder(Protocol):
    """Turns text into vectors. Documents and queries are embedded DIFFERENTLY (asymmetric
    retrieval: a short question should land near the passage that answers it)."""
    model_id: str  # part of the cache key: vectors from different models are incompatible

    def embed_documents(self, docs: Sequence[tuple[str, str]]) -> list[list[float]]: ...  # (title, text)
    def embed_query(self, query: str) -> list[float]: ...


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    """Similarity of direction, -1..1. Meaning lives in the direction, not the length."""
    dot = sum(x * y for x, y in zip(a, b))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


def rrf(rankings: Sequence[Sequence[str]], k: int = 60) -> dict[str, float]:
    """Reciprocal Rank Fusion: score(item) = sum over rankings of 1 / (k + rank).
    Uses only ranks, so BM25 scores and cosine similarities never need to be comparable.
    k=60 (the standard value) keeps one list's #1 from drowning out agreement between lists."""
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank)
    return scores


class EmbeddingCache:
    """Vectors on disk, keyed by a hash of (model, title, text): a passage is embedded once,
    and again only when its text changes. Unknown keys are pruned on save."""

    def __init__(self, path: Optional[Path]):
        self.path = path
        self.vectors: dict[str, list[float]] = {}
        if path and path.is_file():
            try:
                self.vectors = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self.vectors = {}  # a corrupt cache costs re-embedding, never a crash

    @staticmethod
    def key(model_id: str, title: str, text: str) -> str:
        return hashlib.sha256(f"{model_id}\n{title}\n{text}".encode("utf-8")).hexdigest()

    def save(self, keep: set[str]) -> None:
        self.vectors = {k: v for k, v in self.vectors.items() if k in keep}
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.vectors), encoding="utf-8")
            tmp.replace(self.path)  # atomic: a crash mid-write never leaves half a file


# ---------------------------------------------------------------- the index (cached per file)

class KnowledgeBase:
    """Extracts and chunks each file once; re-reads a file only when its size/mtime changes."""

    CANDIDATES = 20  # how deep each ranking goes before fusion

    def __init__(self, root: Path, document_extractor: Optional[Extractor],
                 embedder: Optional[Embedder] = None, cache_path: Optional[Path] = None):
        self.root = root.resolve()
        self.document_extractor = document_extractor
        self.embedder = embedder
        self.vectors = EmbeddingCache(cache_path) if embedder else None
        self._cache: dict[str, tuple[tuple[int, int], list[Chunk], str]] = {}
        self.skipped: dict[str, str] = {}  # file -> reason it could not be read

    def text_of(self, path: Path) -> str:
        """Extracted text of one file (cached). Raises with a reason if unreadable."""
        key = rel(path, self.root)
        stat = path.stat()
        stamp = (stat.st_size, stat.st_mtime_ns)
        cached = self._cache.get(key)
        if cached and cached[0] == stamp:
            return cached[2]
        text = extract(path, self.document_extractor)
        self._cache[key] = (stamp, chunk_text(text, key), text)
        return text

    def refresh(self) -> list[Chunk]:
        chunks, seen = [], set()
        self.skipped = {}
        for path in iter_documents(self.root):
            key = rel(path, self.root)
            seen.add(key)
            try:
                self.text_of(path)
                chunks.extend(self._cache[key][1])
            except Exception as exc:
                self.skipped[key] = str(exc) or type(exc).__name__
        for gone in set(self._cache) - seen:  # deleted files leave the index
            del self._cache[gone]
        return chunks

    def search(self, query: str, limit: int = 5) -> dict:
        chunks = self.refresh()
        ids = {id(c): f"{c.file}:{c.start_line}" for c in chunks}
        by_id = {ids[id(c)]: c for c in chunks}

        keyword = BM25(chunks).search(query, self.CANDIDATES)
        matched = {ids[id(c)]: m for _, c, m in keyword}
        rankings = [[ids[id(c)] for _, c, _ in keyword]]

        similarity: dict[str, float] = {}
        mode = "keyword"
        if self.embedder is not None and chunks:
            try:
                similarity = self._similarities(query, chunks, ids)
                rankings.append(sorted(similarity, key=similarity.get, reverse=True)[:self.CANDIDATES])
                mode = "hybrid"
            except Exception as exc:  # quota, network, bad key: degrade to keyword, and say so
                mode = f"keyword only (semantic search unavailable: {str(exc)[:200]})"

        fused = rrf(rankings)
        best = sorted(fused, key=lambda i: (-fused[i], i))[:limit]
        return {
            "query": query,
            "mode": mode,
            "results": [{"file": by_id[i].file,
                         "lines": f"{by_id[i].start_line}-{by_id[i].end_line}",
                         "matched_words": matched.get(i, []),
                         "similarity": round(similarity[i], 3) if i in similarity else None,
                         "text": numbered(by_id[i].text, by_id[i].start_line, 700)}
                        for i in best],
            "searched_files": len({c.file for c in chunks}),
            "skipped_files": self.skipped,
        }

    def _similarities(self, query: str, chunks: list[Chunk], ids: dict[int, str]) -> dict[str, float]:
        """Cosine similarity of the query to every passage. Embeds only passages not cached."""
        model = self.embedder.model_id
        keys = {ids[id(c)]: EmbeddingCache.key(model, c.file, c.text) for c in chunks}
        missing = [c for c in chunks if keys[ids[id(c)]] not in self.vectors.vectors]
        if missing:
            vectors = self.embedder.embed_documents([(c.file, c.text) for c in missing])
            if len(vectors) != len(missing):
                raise ValueError(f"embedder returned {len(vectors)} vectors for {len(missing)} passages")
            for c, v in zip(missing, vectors):
                self.vectors.vectors[keys[ids[id(c)]]] = v
            self.vectors.save(set(keys.values()))
        q = self.embedder.embed_query(query)
        return {i: cosine(q, self.vectors.vectors[k]) for i, k in keys.items()}

    def read(self, relative: str, start_line: int = 1, max_lines: int = 100) -> dict:
        path = safe_resolve(self.root, relative)
        if not path.is_file():
            raise FileNotFoundError(f"no file '{relative}' in the knowledge base")
        if path.suffix.lower() not in SUPPORTED_EXTENSIONS or is_hidden(path, self.root):
            raise ValueError(f"'{relative}' is not a supported document (.md .txt .pdf .docx)")
        lines = self.text_of(path).splitlines()
        start = max(1, int(start_line))
        count = max(1, min(int(max_lines), 400))
        part = lines[start - 1:start - 1 + count]
        end = start + len(part) - 1
        return {"file": rel(path, self.root), "lines": f"{start}-{end}", "total_lines": len(lines),
                "next_start_line": end + 1 if end < len(lines) else None,
                "text": numbered("\n".join(part), start)}

    def list(self, folder: str = "") -> dict:
        base = safe_resolve(self.root, folder)
        if not base.is_dir():
            raise FileNotFoundError(f"no folder '{folder}' in the knowledge base")
        files = [{"file": rel(p, self.root), "bytes": p.stat().st_size}
                 for p in iter_documents(self.root) if base == self.root or base in p.parents]
        return {"folder": rel(base, self.root) or ".", "files": files}


def numbered(text: str, first_line: int, max_chars: Optional[int] = None) -> str:
    """'12: some text' per line, so answers can cite exact lines."""
    out = "\n".join(f"{n}: {line}" for n, line in enumerate(text.splitlines(), start=first_line))
    if max_chars and len(out) > max_chars:
        out = out[:max_chars].rsplit("\n", 1)[0] + "\n... (use kb_read for the rest)"
    return out

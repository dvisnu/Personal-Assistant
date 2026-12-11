"""Gemini Embedding 2 client (Google AI Studio REST API), standard library only.

Docs (checked 2026-12-11): ai.google.dev/gemini-api/docs/embeddings
  - model `gemini-embedding-2`; it does NOT accept task_type: the task goes in the text:
      query:    "task: search result | query: {content}"
      document: "title: {title} | text: {content}"   ("title: none" if there is none)
  - 768 dims recommended; non-default sizes are renormalized by the API.
  - batchEmbedContents: one request, many texts, embeddings returned in the same order.
Free tier (docs/models.md): 100 RPM, 30K TPM, 1K RPD, so the plugin caches every vector.

The API key travels in a header (never the URL), so error messages can't leak it.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Sequence

API = "https://generativelanguage.googleapis.com/v1beta/models/{model}:batchEmbedContents"
BATCH = 50          # texts per request
RETRIES = 3         # on 429 (rate limit) and 5xx
MAX_TEXT_CHARS = 6000  # ~1,500 tokens; the model takes 8,192, our passages are ~1,200 chars


class GeminiEmbedder:
    def __init__(self, api_key: str, model: str = "gemini-embedding-2", dims: int = 768,
                 timeout: float = 30.0):
        if not api_key:
            raise ValueError("no Google API key")
        self.api_key, self.model, self.dims, self.timeout = api_key, model, dims, timeout
        self.model_id = f"{model}@{dims}"  # cache key: change model or size -> re-embed

    def embed_documents(self, docs: Sequence[tuple[str, str]]) -> list[list[float]]:
        texts = [f"title: {title or 'none'} | text: {text}" for title, text in docs]
        out: list[list[float]] = []
        for start in range(0, len(texts), BATCH):
            out += self._batch(texts[start:start + BATCH])
        return out

    def embed_query(self, query: str) -> list[float]:
        return self._batch([f"task: search result | query: {query}"])[0]

    def _batch(self, texts: list[str]) -> list[list[float]]:
        body = {"requests": [{"model": f"models/{self.model}",
                              "content": {"parts": [{"text": t[:MAX_TEXT_CHARS]}]},
                              "outputDimensionality": self.dims} for t in texts]}
        request = urllib.request.Request(
            API.format(model=self.model), data=json.dumps(body).encode("utf-8"), method="POST",
            headers={"Content-Type": "application/json", "x-goog-api-key": self.api_key})
        for attempt in range(RETRIES + 1):
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    data = json.loads(response.read().decode("utf-8"))
                break
            except urllib.error.HTTPError as exc:
                retryable = exc.code == 429 or exc.code >= 500
                if not retryable or attempt == RETRIES:
                    detail = exc.read().decode("utf-8", errors="replace")[:300]
                    raise RuntimeError(f"Gemini embeddings HTTP {exc.code}: {detail}") from None
                wait = exc.headers.get("Retry-After")
                time.sleep(min(float(wait), 30) if wait and wait.isdigit() else 2 ** attempt * 2)
            except urllib.error.URLError as exc:
                if attempt == RETRIES:
                    raise RuntimeError(f"Gemini embeddings unreachable: {exc.reason}") from None
                time.sleep(2 ** attempt * 2)
        vectors = [e.get("values") or [] for e in data.get("embeddings", [])]
        if len(vectors) != len(texts) or any(len(v) != self.dims for v in vectors):
            sizes = sorted({len(v) for v in vectors})
            raise RuntimeError(f"unexpected embeddings response: {len(vectors)} vectors of size {sizes}, "
                               f"wanted {len(texts)} of size {self.dims}")
        return vectors

"""Cohere Embed v4 on AWS Bedrock, standard library only. Same interface as gemini.GeminiEmbedder.

Docs (checked 2026-12-24): docs.aws.amazon.com/bedrock/latest/userguide/model-parameters-embed-v4.html
  - POST /model/{id}/invoke with a Bedrock API key as "Authorization: Bearer <key>"
  - input_type says what the text is for: search_document (a passage) or search_query (a question)
  - output_dimension: 256, 512, 1024 or 1536; at most 96 texts per request

The key travels in a header (never the URL), so error messages can't leak it.
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable, Optional, Sequence

BATCH = 96
RETRIES = 3            # on 429 (rate limit) and 5xx
MAX_TEXT_CHARS = 6000  # same cut as the Gemini embedder
REGION = re.compile(r"[a-z]{2}(-[a-z]+)+-\d")


class CohereEmbedder:
    def __init__(self, api_key: str, model: str = "global.cohere.embed-v4:0", dims: int = 1024,
                 region: str = "us-west-2", timeout: float = 30.0):
        if not api_key:
            raise ValueError("no AWS Bedrock API key")
        if not REGION.fullmatch(region or ""):  # it becomes part of the address the key is sent to
            raise ValueError(f"not an AWS region: {region!r}")
        self.api_key, self.model, self.dims, self.region, self.timeout = api_key, model, dims, region, timeout
        self.on_usage: Optional[Callable[[Optional[int]], None]] = None  # told the tokens AWS counted, per request
        self.model_id = f"{model}@{dims}"  # cache key: change model or size -> re-embed

    def embed_documents(self, docs: Sequence[tuple[str, str]]) -> list[list[float]]:
        texts = [f"{title}\n{text}" if title else text for title, text in docs]
        out: list[list[float]] = []
        for start in range(0, len(texts), BATCH):
            out += self._batch(texts[start:start + BATCH], "search_document")
        return out

    def embed_query(self, query: str) -> list[float]:
        return self._batch([query], "search_query")[0]

    def _batch(self, texts: list[str], input_type: str) -> list[list[float]]:
        body = {"texts": [t[:MAX_TEXT_CHARS] for t in texts], "input_type": input_type,
                "embedding_types": ["float"], "output_dimension": self.dims}
        request = urllib.request.Request(
            f"https://bedrock-runtime.{self.region}.amazonaws.com/model/{urllib.parse.quote(self.model, safe='')}/invoke",
            data=json.dumps(body).encode("utf-8"), method="POST",
            headers={"Content-Type": "application/json", "Accept": "application/json",
                     "Authorization": f"Bearer {self.api_key}"})
        for attempt in range(RETRIES + 1):
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    data = json.loads(response.read().decode("utf-8"))
                    counted = response.headers.get("X-Amzn-Bedrock-Input-Token-Count")
                if self.on_usage:
                    self.on_usage(int(counted) if counted else None)
                break
            except urllib.error.HTTPError as exc:
                retryable = exc.code == 429 or exc.code >= 500
                if not retryable or attempt == RETRIES:
                    detail = exc.read().decode("utf-8", errors="replace")[:300]
                    raise RuntimeError(f"Cohere embeddings HTTP {exc.code}: {detail}") from None
                wait = exc.headers.get("Retry-After")
                time.sleep(min(float(wait), 30) if wait and wait.isdigit() else 2 ** attempt * 2)
            except urllib.error.URLError as exc:
                if attempt == RETRIES:
                    raise RuntimeError(f"Cohere embeddings unreachable: {exc.reason}") from None
                time.sleep(2 ** attempt * 2)
        vectors = data.get("embeddings") or []
        if isinstance(vectors, dict):  # {"float": [...]} when embedding_types is given
            vectors = vectors.get("float") or []
        if len(vectors) != len(texts) or any(len(v) != self.dims for v in vectors):
            sizes = sorted({len(v) for v in vectors})
            raise RuntimeError(f"unexpected embeddings response: {len(vectors)} vectors of size {sizes}, "
                               f"wanted {len(texts)} of size {self.dims}")
        return vectors

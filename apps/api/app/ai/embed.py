"""임베딩 어댑터 (명세 2.6, 8.2).

EMBED_PROVIDER
  openai_compatible : 임베딩 API (text-embedding-3-small, 1536차원). 키 없으면 비활성 → RAG 생략
  local             : sentence-transformers intfloat/multilingual-e5-small (384차원, CPU)
  fake              : 테스트 전용, 해시 기반 결정적 벡터
"""

import asyncio
import hashlib
import json
import logging
import math
from typing import Any, Literal

from app.settings import Settings, get_settings

log = logging.getLogger("alss.embed")
Kind = Literal["query", "passage"]


class EmbedUnavailable(Exception):
    pass


class Embedder:
    def __init__(self, s: Settings):
        self.s = s
        self.provider = s.EMBED_PROVIDER
        self.dim = s.EMBED_DIM
        key = s.EMBED_API_KEY or s.LLM_API_KEY
        self.enabled = self.provider in ("local", "fake") or bool(key)
        self._model: Any = None
        self._client: Any = None
        if self.provider == "openai_compatible" and self.enabled:
            from openai import AsyncOpenAI

            self._client = AsyncOpenAI(base_url=s.EMBED_BASE_URL or s.LLM_BASE_URL, api_key=key, max_retries=1)

    def _local_model(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self.s.EMBED_MODEL, device="cpu")
        return self._model

    async def embed(self, texts: list[str], kind: Kind = "passage") -> list[list[float]]:
        if not texts:
            return []
        if not self.enabled:
            raise EmbedUnavailable("임베딩 비활성")
        if self.provider == "fake":
            return [fake_vector(t, self.dim) for t in texts]
        if self.provider == "local":
            # e5 계열은 query:/passage: 접두어가 있어야 검색 품질이 나온다
            prefixed = [f"{kind}: {t}" for t in texts]

            def run() -> list[list[float]]:
                vecs = self._local_model().encode(prefixed, normalize_embeddings=True, batch_size=32)
                return [list(map(float, v)) for v in vecs]

            return await asyncio.to_thread(run)
        assert self._client is not None
        r = await asyncio.wait_for(
            self._client.embeddings.create(model=self.s.EMBED_MODEL, input=texts), self.s.EMBED_TIMEOUT_S
        )
        log.info(json.dumps({"event": "embed", "n": len(texts)}))
        return [list(d.embedding) for d in r.data]


def fake_vector(text: str, dim: int) -> list[float]:
    """글자 bigram 해시로 만든 정규화 벡터 — 비슷한 문자열은 비슷한 벡터 (테스트용)."""
    v = [0.0] * dim
    s = text.replace(" ", "")
    grams = [s[i : i + 2] for i in range(max(1, len(s) - 1))]
    for g in grams:
        h = int(hashlib.md5(g.encode()).hexdigest(), 16)
        v[h % dim] += 1.0
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


_embedder: Embedder | None = None


def get_embedder() -> Embedder:
    global _embedder
    if _embedder is None:
        _embedder = Embedder(get_settings())
    return _embedder

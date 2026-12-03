"""Semantic retrieval over bundled source packs with a local embedding model.

Pack vectors are built on the developer machine (``scripts/build_semantic_index.py``)
and shipped in ``embeddings.json``; the server embeds only the question, through
the same loopback-only Ollama boundary the candidate model uses. Thresholds come
from a calibration on the bundled statute and synthetic rules (2026-10-09):
related questions scored 0.59–0.73 cosine, an unrelated one peaked at 0.42.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import os
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.request import Request

from kr_law_rag.adapters import OllamaAdapter, _local_urlopen

DEFAULT_EMBEDDING_MODEL = "bge-m3"
SEMANTIC_STRONG = 0.58   # enough on its own
SEMANTIC_WEAK = 0.55     # enough together with one lexical topic match (0.50 let "점심 메뉴" reach a 점심시간 clause)


CONTEXT_INDEX = "embeddings.context.json"
EMBED_BATCH = 32  # Ollama refused a single 378-text request with HTTP 400 (2026-11-02)


def article_key(clause: str) -> str | None:
    """The article a clause belongs to (제8조의2 제1항 -> 제8조의2); None for 별표 and forms."""
    match = re.match(r"제\d+조(?:의\d+)?", clause or "")
    return match[0] if match else None


def index_text(source: dict[str, Any], chapter: str | None = None) -> str:
    # Without a chapter the text is exactly the one the shipped embeddings.json was built from.
    if chapter:
        return f"{source['title']} {chapter} {source['clause']}. {source['quote']}"
    return f"{source['title']} {source['clause']}. {source['quote']}"


def text_digest(source: dict[str, Any], chapter: str | None = None) -> str:
    return hashlib.sha256(index_text(source, chapter).encode("utf-8")).hexdigest()


def cosine(a: list[float], b: list[float]) -> float:
    if len(a) != len(b):
        raise ValueError(f"vector length mismatch: {len(a)} != {len(b)}")
    dot = sum(x * y for x, y in zip(a, b))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


class Embedder:
    """Loopback Ollama ``/api/embed``. Disabled unless the local model path is switched on."""

    def __init__(self, base_url: str, model: str, enabled: bool):
        self.base_url, self.model, self.enabled = base_url.rstrip("/"), model, enabled
        # Set by check_indexes(); scripts that build or probe indexes leave them unset.
        self.index_model: str | None = None
        self.index_dim: int | None = None
        self.problem: str | None = None

    @classmethod
    def from_environment(cls, adapter: OllamaAdapter) -> "Embedder":
        switch = os.getenv("SEMANTIC_SEARCH", "").strip().lower()
        local = adapter.provider == "ollama"
        # A remote candidate model never turns embeddings on or receives regulation text:
        # embeddings stay on this machine's Ollama (approved design 2026-10-31).
        enabled = switch == "ollama" or (not switch and adapter.enabled and local)
        if switch == "off":
            enabled = False
        base_url = adapter.base_url if local else "http://127.0.0.1:11434"
        blocked = adapter.configuration_error and local
        return cls(base_url, os.getenv("EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL), enabled and not blocked)

    def embed(self, texts: list[str], timeout: float = 20.0) -> list[list[float]]:
        request = Request(
            f"{self.base_url}/api/embed",
            data=json.dumps({"model": self.model, "input": texts}, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST",
        )
        with _local_urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
        vectors = payload["embeddings"]
        if len(vectors) != len(texts):
            raise ValueError("embedding count mismatch")
        return vectors

    def embed_query(self, text: str, timeout: float = 5.0) -> list[float] | None:
        """One question vector, or None when the local model is off, unreachable or unlike the indexes."""
        if not self.enabled or self.problem:
            return None
        try:
            vector = self.embed([text], timeout=timeout)[0]
        except (OSError, URLError, ValueError, KeyError, TypeError, TimeoutError):
            return None
        return None if self.index_dim is not None and len(vector) != self.index_dim else vector

    def check_indexes(self, packs: dict[str, dict[str, Any]]) -> None:
        """A question vector is only comparable with indexes built by the same model."""
        indexes = [pack["semantic_index"] for pack in packs.values() if pack.get("semantic_index")]
        models = {_model_name(index["model"]) for index in indexes}
        dims = {index["dim"] for index in indexes}
        self.index_model = next(iter(models)) if len(models) == 1 else None
        self.index_dim = next(iter(dims)) if len(dims) == 1 else None
        if len(models) > 1 or len(dims) > 1:
            self.problem = "INDEX_MODELS_DIFFER"
        elif self.index_model and _model_name(self.model) != self.index_model:
            self.problem = "INDEX_MODEL_MISMATCH"
        else:
            self.problem = None

    def status(self) -> dict[str, Any]:
        if self.enabled and self.problem:
            return {"enabled": False, "model": self.model, "problem": self.problem, "index_model": self.index_model}
        return {"enabled": self.enabled, "model": self.model if self.enabled else None}


def _model_name(model: str) -> str:
    """Ollama treats ``bge-m3`` and ``bge-m3:latest`` as the same model."""
    return model.removesuffix(":latest")


def load_pack_index(folder: Path, sources: list[dict[str, Any]], chapters: dict[str, str] | None = None,
                    context: bool = False) -> dict[str, Any] | None:
    """Validate the pack's vectors against the current sources; None when the pack has no index.

    With ``context`` (KR_LAW_RAG_INDEX_CONTEXT) and a chapter map, the chapter-aware
    ``embeddings.context.json`` is used when present; otherwise the plain ``embeddings.json``.
    """
    if context and chapters and (folder / CONTEXT_INDEX).is_file():
        try:
            return _load_index(folder / CONTEXT_INDEX, sources, chapters)
        except (ValueError, KeyError, json.JSONDecodeError):
            pass  # a stale or broken chapter-aware index falls back to the plain one, never stops the app
    return _load_index(folder / "embeddings.json", sources, None)


def _load_index(path: Path, sources: list[dict[str, Any]], chapters: dict[str, str] | None) -> dict[str, Any] | None:
    use_context = chapters is not None
    if not path.is_file():
        return None
    index = json.loads(path.read_text(encoding="utf-8"))
    expected = {source["id"]: text_digest(source, (chapters or {}).get(article_key(source.get("clause", "")))
                                          if use_context else None)
                for source in sources}
    vectors: dict[str, list[float]] = {}
    for item in index.get("items", []):
        if item["id"] not in expected:
            raise ValueError(f"embedding index names an unknown source: {item['id']}")
        if item["text_sha256"] != expected[item["id"]]:
            raise ValueError(f"embedding index is stale for source: {item['id']}")
        if len(item["vector"]) != index["dim"]:
            raise ValueError(f"embedding dimension mismatch: {item['id']}")
        vectors[item["id"]] = item["vector"]
    missing = sorted(set(expected) - set(vectors))
    if missing:
        raise ValueError(f"embedding index is missing sources: {missing[:3]}")
    return {"model": index["model"], "dim": index["dim"], "built_at": index.get("built_at"), "vectors": vectors,
            "context": use_context}


def build_pack_index(folder: Path, sources: list[dict[str, Any]], embedder: Embedder, built_at: str,
                     chapters: dict[str, str] | None = None) -> dict[str, Any]:
    """Write embeddings.json, or embeddings.context.json when a chapter map is given."""
    chapter_of = {source["id"]: (chapters or {}).get(article_key(source.get("clause", ""))) for source in sources}
    texts = [index_text(source, chapter_of[source["id"]]) for source in sources]
    vectors = [vector for start in range(0, len(texts), EMBED_BATCH)
               for vector in embedder.embed(texts[start:start + EMBED_BATCH], timeout=300.0)]
    index = {
        "model": embedder.model, "dim": len(vectors[0]) if vectors else 0, "built_at": built_at,
        "items": [
            {"id": source["id"], "text_sha256": text_digest(source, chapter_of[source["id"]]),
             "vector": [round(value, 5) for value in vector]}
            for source, vector in zip(sources, vectors)
        ],
    }
    (folder / (CONTEXT_INDEX if chapters else "embeddings.json")).write_text(json.dumps(index, ensure_ascii=False) + "\n", encoding="utf-8")
    return index

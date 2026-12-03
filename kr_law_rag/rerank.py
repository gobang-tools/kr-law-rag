"""Optional reordering of statute candidates by a local Korean reranker (기본 꺼짐).

Keyword and vector matching decide which statute provisions are candidates; this only changes their
order. The reranker runs as a separate process on this computer (``scripts/reranker_server.py``) and is
used only when ``KR_LAW_RAG_RERANKER_URL`` names a loopback address. When it is unset, refused, slow or
failing, the keyword order stays as it was. A definition paragraph moves with the provision it explains.
"""
from __future__ import annotations

import json
import os
import threading
from collections import OrderedDict
from typing import Any
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import Request

from kr_law_rag.adapters import _local_urlopen

LOOPBACK = {"127.0.0.1", "localhost", "::1"}
PASSAGE_CHARS = 1200  # the length the 2026-10-31 experiment scored
_CACHE: OrderedDict[tuple, float] = OrderedDict()
_CACHE_SIZE = 4096
_CACHE_LOCK = threading.Lock()  # FastAPI serves sync routes from a thread pool


def reranker_url() -> tuple[str | None, str]:
    """The configured loopback URL and the state: OFF, REFUSED (not this computer) or READY."""
    raw = os.getenv("KR_LAW_RAG_RERANKER_URL", "").strip()
    if not raw:
        return None, "OFF"
    parts = urlsplit(raw)
    if parts.scheme != "http" or parts.hostname not in LOOPBACK or parts.username or parts.password:
        return None, "REFUSED"
    return raw.rstrip("/"), "READY"


def passage(source: dict[str, Any]) -> str:
    return f"{source.get('title', '')} {source.get('clause', '')}\n{(source.get('quote') or '')[:PASSAGE_CHARS]}"


def _scores(url: str, query: str, passages: list[str]) -> list[float]:
    timeout = float(os.getenv("KR_LAW_RAG_RERANKER_TIMEOUT", "10"))
    body = json.dumps({"query": query, "passages": passages}, ensure_ascii=False).encode("utf-8")
    request = Request(f"{url}/rerank", data=body, headers={"Content-Type": "application/json"}, method="POST")
    with _local_urlopen(request, timeout) as response:
        values = json.loads(response.read().decode("utf-8")).get("scores")
    if not isinstance(values, list) or len(values) != len(passages) or not all(isinstance(v, (int, float)) for v in values):
        raise ValueError("reranker returned a malformed score list")
    return [float(v) for v in values]


def rerank_bundles(query: str, bundles: list[list[dict[str, Any]]]) -> tuple[list[list[dict[str, Any]]], str]:
    """Reorder [provision, *its context] bundles by the reranker score of the provision.

    Returns the bundles (unchanged order unless the reranker answered) and ON, OFF, REFUSED or UNAVAILABLE.
    """
    url, state = reranker_url()
    if url is None or len(bundles) < 2:
        return bundles, state if url is None else "ON"
    keys = [(query, b[0].get("pack_id"), b[0].get("id"), b[0].get("revision")) for b in bundles]
    # Read this question's scores into a local map first: trimming the shared cache (here or in
    # another request thread) must not drop a score this ordering still needs.
    with _CACHE_LOCK:
        scores = {i: _CACHE.get(key) for i, key in enumerate(keys)}
    missing = [i for i, value in scores.items() if value is None]
    if missing:
        try:
            values = _scores(url, query, [passage(bundles[i][0]) for i in missing])
        except (OSError, URLError, ValueError, TimeoutError, json.JSONDecodeError):
            return bundles, "UNAVAILABLE"
        scores.update(zip(missing, values))
    with _CACHE_LOCK:
        for i, key in enumerate(keys):
            _CACHE[key] = scores[i]
            _CACHE.move_to_end(key)
        while len(_CACHE) > _CACHE_SIZE:
            _CACHE.popitem(last=False)
    order = sorted(range(len(bundles)), key=lambda i: (-scores[i], i))
    return [bundles[i] for i in order], "ON"

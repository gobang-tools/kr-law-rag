"""High-level facade for deterministic + optional local semantic Korean public-law RAG."""
from __future__ import annotations

from datetime import date
import os
from pathlib import Path
from typing import Any

from kr_law_rag.adapters import OllamaAdapter
from kr_law_rag.packs import PACK_ROOT, load_packs
from kr_law_rag.privacy import inspect_sensitive_text
from kr_law_rag.query_intent import analyze_query
from kr_law_rag.request_search import confidence_gate, pack_display_name, search_requirements
from kr_law_rag.semantic import Embedder

DEFAULT_WARNING = (
    "등록된 공개 법령·행정규칙 원문의 후보입니다. 개정 여부·개별 예외·소관 기관 세부 지침은 담당자가 원문으로 최종 확인하세요."
)


class LawSearchEngine:
    """Offline-first evidence retrieval over bundled Korean public-law packs."""

    def __init__(self, packs_dir: str | Path | None = None) -> None:
        self.packs_dir = Path(packs_dir) if packs_dir else PACK_ROOT
        self.packs: dict[str, dict[str, Any]] = load_packs(self.packs_dir)
        self.all_pack_ids: list[str] = sorted(self.packs.keys())
        self.embedder = self._build_embedder()

    def _build_embedder(self) -> Embedder:
        base_url = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
        model = os.getenv("OLLAMA_MODEL", "bge-m3")
        semantic_switch = os.getenv("SEMANTIC_SEARCH", "").strip().lower()
        enabled = semantic_switch == "ollama"
        adapter = OllamaAdapter(base_url=base_url, model=model, enabled=enabled)
        embedder = Embedder.from_environment(adapter)
        embedder.check_indexes(self.packs)
        return embedder

    def _question_vector(self, question: str) -> tuple[list[float] | None, str]:
        if not self.embedder.enabled:
            return None, "OFF"
        vec = self.embedder.embed_query(question)
        return vec, "USED" if vec is not None else "UNAVAILABLE"

    def list_packs(self) -> list[dict[str, Any]]:
        """Return metadata summary for each loaded public-law pack."""
        out: list[dict[str, Any]] = []
        for pid in self.all_pack_ids:
            p = self.packs[pid]
            prov = p.get("provenance") or {}
            out.append({
                "id": pid,
                "name": p.get("name", pid),
                "short_name": pack_display_name(p),
                "revision": p.get("revision", ""),
                "effective_on": prov.get("effective_on", ""),
                "ministry": prov.get("ministry", ""),
                "source_count": len(p.get("sources") or []),
                "has_reference_tables": bool((p.get("tables") or {}).get("reference_tables")),
            })
        return out

    def verify_all_packs(self) -> dict[str, Any]:
        """Reload and verify provenance SHA-256 + annex reference tables across all packs."""
        verified = load_packs(self.packs_dir)
        ref_table_count = sum(
            len(((p.get("tables") or {}).get("reference_tables")) or {})
            for p in verified.values()
        )
        return {
            "ok": True,
            "pack_count": len(verified),
            "source_count": sum(len(p.get("sources") or []) for p in verified.values()),
            "reference_table_count": ref_table_count,
        }

    def search(
        self,
        query: str,
        *,
        as_of: str | None = None,
        pack_ids: list[str] | None = None,
        top_k: int = 10,
        follow_up: bool = True,
    ) -> dict[str, Any]:
        """Search public-law clauses & verified annex tables for a natural-language question."""
        cleaned = (query or "").strip()
        if not cleaned:
            raise ValueError("질문이 비어 있습니다.")
        target_date = as_of or date.today().isoformat()
        date.fromisoformat(target_date)

        privacy = inspect_sensitive_text(cleaned)
        if privacy.get("blocked"):
            return {
                "query": cleaned,
                "as_of": target_date,
                "status": "PRIVACY_BLOCKED",
                "confidence": "BLOCKED",
                "top_score": None,
                "semantic_search": "NOT_USED",
                "warning": "개인정보 또는 민감 식별자가 감지되어 검색을 차단했습니다. 개인정보를 제외하고 다시 질문하세요.",
                "clarification": None,
                "items": [],
                "packs_searched": [],
            }

        selected = list(self.all_pack_ids)
        if pack_ids:
            unknown = [pid for pid in pack_ids if pid not in self.packs]
            if unknown:
                raise ValueError(f"알 수 없는 법령 팩 ID: {', '.join(unknown)}")
            selected = list(dict.fromkeys(pack_ids))

        virtual_pack = {
            "id": "all-public-laws",
            "name": "대한민국 공개 법령·행정규칙·자치법규",
            "label": "공개 법령 전체",
            "synthetic": True,
            "kind": "agency",
            "workflow": "규정 참조",
            "revision": "1.0.0",
            "status": "PUBLIC_LAW_AGGREGATE",
            "scope": "공개 법령 인용 참조",
            "reference_packs": selected,
            "show_own_rules": False,
            "sources": [],
            "forms": [],
        }
        scoped_packs = {**self.packs, "all-public-laws": virtual_pack}

        analysis = analyze_query(cleaned)
        raw_result = search_requirements(
            analysis,
            {"pack_id": "all-public-laws", "as_of": target_date},
            scoped_packs,
            None,
            self._question_vector,
        )
        gated = confidence_gate(
            raw_result,
            analysis,
            packs=scoped_packs,
            follow_up=follow_up,
            release_enabled=True,
        )
        pub = raw_result["groups"]["public"]
        raw_items = pub.get("items") or []

        formatted_items: list[dict[str, Any]] = []
        for src in raw_items[: max(1, top_k)]:
            pid = src.get("pack_id", "")
            pmeta = self.packs.get(pid) or {}
            formatted_items.append({
                "pack_id": pid,
                "short_name": pack_display_name(pmeta) if pmeta else pid,
                "title": src.get("title", pmeta.get("name", pid)),
                "clause": src.get("clause", ""),
                "effective_from": src.get("effective_from"),
                "effective_to": src.get("effective_to"),
                "quote": src.get("quote", ""),
                "reference_table": src.get("reference_table"),
                "attachment_url": src.get("attachment_url"),
                "note": src.get("note"),
                "match_kind": src.get("match_kind"),
            })

        return {
            "query": cleaned,
            "as_of": target_date,
            "status": gated.get("analysis_status", analysis.status),
            "confidence": pub.get("confidence") or ("NONE" if not formatted_items else "LOW"),
            "top_score": pub.get("top_score"),
            "semantic_search": raw_result.get("semantic_search", "NOT_USED"),
            "warning": DEFAULT_WARNING,
            "clarification": gated.get("clarification"),
            "items": formatted_items,
            "packs_searched": pub.get("searched_pack_ids") or selected,
        }

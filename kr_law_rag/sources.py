from __future__ import annotations

import json
import os
import re
from collections import Counter
from datetime import date
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from typing import Any

from kr_law_rag.search import QUESTION_FILLER, _normalized_terms, quote_supports_requested_fact


PROJECT_ROOT = Path(__file__).resolve().parents[1]
NOTICE_ROOT = PROJECT_ROOT / "notices"
DEFAULT_EXTERNAL_BIZINFO_ROOT: Path | None = None
_EXTERNAL_ARCHIVE_CACHE: dict[str, list[dict[str, Any]]] = {}
MAX_FOO_RESPONSE_BYTES = 1_000_000
FOO_TIMEOUT_SECONDS = 3.0

# These describe handling a document, not the business funded by a notice.
# Keep support/program terms: a general support-program lookup is legitimate.
_NOTICE_BOILERPLATE = QUESTION_FILLER | {
    "공고", "자료", "문서", "내용", "기관", "담당자", "합성", "예시",
    "신청", "접수", "대상", "자격", "요건", "기준", "서류", "첨부", "제출",
    "필수", "절차", "과정", "방법", "확인", "확인해야", "확인합니다", "안내", "관한", "대한",
    "합니다", "있습니다", "없습니다", "해야", "하는", "위한", "이내",
}


def _notice_topics(text: str) -> set[str]:
    # Do not expand travel/expense aliases in a separately scoped notice bank.
    terms = _normalized_terms(text, expand_aliases=False)
    for term in tuple(terms):
        compound = re.fullmatch(r"([가-힣]{2,}?)(?:지원)?사업", term)
        if compound and compound[1] != "지원":
            terms.remove(term)
            terms.add(compound[1])
    return {term for term in terms
            if term not in _NOTICE_BOILERPLATE
            and not re.match(r"^(?:신청|접수|제출|확인|안내)(?:하|할|한|합|했|해|되|될|된|됩|됐)", term)
            and not re.fullmatch(r"\d+(?:년|월|일)?", term)}

# FOO retrieval logs its question. Only general public-policy questions may leave
# this process; company-specific circumstances stay local to the municipality search.
_PRIVATE_BUSINESS_QUERY = re.compile(
    r"우리\s*(?:회사|기업)|저희\s*(?:회사|기업)|당사|신청기업|사업자(?:등록)?번호|"
    r"업체명|법인명|대표자|매출|부채|체납|대출|자산|순이익|영업이익|신용(?:등급|점수)|"
    r"직원\s*수|근로자\s*수|상시\s*근로자|재무|연체|원\s*금|억원|만원|\d",
    re.IGNORECASE,
)
_POLICY_TERMS = {
    "공공", "지원", "지원사업", "사업", "사업공고", "창업", "초기창업", "초기창업기업",
    "중소기업", "소상공인", "신청", "대상", "자격", "요건", "지원요건", "기준", "필수",
    "서류", "필수서류", "제출", "기한", "기간", "접수", "지원금", "보조금", "정책자금",
    "금융", "융자", "수출", "해외", "바우처", "컨설팅", "기술", "기술개발", "개발",
    "연구", "연구개발", "r&d", "사업화", "사업화지원", "판로", "마케팅", "홍보", "일자리",
    "고용", "청년", "여성", "장애인", "친환경", "녹색제품", "공공구매", "구매", "조달",
    "제품", "규정", "절차", "중소벤처", "기업지원", "보증", "융자지원", "정책금융",
    "스마트", "스마트공장", "보급", "확산", "제조", "제조혁신", "인공지능", "디지털",
}
_TRAILING_PARTICLES = re.compile(r"(?:에서|으로|까지|부터|에게|의|은|는|이|가|을|를|에|와|과|도|만|로)$")


class FooSourceProtocolError(ValueError):
    """FOO did not return the configured retrieval-only event contract."""


def is_general_policy_query(query: str) -> bool:
    """Return true only for a general query safe to appear in FOO retrieval logs."""
    normalized = " ".join(query.split())
    return bool(normalized) and not _PRIVATE_BUSINESS_QUERY.search(normalized)


def sanitize_foo_query(query: str, limit: int = 12) -> str:
    """Build an outbound query only from a small allowlist of generic policy terms."""
    selected: list[str] = []
    for raw_term in re.findall(r"[0-9a-zA-Z가-힣&]+", query.lower()):
        term = _TRAILING_PARTICLES.sub("", raw_term)
        if term in _POLICY_TERMS and term not in selected:
            selected.append(term)
        if len(selected) >= limit:
            break
    return " ".join(selected)


def load_demo_notices(root: Path | None = None) -> list[dict[str, Any]]:
    notices: list[dict[str, Any]] = []
    for path in sorted((root or NOTICE_ROOT).glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, list):
            raise ValueError(f"notice fixture must be a list: {path}")
        for item in payload:
            if not item.get("synthetic"):
                raise ValueError(f"demo notice must be explicitly synthetic: {path}")
            notices.append(item)
    return notices


def load_external_bizinfo_notices(root: Path | None = None) -> list[dict[str, Any]]:
    """Load downloaded bizinfo notices from external drive archive (read-only, cached)."""
    env_root = os.getenv("KR_LAW_RAG_EXTERNAL_NOTICE_ROOT")
    if env_root is not None and not env_root.strip():
        return []
    archive_root = Path(env_root) if env_root else (root or DEFAULT_EXTERNAL_BIZINFO_ROOT)
    if archive_root is None:
        return []
    cache_key = str(archive_root)
    if cache_key in _EXTERNAL_ARCHIVE_CACHE:
        return _EXTERNAL_ARCHIVE_CACHE[cache_key]
    cat_path = archive_root / "catalogue.json"
    if not cat_path.is_file():
        return []
    try:
        raw_cat = json.loads(cat_path.read_text(encoding="utf-8"))
        items = raw_cat.get("notices", []) if isinstance(raw_cat, dict) else []
    except Exception:
        return []
    req_by_id: dict[str, dict[str, Any]] = {}
    req_path = archive_root / "required_documents_structured.jsonl"
    if req_path.is_file():
        try:
            with req_path.open("r", encoding="utf-8") as fh:
                for line in fh:
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    nid = row.get("notice_id")
                    if isinstance(nid, str) and nid:
                        req_by_id[nid] = row
        except Exception:
            pass
    indexed: list[dict[str, Any]] = []
    for row in items:
        nid = str(row.get("id") or "").strip()
        title = str(row.get("title") or "").strip()
        if not nid or not title:
            continue
        ministry = str(row.get("ministry") or "").strip()
        agency = str(row.get("agency") or "").strip()
        issuer = " · ".join(p for p in (ministry, agency) if p) or "기업마당(bizinfo) 수집 공고"
        start_at = str(row.get("start_at") or row.get("posted_at") or "2025-01-01")[:10]
        end_at = str(row.get("end_at") or "2026-12-31")[:10]
        category = str(row.get("category") or "지원사업").strip()
        req = req_by_id.get(nid) or {}
        applicants = [str(a).strip() for a in (req.get("applicant_types") or []) if str(a).strip()]
        docs = [str(d.get("name") or "").strip() for d in (req.get("documents") or []) if isinstance(d, dict) and str(d.get("name") or "").strip()]
        ev_quotes = [str(d.get("evidence_quote") or "").strip() for d in (req.get("documents") or []) if isinstance(d, dict) and str(d.get("evidence_quote") or "").strip()]
        target_str = ", ".join(applicants[:4]) if applicants else "공고문 지원대상 요건 충족 중소기업·소상공인"
        doc_str = ", ".join(docs[:6]) if docs else "사업신청서, 사업계획서 등 공고문 명시 제출서류"
        quote_parts = [
            f"[수집 공고 원문] {title} ({issuer})",
            f"지원대상·신청자격: {target_str}.",
            f"접수기간: {start_at} ~ {end_at}.",
            f"필수 제출서류: {doc_str}.",
        ]
        if ev_quotes:
            quote_parts.append(f"원문 발췌: {ev_quotes[0][:120]}")
        quote = " ".join(quote_parts)[:400]
        indexed.append({
            "id": nid,
            "source_family": "MUNICIPAL_NOTICE",
            "municipality_id": "city-demo",
            "issuer": f"{issuer} (외장하드 수집 공고)",
            "title": title,
            "revision": str(row.get("year") or "2025"),
            "announced_at": str(row.get("posted_at") or start_at)[:10],
            "effective_from": start_at,
            "effective_to": end_at,
            "approval_status": "APPROVED",
            "rights_status": "APPROVED",
            "verification_level": "EXTERNAL_BIZINFO_ARCHIVE",
            "section": f"{category} · 신청대상·제출서류",
            "page": 1,
            "quote": quote,
            "keywords": [category, ministry, agency],
            "original_url": row.get("url"),
            "synthetic": False,
            "has_structured_docs": bool(docs),
            "year_num": int(row.get("year") or 2025),
        })
    _EXTERNAL_ARCHIVE_CACHE[cache_key] = indexed
    return indexed


def search_external_bizinfo_notices(
    query: str,
    municipality_id: str = "city-demo",
    limit: int = 5,
    root: Path | None = None,
) -> list[dict[str, Any]]:
    notices = load_external_bizinfo_notices(root)
    if not notices:
        return []
    query_terms = _notice_topics(query)
    if not query_terms:
        return []
    q_norm = re.sub(r"\s+", "", query.lower())
    ranked: list[tuple[tuple[int, int, int, int, str], dict[str, Any]]] = []
    for item in notices:
        title_lower = item["title"].lower()
        title_norm = re.sub(r"\s+", "", title_lower)
        quote_lower = item["quote"].lower()
        title_hits = sum(1 for term in query_terms if term in title_lower or term in title_norm)
        body_hits = sum(1 for term in query_terms if term in quote_lower)
        overlap = title_hits * 3 + body_hits
        if overlap <= 0 or title_hits == 0:
            continue
        exact_phrase = 1 if any(len(term) >= 3 and term in title_norm for term in query_terms) else 0
        key = (
            title_hits,
            exact_phrase,
            1 if item.get("has_structured_docs") else 0,
            int(item.get("year_num") or 2025),
            item["id"],
        )
        ranked.append((key, item))
    ranked.sort(key=lambda pair: (-pair[0][0], -pair[0][1], -pair[0][2], -pair[0][3], pair[0][4]))
    return [MunicipalNoticeAdapter._public_notice(item) for _, item in ranked[:limit]]


class MunicipalNoticeAdapter:
    """Search an independently scoped municipal notice fixture/source pack."""

    def __init__(self, notices: list[dict[str, Any]] | None = None, *, include_external: bool = False):
        self._custom_notices = notices is not None
        self.notices = notices if notices is not None else load_demo_notices()
        self.include_external = bool(include_external and notices is None)

    def has_duplicate_ids(self, municipality_id: str) -> bool:
        counts = Counter(
            notice["id"] for notice in self.notices
            if notice.get("source_family") == "MUNICIPAL_NOTICE"
            and notice.get("municipality_id") == municipality_id
            and isinstance(notice.get("id"), str) and notice["id"].strip()
        )
        return any(count > 1 for count in counts.values())

    def search(
        self,
        query: str,
        municipality_id: str,
        as_of: str,
        limit: int = 5,
        *,
        include_external: bool | None = None,
    ) -> list[dict[str, Any]]:
        if self.has_duplicate_ids(municipality_id):
            return []
        on = date.fromisoformat(as_of)
        query_terms = _notice_topics(query)
        ranked: list[tuple[int, dict[str, Any]]] = []
        for notice in self.notices:
            if notice.get("source_family") != "MUNICIPAL_NOTICE":
                continue
            if notice.get("municipality_id") != municipality_id:
                continue
            if not isinstance(notice.get("id"), str) or not notice["id"].strip():
                continue
            if notice.get("approval_status") != "APPROVED":
                continue
            if notice.get("rights_status") not in {"SYNTHETIC_ONLY", "APPROVED"}:
                continue
            try:
                starts = date.fromisoformat(notice["effective_from"])
                ends = date.fromisoformat(notice["effective_to"]) if notice.get("effective_to") else None
            except (KeyError, TypeError, ValueError):
                continue
            if starts > on or (ends and ends < on):
                continue
            if not quote_supports_requested_fact(query, notice.get("quote")):
                continue
            searchable = _notice_topics(" ".join((
                notice.get("title", ""),
                notice.get("section", ""),
                notice.get("quote", ""),
                " ".join(notice.get("keywords", [])),
            )))
            # Compound subjects such as 창업기업/초기창업기업 may share the
            # same business noun; generic 신청/대상 cannot establish a match.
            overlap = sum(any(term in candidate for candidate in searchable) for term in query_terms)
            if overlap:
                ranked.append((overlap, notice))
        ranked.sort(key=lambda pair: (-pair[0], pair[1].get("id", "")))
        results = [self._public_notice(item) for _, item in ranked[:limit]]
        use_external = self.include_external if include_external is None else (bool(include_external) and not self._custom_notices)
        if use_external and len(results) < limit:
            seen_ids = {r["id"] for r in results}
            ext = search_external_bizinfo_notices(query, municipality_id=municipality_id, limit=limit)
            for item in ext:
                if item["id"] not in seen_ids and len(results) < limit:
                    seen_ids.add(item["id"])
                    results.append(item)
        return results

    @staticmethod
    def _public_notice(notice: dict[str, Any]) -> dict[str, Any]:
        fields = (
            "id", "source_family", "municipality_id", "issuer", "title", "revision",
            "announced_at", "effective_from", "effective_to", "approval_status",
            "verification_level", "section", "page", "quote", "original_url", "synthetic",
        )
        return {key: notice.get(key) for key in fields}


class _NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


class FooRagAdapter:
    """Optional loopback-only FOO retrieval adapter; generated answer events are rejected."""

    def __init__(
        self,
        base_url: str | None = None,
        *,
        retrieval_only_confirmed: bool = False,
        answer_bank_off_confirmed: bool = False,
        public_corpus_confirmed: bool = False,
        timeout: float = FOO_TIMEOUT_SECONDS,
    ):
        self.base_url = self._validated_base_url(base_url) if base_url else None
        self.retrieval_only_confirmed = retrieval_only_confirmed
        self.answer_bank_off_confirmed = answer_bank_off_confirmed
        self.public_corpus_confirmed = public_corpus_confirmed
        self.timeout = min(max(float(timeout), 0.1), FOO_TIMEOUT_SECONDS)
        self.configuration_error: str | None = None

    @staticmethod
    def _validated_base_url(value: str) -> str:
        parsed = urlparse(value)
        if (
            parsed.scheme != "http"
            or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
            or parsed.port is None
            or parsed.path not in {"", "/"}
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("FOO RAG must use an explicit loopback HTTP origin without credentials or path")
        return f"http://{parsed.netloc}"

    @classmethod
    def from_environment(cls) -> "FooRagAdapter":
        options = {
            "retrieval_only_confirmed": os.getenv("FOO_RAG_RETRIEVAL_ONLY_CONFIRMED", "").lower() == "true",
            "answer_bank_off_confirmed": os.getenv("FOO_RAG_ANSWER_BANK_OFF_CONFIRMED", "").lower() == "true",
            "public_corpus_confirmed": os.getenv("FOO_RAG_PUBLIC_CORPUS_CONFIRMED", "").lower() == "true",
        }
        try:
            return cls(os.getenv("FOO_RAG_BASE_URL") or None, **options)
        except ValueError:
            adapter = cls(None, **options)
            adapter.configuration_error = "INVALID_ENDPOINT"
            return adapter

    @property
    def enabled(self) -> bool:
        return bool(
            self.base_url
            and self.retrieval_only_confirmed
            and self.answer_bank_off_confirmed
            and self.public_corpus_confirmed
        )

    def status(self) -> dict[str, str]:
        if not self.enabled:
            result = {"status": "DISABLED", "source_family": "FOO_KNOWLEDGE"}
            if self.configuration_error:
                result["configuration_error"] = self.configuration_error
            return result
        return {"status": "CONFIGURED", "source_family": "FOO_KNOWLEDGE"}

    def search(self, query: str) -> dict[str, Any]:
        if not self.enabled:
            result = {"status": "DISABLED", "items": [], "message": "FOO 읽기 연결은 기본 비활성입니다."}
            if self.configuration_error:
                result["configuration_error"] = self.configuration_error
            return result
        if not is_general_policy_query(query):
            return {"status": "SKIPPED_PRIVATE_QUERY", "items": [], "message": "기업별 수치나 상황이 포함되어 FOO 조회를 생략했습니다."}
        safe_query = sanitize_foo_query(query)
        if not safe_query:
            return {"status": "SKIPPED_UNSUPPORTED_QUERY", "items": [], "message": "일반 정책 키워드를 확인할 수 없어 FOO 조회를 생략했습니다."}
        try:
            request_url = f"{self.base_url}/api/search?{urlencode({'q': safe_query, 'dev': 'false', 'agent': 'false', 'clarify': 'false'})}"
            request = Request(request_url, headers={"Accept": "text/event-stream"}, method="GET")
            opener = build_opener(ProxyHandler({}), _NoRedirectHandler())
            with opener.open(request, timeout=self.timeout) as response:
                content_type = response.headers.get("Content-Type", "").lower()
                if "text/event-stream" not in content_type:
                    raise FooSourceProtocolError("FOO response was not an event stream")
                body = response.read(MAX_FOO_RESPONSE_BYTES + 1)
            if len(body) > MAX_FOO_RESPONSE_BYTES:
                raise FooSourceProtocolError("FOO response exceeded the size limit")
            items = parse_foo_retrieval_stream(body.decode("utf-8", errors="replace"))
            return {
                "status": "READY" if items else "NO_SOURCE",
                "items": items,
                "message": "FOO 원문 후보이며 지자체 공고의 요건을 대체하지 않습니다." if items else "일반 정책 참고자료를 찾지 못했습니다.",
            }
        except (OSError, HTTPError, URLError, TimeoutError, UnicodeError, FooSourceProtocolError, ValueError):
            return {"status": "UNAVAILABLE", "items": [], "message": "FOO 검색을 확인할 수 없습니다. 지자체 공고와 별도로 표시합니다."}


def parse_foo_retrieval_stream(payload: str) -> list[dict[str, Any]]:
    """Extract source metadata only from a configured retrieval-only FOO SSE response."""
    chunks: list[dict[str, Any]] = []
    confirmed_retrieval_mode = False
    completed = False
    no_results = False
    faithfulness_seen = False
    abstain = False
    for block in payload.replace("\r\n", "\n").split("\n\n"):
        event_name = "message"
        data_lines: list[str] = []
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].lstrip())
        if not data_lines:
            continue
        data = "\n".join(data_lines)
        if event_name == "phase":
            phase = data.strip().strip('"').lower()
            if phase not in {"retrieving", "searching", "retrieval", "reranking"}:
                raise FooSourceProtocolError("FOO phase was not a recognized retrieval phase")
        elif event_name == "faithfulness":
            if faithfulness_seen:
                raise FooSourceProtocolError("FOO repeated its faithfulness decision")
            try:
                faithfulness = json.loads(data)
            except json.JSONDecodeError as exc:
                raise FooSourceProtocolError("FOO faithfulness event was malformed") from exc
            if not isinstance(faithfulness, dict) or not isinstance(faithfulness.get("abstain"), bool):
                raise FooSourceProtocolError("FOO faithfulness event had no abstention decision")
            faithfulness_seen = True
            abstain = faithfulness["abstain"]
        elif event_name in {"evidence", "enriched"}:
            # FOO sends these in retrieval-only mode too; only `meta` source chunks are exposed.
            continue
        elif event_name == "error":
            try:
                error = json.loads(data)
            except json.JSONDecodeError as exc:
                raise FooSourceProtocolError("FOO error event was malformed") from exc
            if not isinstance(error, dict) or error.get("code") != "no_results":
                raise FooSourceProtocolError("FOO returned an unexpected error")
            no_results = True
        elif event_name == "done":
            completed = True
        elif event_name not in {"meta", "fallback"}:
            raise FooSourceProtocolError("FOO returned an unrecognized content event")
        if event_name == "meta":
            try:
                envelope = json.loads(data)
            except json.JSONDecodeError as exc:
                raise FooSourceProtocolError("FOO metadata was malformed") from exc
            raw_chunks = envelope.get("chunks") if isinstance(envelope, dict) else None
            if not isinstance(raw_chunks, list):
                raise FooSourceProtocolError("FOO metadata had no chunk list")
            for chunk in raw_chunks[:25]:
                if not isinstance(chunk, dict) or not isinstance(chunk.get("text"), str):
                    continue
                meta = chunk.get("meta") if isinstance(chunk.get("meta"), dict) else {}
                text = " ".join(chunk["text"].split())[:2000]
                if not text:
                    continue
                raw_title = str(meta.get("doc_name") or "FOO 정책 참고문서")[:200]
                title = "FOO 정책 참고문서" if "/" in raw_title or "\\" in raw_title else raw_title
                chunks.append({
                    "id": f"FOO:{len(chunks) + 1}",
                    "source_family": "FOO_KNOWLEDGE",
                    "title": title,
                    "section": str(meta.get("section") or "")[:160],
                    "published_at": str(meta.get("published_at") or "")[:32],
                    "page": meta.get("page_no") if isinstance(meta.get("page_no"), int) else None,
                    "quote": text,
                    "verification_level": "FOO_RETRIEVAL_CANDIDATE",
                    "synthetic": False,
                })
        elif event_name == "fallback":
            try:
                fallback = json.loads(data)
            except json.JSONDecodeError as exc:
                raise FooSourceProtocolError("FOO retrieval mode marker was malformed") from exc
            confirmed_retrieval_mode = (
                isinstance(fallback, dict)
                and fallback.get("mode") == "retrieval_only"
                and fallback.get("reason") == "configured"
            )
    if no_results:
        if completed and not chunks:
            return []
        raise FooSourceProtocolError("FOO no-results event conflicted with its payload")
    if not confirmed_retrieval_mode or not completed or not faithfulness_seen:
        raise FooSourceProtocolError("FOO did not confirm configured retrieval-only mode")
    return [] if abstain else chunks


class ProgramSourceService:
    """Return municipal and FOO evidence independently; never merge their ranking."""

    AUTHORITY_RULE = "지자체 원공고가 해당 사업의 자격·기한·필수서류 기준입니다. FOO는 일반 정책 참고이며 두 출처를 자동 병합하지 않습니다."

    def __init__(self, municipal: MunicipalNoticeAdapter, foo: FooRagAdapter | Any, *, include_external: bool = False):
        self.municipal = municipal
        self.foo = foo
        self.include_external = include_external

    @classmethod
    def from_environment(cls) -> "ProgramSourceService":
        return cls(MunicipalNoticeAdapter(), FooRagAdapter.from_environment(), include_external=True)

    def answer(self, question: str, municipality_id: str, as_of: str) -> dict[str, Any]:
        local_conflict = self.municipal.has_duplicate_ids(municipality_id)
        if isinstance(self.municipal, MunicipalNoticeAdapter):
            local_items = self.municipal.search(question, municipality_id, as_of, include_external=self.include_external)
        else:
            local_items = self.municipal.search(question, municipality_id, as_of)
        local = {
            "status": "SOURCE_CONFLICT" if local_conflict else "READY" if local_items else "NO_SOURCE",
            "source_family": "MUNICIPAL_NOTICE",
            "label": "지자체 공고",
            "items": local_items,
            **({"message": "지자체 공고 ID가 중복되어 검색을 보류했습니다. 공고 담당자가 원문과 ID를 확인해 주세요."} if local_conflict else {}),
            **({"message": "현재 승인된 지자체 공고의 인용문에서 이 질문의 직접 근거를 찾지 못했습니다."}
               if not local_conflict and not local_items else {}),
        }
        if not is_general_policy_query(question):
            foo = {
                "status": "SKIPPED_PRIVATE_QUERY",
                "source_family": "FOO_KNOWLEDGE",
                "label": "FOO 정책 지식",
                "items": [],
                "message": "기업별 정보가 포함될 수 있어 FOO 조회를 생략했습니다.",
            }
        else:
            safe_query = sanitize_foo_query(question)
            if safe_query:
                foo_result = self.foo.search(safe_query)
            else:
                foo_result = {
                    "status": "SKIPPED_UNSUPPORTED_QUERY",
                    "items": [],
                    "message": "일반 정책 키워드를 확인할 수 없어 FOO 조회를 생략했습니다.",
                }
            foo = {
                **foo_result,
                "source_family": "FOO_KNOWLEDGE",
                "label": "FOO 정책 지식",
            }
        return {
            "status": "SOURCE_REVIEW_REQUIRED" if local_conflict else "READY_FOR_REVIEW" if local_items else "NO_LOCAL_NOTICE",
            "municipality_id": municipality_id,
            "as_of": as_of,
            "municipal_notices": local,
            "foo_knowledge": foo,
            "authority_rule": self.AUTHORITY_RULE,
            "assistant_message": (
                "지자체 공고 ID가 중복되어 검색을 보류했습니다. 담당자가 원문과 ID를 확인하기 전에는 문의 요건을 답하지 마세요."
                if local_conflict else "공고 원문 후보를 찾았습니다. 기업 문의 답변은 원문과 담당자 확인 후 작성해 주세요."
                if local_items else "이 지자체의 현재 승인 공고에서 근거를 찾지 못했습니다. FOO 참고자료만으로 공고 자격이나 제출요건을 답하지 마세요."
            ),
            "review_state": "HUMAN_REVIEW_REQUIRED",
        }

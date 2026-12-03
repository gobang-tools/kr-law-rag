"""Everyday words for the words one statute uses, applied only while that statute is searched (2026-11-02).

Unlike ``search.ALIASES`` (applied to every pack and to quotes), an entry here widens the asker's
words only inside ``_ranked_sources`` for the listed packs, so 임대 can mean 대부 in 공유재산법 without
touching a lease clause anywhere else. It never changes the question vector or the topic gates.
Each legal term must appear in a listed pack's text (tests/test_domain_aliases.py). Off unless
KR_LAW_RAG_DOMAIN_ALIASES=1 (design §9c-7, plan Task 5).
"""
from __future__ import annotations

import os
import re

GOODS = frozenset({"law-local-goods", "decree-local-goods"})
NATIONAL_CONTRACT = frozenset({"law-national-contract", "decree-national-contract"})
LOCAL_CONTRACT = frozenset({"law-local-contract", "decree-local-contract"})
CONTRACT = NATIONAL_CONTRACT | LOCAL_CONTRACT
# The 시행규칙 and the two 계약예규 that use the statutes' own words (lever E, 2026-11-08).
CONTRACT_WIDE = CONTRACT | frozenset({"rule-national-contract", "rule-contract-execution", "rule-service-contract-terms"})
DISCLOSURE = frozenset({"law-info-disclosure", "rule-info-disclosure"})
PETITIONS = frozenset({"law-civil-petitions", "decree-civil-petitions"})
SERVICE = frozenset({"law-national-service"})
OFFICIALS = frozenset({"law-national-public-officials"})
RECORDS = frozenset({"law-records", "decree-records"})

# everyday phrase -> (the statute's words, packs where they mean the same thing)
DOMAIN_ALIASES: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    # 공유재산: leasing a general property is 대부, using an administrative one is 사용허가.
    "임대": (frozenset({"대부"}), GOODS),
    "임대료": (frozenset({"대부료"}), GOODS),
    "임대기간": (frozenset({"대부기간"}), GOODS),
    "임대계약": (frozenset({"대부계약"}), GOODS),
    "빌려주": (frozenset({"대부"}), GOODS),
    "기부": (frozenset({"기부채납"}), GOODS),
    "판매": (frozenset({"매각"}), GOODS),
    "무단점유": (frozenset({"변상금"}), GOODS),
    "무단 점유": (frozenset({"변상금"}), GOODS),
    "분납": (frozenset({"분할납부"}), GOODS),
    # 계약
    "입찰보증": (frozenset({"입찰보증금"}), CONTRACT),
    "계약보증": (frozenset({"계약보증금"}), CONTRACT),
    "하자보증": (frozenset({"하자보수보증금"}), CONTRACT),
    "하자": (frozenset({"하자보수"}), CONTRACT),
    "입찰 제한": (frozenset({"입찰 참가자격"}), CONTRACT),
    "입찰제한": (frozenset({"입찰 참가자격"}), CONTRACT),
    "부정당": (frozenset({"부정당업자"}), CONTRACT),
    "지연배상": (frozenset({"지체상금"}), CONTRACT),
    "유찰": (frozenset({"재공고입찰"}), CONTRACT),
    "견적": (frozenset({"견적서"}), CONTRACT),
    # 계약 — everyday forms taken from the 7B paraphrases of retired set 7 (2026-11-08 night, lever E).
    "렌털": (frozenset({"임차"}), CONTRACT_WIDE),
    "렌탈": (frozenset({"임차"}), CONTRACT_WIDE),
    "예상 비용": (frozenset({"추정가격"}), CONTRACT_WIDE),
    "예상 금액": (frozenset({"추정가격"}), CONTRACT_WIDE),
    "예상 가격": (frozenset({"추정가격"}), CONTRACT_WIDE),
    "물가 상승": (frozenset({"물가변동"}), CONTRACT_WIDE),
    "물가 상승분": (frozenset({"물가변동"}), CONTRACT_WIDE),
    "물가 인상": (frozenset({"물가변동"}), CONTRACT_WIDE),
    "물가가 올라": (frozenset({"물가변동"}), CONTRACT_WIDE),
    "물가가 올라서": (frozenset({"물가변동"}), CONTRACT_WIDE),
    "물가가 올랐을": (frozenset({"물가변동"}), CONTRACT_WIDE),
    "물가 오른": (frozenset({"물가변동"}), CONTRACT_WIDE),
    "빼야": (frozenset({"공제"}), CONTRACT_WIDE),
    "검사 기간": (frozenset({"검사기간"}), CONTRACT_WIDE),
    "여러 해에 걸쳐": (frozenset({"장기계속계약"}), CONTRACT_WIDE),
    "바로 계약": (frozenset({"수의계약"}), CONTRACT_WIDE),
    "안 내도": (frozenset({"면제"}), CONTRACT_WIDE),
    "제재": (frozenset({"입찰 참가자격"}), CONTRACT_WIDE),
    "하청": (frozenset({"하도급"}), CONTRACT_WIDE),
    "하청업체": (frozenset({"하도급"}), CONTRACT_WIDE),
    "바꿔도": (frozenset({"변경"}), CONTRACT_WIDE),
    "바꿀": (frozenset({"변경"}), CONTRACT_WIDE),
    "바꾸는": (frozenset({"변경"}), CONTRACT_WIDE),
    "같이 입찰": (frozenset({"공동계약"}), CONTRACT_WIDE),
    "취소": (frozenset({"해제", "해지"}), CONTRACT_WIDE),
    # 정보공개
    "공개 청구": (frozenset({"정보공개 청구"}), DISCLOSURE),
    "비공개": (frozenset({"비공개 대상 정보"}), DISCLOSURE),
    "부분공개": (frozenset({"부분 공개"}), DISCLOSURE),
    "공개 수수료": (frozenset({"비용"}), DISCLOSURE),
    "공개 거부": (frozenset({"비공개"}), DISCLOSURE),
    # 민원
    "같은 민원": (frozenset({"반복", "중복"}), PETITIONS),
    "반복민원": (frozenset({"반복"}), PETITIONS),
    "민원 기한": (frozenset({"처리기간"}), PETITIONS),
    "다른 기관": (frozenset({"이송"}), PETITIONS),
    # 복무·인사
    "휴가": (frozenset({"연가"}), SERVICE),
    "겸직": (frozenset({"영리 업무"}), SERVICE | OFFICIALS),
    "부업": (frozenset({"영리 업무"}), SERVICE | OFFICIALS),
    "정당 가입": (frozenset({"정당"}), OFFICIALS),
    # 기록물
    "문서 폐기": (frozenset({"폐기"}), RECORDS),
    "넘겨": (frozenset({"이관"}), RECORDS),
}

_PARTICLES = r"(?:은|는|이|가|을|를|의|에|에서|에게|으로|로|와|과|도|만|부터|까지)?"
# A noun used as a verb keeps the noun: 임대하려면, 임대해도, 임대했을 (never a glued noun like 임대료).
_VERB = r"(?:하|해|했|할|한|함|된|되|돼)[가-힣]*"


def enabled() -> bool:
    return os.getenv("KR_LAW_RAG_DOMAIN_ALIASES", "").strip() == "1"


def domain_terms(query: str, pack_id: str) -> set[str]:
    """The statute words an asker's everyday phrase stands for, inside ``pack_id`` only."""
    if not enabled():
        return set()
    found: set[str] = set()
    for phrase, (terms, packs) in DOMAIN_ALIASES.items():
        # A two-word phrase may follow a compound noun (정보공개 청구); a one-word phrase stands alone.
        before = "" if " " in phrase else r"(?<![가-힣])"
        if pack_id in packs and re.search(rf"{before}{re.escape(phrase)}(?:{_VERB}|{_PARTICLES}(?![가-힣]))", query):
            found |= terms
    return found

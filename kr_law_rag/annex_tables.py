"""Official law.go.kr annex tables (별표) and fail-closed number-unit verification.

Every table shown on a reference card or evidence row must trace
back to either a registered annex PDF/text in the pack (``tables.json``) or a
named clause's ``quote`` in ``sources.json``. All number-unit thresholds and
required annex labels are verified against the verbatim source text at startup
so silently edited or outdated amounts cannot load.
"""

from __future__ import annotations

import re
from typing import Any

REFERENCE_TABLE_FIELDS = (
    "id",
    "annex",
    "source_id",
    "revised_on",
    "title",
    "columns",
    "rows",
    "note",
)

_NUM_UNIT_RE = re.compile(
    r"(?:"
    r"[0-9]+(?:,[0-9]{3})*\s*분의\s*[0-9]+(?:,[0-9]{3})*"
    r"|[0-9]+\s*/\s*[0-9]+"
    r"|[0-9]+(?:\.[0-9]+)?억\s*[0-9]+(?:\.[0-9]+)?(?:천만|백만|만)원"
    r"|(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+(?:\.[0-9]+)?)\s*"
    r"(?:만\s*km|km|GB|억원|천만원|백만원|만원|원|퍼센트|%|년|개월|일|시간|분|장|편|롤|컷|건|명|인|배)"
    r")",
    re.IGNORECASE,
)


def norm_text(text: str) -> str:
    """Collapse whitespace so line-wrapped PDF table text matches reliably."""
    return "".join(str(text).split())


def format_korean_revision_date(iso_date: str) -> str:
    """Turn ``YYYY-MM-DD`` into ``YYYY.M.D.`` as printed in law.go.kr PDFs."""
    year, month, day = (int(part) for part in iso_date.split("-", 2))
    return f"{year}.{month}.{day}."


def extract_number_units(text: str) -> list[str]:
    """Return deduplicated normalized number+unit tokens from ``text``."""
    seen: list[str] = []
    for match in _NUM_UNIT_RE.finditer(text or ""):
        token = norm_text(match.group(0))
        if token not in seen:
            seen.append(token)
    return seen


def _contains_token(compact_source: str, token: str) -> bool:
    pattern = r"(?:^|[^0-9,])" + re.escape(token)
    if token[-1].isdigit():
        pattern += r"(?:$|[^0-9])"
    return re.search(pattern, compact_source) is not None


def verify_number_units_in_text(
    texts: list[str],
    source_text: str,
    *,
    label: str = "table",
) -> list[str]:
    """Ensure every number+unit token in ``texts`` exists verbatim in ``source_text``."""
    compact = norm_text(source_text)
    problems: list[str] = []
    for text in texts:
        for token in extract_number_units(text):
            if not _contains_token(compact, token):
                problems.append(f"{label} number/unit missing from source text: {token}")
    return problems


def table_text_items(table: dict[str, Any]) -> list[str]:
    """Flatten display strings of a table whose numeric claims require verification."""
    items: list[str] = []
    if table.get("title"):
        items.append(str(table["title"]))
    for col in table.get("columns") or []:
        items.append(str(col))
    for row in table.get("rows") or []:
        for cell in row:
            items.append(str(cell))
    if table.get("note"):
        items.append(str(table["note"]))
    return items


def verify_reference_table_against_text(
    table: dict[str, Any],
    annex_text: str,
) -> list[str]:
    """Verify annex header, revision date, required labels, and every number+unit."""
    compact = norm_text(annex_text)
    problems: list[str] = []
    annex_name = norm_text(table.get("annex", ""))
    if not annex_name or annex_name not in compact:
        problems.append(f"annex header missing: {table.get('annex')}")
    revised_on = str(table.get("revised_on") or "")
    try:
        kr_date = format_korean_revision_date(revised_on)
    except ValueError:
        problems.append(f"invalid revised_on: {revised_on}")
        kr_date = ""
    if kr_date and kr_date not in compact:
        problems.append(f"revision date not found: {kr_date}")
    for req in table.get("required_labels") or []:
        if norm_text(req) not in compact:
            problems.append(f"required label missing: {req}")
    problems.extend(
        verify_number_units_in_text(
            table_text_items(table),
            annex_text,
            label=str(table.get("id") or annex_name or "annex"),
        )
    )
    return problems


def public_reference_table(table: dict[str, Any]) -> dict[str, Any]:
    """Allowlisted projection of a verified reference table sent to API clients."""
    return {
        key: table[key]
        for key in REFERENCE_TABLE_FIELDS
        if key in table and table[key] is not None
    }


SECRETARIAT_ANNEX_SPECS: dict[str, dict[str, Any]] = {
    "decree-anti-graft": {
        "annexes": {
            "별표 1": {"name": "annex1", "source_id": "LAW-012661-별표1"},
            "별표 2": {"name": "annex2", "source_id": "LAW-012661-별표2"},
        },
        "reference_tables": {
            "anti-graft-gifts": {
                "id": "anti-graft-gifts",
                "annex": "별표 1",
                "source_id": "LAW-012661-별표1",
                "revised_on": "2024-08-27",
                "title": "음식물·경조사비·선물 등의 가액 범위 (청탁금지법 시행령 별표 1)",
                "columns": ["구분", "가액 범위", "세부 기준·합산 제한"],
                "rows": [
                    ["음식물", "5만원", "식사·다과·주류·음료 등 제공자와 함께 하는 음식물"],
                    ["경조사비(축의금·조의금)", "5만원", "화환·조화와 함께 받을 때 합산 10만원(각 가액 범위 초과 불가)"],
                    ["경조사비(화환·조화)", "10만원", "축의금·조의금을 대신하는 화환·조화"],
                    ["선물(일반 물품·상품권)", "5만원", "금전·유가증권 및 금액상품권(백화점·온누리·지역사랑·문화상품권 등) 제외"],
                    [
                        "선물(농수산물·가공품)",
                        "15만원(설날·추석 기간 30만원)",
                        "원료·재료 50퍼센트 초과 가공품·동 상품권(제17조제2항 기간 30만원)",
                    ],
                    [
                        "2가지 이상 함께 수수 시",
                        "함께 받은 항목 중 가장 높은 금액",
                        "음식물·경조사비·선물 각 호의 가액 범위를 각각 초과 불가",
                    ],
                ],
                "note": "원활한 직무수행·사교·의례·부조 목적 예외 한도(개정 2024. 8. 27.). 소속 기관 행동강령 기준이 더 엄격하면 기관 기준 우선.",
                "required_labels": ["음식물", "경조사비", "화환ㆍ조화", "농수산가공품", "금액상품권은제외한다"],
            },
            "external-lecture-caps": {
                "id": "external-lecture-caps",
                "annex": "별표 2",
                "source_id": "LAW-012661-별표2",
                "revised_on": "2026-06-30",
                "title": "외부강의등 사례금 상한액 (청탁금지법 시행령 별표 2)",
                "columns": ["공직자등 구분", "상한액", "적용 기준"],
                "rows": [
                    [
                        "가목: 공무원·공직유관단체 임직원 등",
                        "40만원",
                        "강의 등 1시간당·기고 1건당; 1시간 초과 총액은 1시간 상한액의 100분의 150 초과 불가",
                    ],
                    [
                        "나목: 각급 학교·언론사·출연연구기관 임직원 등",
                        "100만원",
                        "강의 등 1시간당·기고 1건당(가목 겸직·해당자는 가목 적용)",
                    ],
                    ["다목: 국제기구·외국기관 등 지급", "지급기준에 따름", "사례금을 지급하는 자의 지급기준 적용"],
                    [
                        "여비(교통비·숙박비·식비)",
                        "사례금 불포함(실비수준)",
                        "소속기관에서 여비를 지급받지 못한 경우 여비 규정 기준 내 실비수준 제외",
                    ],
                ],
                "note": "강의료·원고료·출연료 등 명목 불문 일체 포함(개정 2026. 6. 30.). 소속 기관 행동강령이 더 엄격하면 기관 기준 우선.",
                "required_labels": ["외부강의등사례금상한액", "40만원", "100만원", "100분의150", "실비수준"],
            },
        },
    },
    "law-official-vehicles": {
        "annexes": {
            "별표": {"name": "annex", "source_id": "LAW-002525-별표"},
        },
        "reference_tables": {
            "official-vehicles-criteria": {
                "id": "official-vehicles-criteria",
                "annex": "별표",
                "source_id": "LAW-002525-별표",
                "revised_on": "2024-07-02",
                "title": "차량의 용도·규모·배정대상 및 관리·운행 기준 (공무용 차량 관리 규정 별표)",
                "columns": ["용도", "규모", "배정대상", "최단운행연한·최단주행거리"],
                "rows": [
                    [
                        "승용(일반업무)",
                        "대형·중형·소형 및 경형",
                        "각급 행정기관",
                        "조달청장 내용연수 / 최단주행거리 12만km 이상",
                    ],
                    [
                        "승용(전용)",
                        "대형·중형·소형 및 경형",
                        "장관·처장·장관급·차관·청장·차관급",
                        "최단주행거리 12만km 이상",
                    ],
                    [
                        "승합·화물 및 특수",
                        "대형·중형·소형 및 경형",
                        "각급 행정기관",
                        "조달청장 내용연수 / 최단주행거리 12만km 이상(승합 대형·특수 제외)",
                    ],
                ],
                "note": "일반업무 대형 승용은 최단주행거리를 초과한 전용 승용을 전환한 경우로 한정(별표 비고 2, 개정 2024. 7. 2.).",
                "required_labels": ["차량의용도", "최단운행연한", "최단주행거리", "12만km이상", "조달청", "내용연수"],
            },
        },
    },
    "decree-records": {
        "annexes": {
            "별표 1": {"name": "annex1", "source_id": "LAW-002254-별표1"},
        },
        "reference_tables": {
            "records-retention-periods": {
                "id": "records-retention-periods",
                "annex": "별표 1",
                "source_id": "LAW-002254-별표1",
                "revised_on": "2026-08-25",
                "title": "기록물 보존기간의 책정기준 (공공기록물법 시행령 별표 1)",
                "columns": ["보존기간", "주요 대상기록물 기준"],
                "rows": [
                    ["영구", "핵심 업무·신분·재산·권리·의무·역사·주요 정책·기관장 결재·연도별 업무계획 등 영구보존 필요 기록물"],
                    ["준영구", "관리대상 사망·폐지 시 소멸하되 30년 초과 장기보존 필요 기록물(재산권·관계 법령 시효 등)"],
                    ["30년", "주요업무·장·차관 등 고위직 기관장 결재·10년 초과 30년 이하 책임/시효·중요 시스템 기록물"],
                    ["10년", "주요업무·본부·국·실급 부서장 전결 일반사항·5년 초과 10년 이하 책임/시효 기록물"],
                    ["5년", "처리과 주요업무·기관 유지 일반 예산·회계·3년 초과 5년 이하 책임/시효 기록물"],
                    ["3년", "처리과 일상업무·1년 초과 3년 이하 참고/증명·증명서 발급·주간·월간·분기별 업무계획"],
                    ["1년", "증명가치 없는 단순·일상 업무·기관 내 지시공문·단순 자료요구·업무연락·단순 보고"],
                ],
                "note": "기록관리표·보존기간 책정표준에 따라 확정하며 기산일·이관·폐기 절차는 본문 단계 참조(개정 2026. 8. 25.).",
                "required_labels": ["기록물보존기간의책정기준", "영구", "준영구", "30년", "10년", "5년", "3년", "1년"],
            },
        },
    },
    "rule-info-disclosure": {
        "annexes": {
            "별표": {"name": "annex", "source_id": "LAW-006295-별표"},
        },
        "reference_tables": {
            "info-disclosure-fees": {
                "id": "info-disclosure-fees",
                "annex": "별표",
                "source_id": "LAW-006295-별표",
                "revised_on": "2021-06-23",
                "title": "정보공개 수수료 기준표 (정보공개법 시행규칙 별표)",
                "columns": ["공개대상", "공개방법", "수수료 기준"],
                "rows": [
                    ["문서·도면·사진 등", "열람", "1일 1시간 이내: 무료 / 1시간 초과 시 30분마다 1,000원"],
                    ["문서·도면·사진 등", "사본(종이출력물)", "A3 이상 300원(1장 초과마다 200원) / B4 이하 250원(1장 초과마다 150원)"],
                    [
                        "전자파일(문서·도면·사진 등)",
                        "열람 / 종이출력물",
                        "열람 1일 1시간 이내 무료(초과 30분마다 1,000원) / 출력 A3 이상 300원(초과 100원)·B4 이하 250원(초과 50원)",
                    ],
                    [
                        "전자파일(문서·도면·사진 등)",
                        "복제 / 변환",
                        "복제 무료(매체비용 별도) / 전자파일 변환 사본(종이출력물) 수수료의 1/2 (지움 작업 필요 시 동일)",
                    ],
                    ["전자파일(오디오·비디오자료)", "시청·청취 / 복제", "시청·청취 1편: 1,500원(30분 초과 시 10분마다 500원) / 복제 1GB마다 800원"],
                ],
                "note": "수수료 중 100원 단위 미만 금액은 계산하지 아니함(비고 3, 개정 2021. 6. 23.). 테이프·필름 등은 별표 원문 참조.",
                "required_labels": ["수수료(제7조관련)", "1일1시간이내", "1,000원", "1,500원", "800원", "100원단위미만금액은계산하지아니한다"],
            },
        },
    },
}

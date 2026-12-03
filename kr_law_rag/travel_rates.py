"""Domestic travel-expense rates from 공무원 여비 규정 별표 2 (개정 2026-06-30).

The numbers are transcribed from the annex PDF text that the pack bundles.
``verify_rates_against_text`` is the guard that every figure and label below
appears in that text; the loader runs it at start so a silently edited table
cannot ship. Nothing here decides eligibility or payment.
"""

from __future__ import annotations

from typing import Any

DOMESTIC_RATES_2026_06_30: dict[str, Any] = {
    "annex": "별표 2",
    "revised_on": "2026-06-30",
    "unit": "KRW",
    "grades": {
        "제1호": {
            "rail": "실비(특실)", "ship": "실비(1등급)", "air": "실비", "car": "실비",
            "daily_allowance": 25000, "meal": 25000,
            "lodging": {"kind": "actual"},
        },
        "제2호": {
            "rail": "실비(일반실)", "ship": "실비(2등급)", "air": "실비", "car": "실비",
            "daily_allowance": 25000, "meal": 25000,
            "lodging": {"kind": "actual_with_cap", "caps": {"서울특별시": 100000, "광역시": 80000, "그 밖의 지역": 70000}},
        },
    },
    "notes": {
        "4": "자가용 승용차를 이용하여 공무로 여행하는 경우의 운임은 철도운임 또는 버스운임으로 한다.",
        "5": "제2호 숙박비를 적용할 때 통합특별시는 종전의 전라남도 관할구역의 시ㆍ군 및 광주광역시를 기준으로 지급한다.",
        "6": "운임 및 숙박비의 할인이 가능한 경우에는 할인된 요금을 지급한다.",
    },
}

# Metropolitan cities for the 제2호 lodging cap. 통합특별시 keeps the former
# 광주광역시 area at the metropolitan cap (별표 2 비고 5).
METROPOLITAN_MARKERS = ("부산", "대구", "인천", "광주", "대전", "울산")


def _strip_unified_prefix(compact: str) -> str:
    for prefix in ("전남광주통합특별시", "전남광주특별시", "전남광주"):
        if compact.startswith(prefix):
            return compact[len(prefix):]
    return compact


def lodging_region(destination: str) -> str:
    compact = _strip_unified_prefix("".join(destination.split()))
    if compact.startswith("서울") or "서울특별시" in compact:
        return "서울특별시"
    if any(compact.startswith(marker) or f"{marker}광역시" in compact for marker in METROPOLITAN_MARKERS):
        return "광역시"
    return "그 밖의 지역"


def _amount(value: int) -> str:
    return f"{value:,}"


def verify_rates_against_text(rates: dict[str, Any], annex_text: str) -> list[str]:
    """Return mismatches between the structured table and the annex PDF text (empty = consistent)."""
    compact = "".join(annex_text.split())
    problems: list[str] = []
    if rates["revised_on"].replace("-", ". ").replace(". 0", ". ") not in annex_text.replace("개정 ", "") and "2026.6.30." not in compact:
        problems.append("revision date not found")
    for grade, row in rates["grades"].items():
        if grade not in compact:
            problems.append(f"{grade} missing")
        for key in ("daily_allowance", "meal"):
            if _amount(row[key]) not in annex_text:
                problems.append(f"{grade} {key} {row[key]} missing")
        caps = row["lodging"].get("caps", {})
        for region, cap in caps.items():
            if "".join(region.split()) not in compact or _amount(cap) not in annex_text:
                problems.append(f"{grade} lodging cap {region} {cap} missing")
        for key in ("rail", "ship"):
            label = row[key].replace("실비", "")
            if label and "".join(label.split()) not in compact:
                problems.append(f"{grade} {key} label {row[key]} missing")
    return problems


# 별표 1 여비 지급 구분표(개정 2026-09-29), 제1호 가~라목. ``terms`` are the
# literal words from the annex that may suggest 제1호; a position that matches
# none of them is shown as 제2호 by exclusion, never as a certainty.
GRADE_TABLE_2026_09_29: dict[str, Any] = {
    "annex": "별표 1",
    "revised_on": "2026-09-29",
    "items": {
        "가": {
            "text": "대통령, 국무총리, 부총리, 감사원장, 국무위원, 검찰총장, 통상교섭본부장, 공무원보수규정 별표 12 비고 제1호나목을 적용받는 총장, 대장, 그 밖에 국무위원 상당 보수를 받는 공무원",
            "terms": ["대통령", "국무총리", "부총리", "감사원장", "국무위원", "검찰총장", "통상교섭본부장", "대장"],
        },
        "나": {
            "text": "인사혁신처장, 법제처장, 식품의약품안전처장, 과학기술혁신본부장, 차관, 14등급의 직위에 임용된 외무공무원, 중대범죄수사청장, 치안총감, 소방총감, 중장, 그 밖에 차관 상당 보수를 받는 공무원",
            "terms": ["인사혁신처장", "법제처장", "식품의약품안전처장", "과학기술혁신본부장", "차관", "중대범죄수사청장", "치안총감", "소방총감", "중장"],
        },
        "다": {
            "text": "13등급부터 12등급까지의 직위에 임용된 외무공무원, 공소청법 제29조 각 호의 검사 및 10호봉 이상의 검사, 10호봉 이상의 헌법연구관, 1급 중대범죄수사청수사관, 치안정감, 소방정감, 별표 12 비고 제1호가목을 적용받는 총장, 대학교의 부총장, 대학원장, 대학교의 학장ㆍ처장ㆍ기획연구실장ㆍ교양과정부장, 한국교원대학교 교수부장, 한국예술종합학교 원장ㆍ처장, 소장ㆍ준장, 고위(감사)공무원단 가등급 직위에 임용된 공무원, 1급 공무원, 1급 상당 보수를 받는 공무원, 연봉등급 1호 일반임기제공무원, 임용등급 가급 전문임기제공무원(실장급 직위)",
            "terms": ["치안정감", "소방정감", "부총장", "대학원장", "교수부장", "소장", "준장", "가등급", "1급"],
        },
        "라": {
            "text": "11등급부터 9등급까지(국장급만 해당한다)의 직위에 임용된 외무공무원, 9호봉 이하의 검사, 9호봉 이하의 헌법연구관, 헌법연구관보, 2급ㆍ3급 중대범죄수사청수사관, 치안감ㆍ경무관, 소방감ㆍ소방준감, 대학 및 전문대학의 교수ㆍ부교수, 교육부 본부 및 국가교육위원회의 장학관 및 교육연구관, 시ㆍ도 교육청의 국장인 장학관, 교육지원청의 교육장, 초ㆍ중ㆍ고등학교의 교장, 대령ㆍ중령, 고위(감사)공무원단 나등급 직위에 임용된 공무원, 2급 및 3급(국장급만 해당한다) 공무원 및 그에 상당하는 보수를 받는 공무원, 연봉등급 2호 또는 3호 일반임기제공무원, 임용등급 가급 전문임기제공무원(국장급 직위)",
            "terms": ["헌법연구관보", "치안감", "경무관", "소방감", "소방준감", "부교수", "교수", "장학관", "교육연구관", "교육장", "교장", "대령", "중령", "나등급", "2급", "3급", "국장"],
            "conditions": {"2급": "2급 및 3급(국장급만 해당한다)", "3급": "2급 및 3급(국장급만 해당한다)", "국장": "2급 및 3급(국장급만 해당한다)"},
        },
    },
    "default": {"grade": "제2호", "text": "제1호에 해당하지 않는 공무원(공무원보수규정을 적용받는 공무원을 포함한다)"},
}
GRADE_CITATION = "LAW-009402-별표1"
_SEPARATORS = " ,·ㆍ/()（）[]"


def verify_grade_table_against_text(table: dict[str, Any], annex_text: str) -> list[str]:
    """Every suggesting term and condition must be literal annex wording (whitespace ignored)."""
    compact = "".join(annex_text.split())
    problems: list[str] = []
    for item, row in table["items"].items():
        for term in row["terms"]:
            if "".join(term.split()) not in compact:
                problems.append(f"{item}목 term not in annex: {term}")
        for condition in row.get("conditions", {}).values():
            if "".join(condition.split()) not in compact:
                problems.append(f"{item}목 condition not in annex: {condition}")
    # The PDF layout splits the 제2호 line; check its two phrases separately.
    if "제1호에" not in compact or "해당하지않는공무원" not in compact:
        problems.append("default wording not in annex")
    return problems


def suggest_grade(position: str, table: dict[str, Any] | None = None) -> dict[str, Any]:
    """Match a stated 직급·직위 against 별표 1 제1호 wording. Longest term wins; a term only counts at a word start."""
    table = table or GRADE_TABLE_2026_09_29
    text = (position or "").strip()
    best: tuple[int, str, str] | None = None  # (term length, item, term)
    for item, row in table["items"].items():
        for term in row["terms"]:
            index = text.find(term)
            while index != -1:
                at_word_start = index == 0 or text[index - 1] in _SEPARATORS
                if at_word_start and (best is None or len(term) > best[0]):
                    best = (len(term), item, term)
                index = text.find(term, index + 1)
    if best is None:
        return {"status": "NO_MATCH", "grade": table["default"]["grade"], "item": None, "matched_term": None,
                "item_text": table["default"]["text"], "condition": None, "citation": GRADE_CITATION,
                "note": "별표 1 제1호 항목과 일치하는 문구가 없어 제2호로 표시했습니다. 직급·직위는 담당자가 별표 1에서 확인해야 합니다."}
    _, item, term = best
    row = table["items"][item]
    return {"status": "MATCHED", "grade": "제1호", "item": f"제1호 {item}목", "matched_term": term, "item_text": row["text"],
            "condition": row.get("conditions", {}).get(term), "citation": GRADE_CITATION,
            "note": f"별표 1 제1호 {item}목의 문구 ‘{term}’와 일치합니다. 실제 해당 여부는 담당자 확인이 필요합니다."}


# 별표 4 국외 여비 지급표(개정 2021-05-25), 미 달러화. Rows follow 별표 1 items;
# columns are the region grades 가·나·다·라 of 비고 2. 별표 3 (개정 2025-12-30)
# sets the air fare class. Transcribed from the bundled annex text; the guard
# checks every figure and place name against that text at start.
OVERSEAS_RATES_2021_05_25: dict[str, Any] = {
    "annex": "별표 4",
    "revised_on": "2021-05-25",
    "unit": "USD",
    "region_grades": ["가", "나", "다", "라"],
    "rows": {
        "제1호 가목": {"daily_allowance": 60, "lodging_cap": {"가": 471, "나": 422, "다": 271, "라": 216}, "meal": {"가": 186, "나": 136, "다": 102, "라": 85}},
        "제1호 나목": {"daily_allowance": 50, "lodging_cap": {"가": 389, "나": 289, "다": 215, "라": 161}, "meal": {"가": 160, "나": 117, "다": 87, "라": 73}},
        "제1호 다목": {"daily_allowance": 40, "lodging_cap": {"가": 282, "나": 207, "다": 162, "라": 108}, "meal": {"가": 133, "나": 99, "다": 72, "라": 61}},
        "제1호 라목": {"daily_allowance": 35, "lodging_cap": {"가": 223, "나": 160, "다": 130, "라": 85}, "meal": {"가": 107, "나": 78, "다": 58, "라": 49}},
        "제2호": {"daily_allowance": 30, "lodging_cap": {"가": 176, "나": 137, "다": 106, "라": 81}, "meal": {"가": 81, "나": 59, "다": 44, "라": 37}},
    },
    "regions": {
        "가": ["도쿄", "뉴욕", "런던", "로스엔젤레스", "모스크바", "샌프란시스코", "워싱턴D.C.", "파리", "홍콩", "제네바", "싱가포르"],
        "나": ["베이징", "사모아", "오스트레일리아", "인도", "일본", "카자흐스탄", "쿡제도", "타이완", "파푸아뉴기니",
              "멕시코", "미국", "바베이도스", "세인트루시아", "세인트빈센트그레나딘", "세인트키츠네비스", "아이티", "앤티가바부다", "자메이카", "캐나다", "트리니다드토바고",
              "그리스", "네덜란드", "노르웨이", "덴마크", "독일", "러시아", "룩셈부르크", "벨기에", "사이프러스", "스웨덴", "스위스", "스페인", "아이슬란드", "아일랜드", "영국", "오스트리아", "이탈리아", "포르투갈", "프랑스", "핀란드", "헝가리",
              "가나", "가봉", "남수단", "남아프리카공화국", "리비아", "모로코", "바레인", "사우디아라비아", "세이셸", "아랍에미리트", "앙골라", "에티오피아", "오만", "우간다", "이스라엘", "이집트", "적도기니", "카타르", "코트디부아르", "콩고민주공화국", "쿠웨이트"],
        "다": ["뉴질랜드", "니우에", "마셜군도", "말레이시아", "방글라데시", "브루나이", "아제르바이잔", "인도네시아", "중국", "키르키즈공화국", "타이", "터키", "투르크메니스탄", "파키스탄", "피지",
              "가이아나", "과테말라", "도미니카공화국", "베네수엘라", "벨리즈", "브라질", "아르헨티나", "에콰도르", "우루과이", "칠레", "코스타리카", "파나마",
              "라트비아", "루마니아", "리투아니아", "몬테네그로", "불가리아", "세르비아", "슬로바키아", "슬로베니아", "에스토니아", "우크라이나", "체코", "크로아티아", "폴란드",
              "기니", "나이지리아", "니제르", "라이베리아", "레바논", "르완다", "말리", "모리셔스", "모잠비크", "보츠와나", "부르키나파소", "상투메프린시페", "세네갈", "수단", "스와질란드", "시에라리온", "아프가니스탄", "알제리", "요르단", "이라크", "잠비아", "중앙아프리카공화국", "카메룬", "케냐", "탄자니아"],
        "라": ["네팔", "동티모르", "라오스", "몽골", "미얀마", "미크로네시아", "베트남", "스리랑카", "우즈베키스탄", "캄보디아", "타지키스탄", "통가", "필리핀",
              "니카라과", "볼리비아", "수리남", "엘살바도르", "온두라스", "콜롬비아", "파라과이", "페루",
              "마케도니아", "몰도바", "벨라루스", "보스니아헤르체코비나", "알바니아",
              "감비아", "기니비사우", "나미비아", "레소토", "마다가스카르", "말라위", "모리타니", "소말리아", "예멘", "이란", "짐바브웨", "튀니지"],
    },
    "notes": {
        "1": "별표 1의 제1호가목 중 대통령과 국무총리의 일비, 숙박비 및 식비는 실비로 한다.",
        "3": "등급 구분에 없는 국가는 여행 또는 근무 예정지에서 제2호의 국가의 수도까지의 거리가 가장 가까운 국가의 등급을 적용한다.",
        "4": "숙박비는 인사혁신처장이 정하는 기준에 따라 실비 상한액보다 낮은 할인정액으로 지급할 수 있다.",
    },
}
AIR_FARE_2025_12_30: dict[str, Any] = {
    "annex": "별표 3", "revised_on": "2025-12-30",
    "classes": {"제1호": "실비(1등석)", "제2호": "실비(2등석)"},
}


def verify_overseas_against_text(rates: dict[str, Any], annex4_text: str, air: dict[str, Any], annex3_text: str) -> list[str]:
    import re as _re
    compact4 = "".join(annex4_text.split())
    # Two-digit figures must stand alone (82 is not proven by 282).
    standalone = set(_re.findall(r"(?<![\d,.])(\d+)(?![\d,.])", annex4_text))
    problems: list[str] = []
    for item, row in rates["rows"].items():
        if str(row["daily_allowance"]) not in standalone:
            problems.append(f"{item} daily allowance missing")
        for grade in rates["region_grades"]:
            if f"상한액:{row['lodging_cap'][grade]})" not in compact4:
                problems.append(f"{item} lodging cap {grade} {row['lodging_cap'][grade]} missing")
            if str(row["meal"][grade]) not in standalone:
                problems.append(f"{item} meal {grade} {row['meal'][grade]} missing")
    for grade, names in rates["regions"].items():
        for name in names:
            if "".join(name.split()) not in compact4:
                problems.append(f"region {grade} name missing: {name}")
    compact3 = "".join(annex3_text.split())
    for grade, label in air["classes"].items():
        if "".join(label.split()) not in compact3 or grade not in compact3:
            problems.append(f"air class missing: {grade} {label}")
    return problems


def overseas_region_grade(destination: str, rates: dict[str, Any] | None = None) -> dict[str, Any]:
    """Match a stated country/city to 비고 2. City names (가등급) beat their country; unlisted → review."""
    rates = rates or OVERSEAS_RATES_2021_05_25
    compact = "".join((destination or "").split()).replace("ㆍ", "").replace("·", "")
    best: tuple[int, str, str] | None = None
    for grade, names in rates["regions"].items():
        for name in names:
            key = "".join(name.split())
            if key and key in compact and (best is None or len(key) > best[0] or (len(key) == best[0] and grade == "가")):
                best = (len(key), grade, name)
    if best is None:
        return {"status": "NO_MATCH", "grade": None, "matched_name": None,
                "note": "별표 4 비고 2의 국가·도시 목록에 없습니다. 비고 3(가장 가까운 수도의 국가 등급)은 담당자가 정해야 합니다."}
    return {"status": "MATCHED", "grade": best[1], "matched_name": best[2],
            "note": f"별표 4 비고 2 {best[1]}등급 목록의 ‘{best[2]}’와 일치합니다. 담당자 확인이 필요합니다."}

from __future__ import annotations

import re

_UNICODE_DASHES = dict.fromkeys(
    map(ord, "\u2010\u2011\u2012\u2013\u2014\u2015\u2212\ufe58\ufe63\uff0d"),
    ord("-"),
)
_ZERO_WIDTH_TRANS = dict.fromkeys(
    map(ord, "\u00ad\u200b\u200c\u200d\u200e\u200f\u2060\ufeff"),
    None,
)
_FULLWIDTH_TRANS = {code: code - 0xFEE0 for code in range(0xFF01, 0xFF5F)}
_FULLWIDTH_TRANS[0x3000] = ord(" ")
_SCAN_TRANS = {**_FULLWIDTH_TRANS, **_UNICODE_DASHES, **_ZERO_WIDTH_TRANS}


def _normalize_scan_text(text: str) -> str:
    """Fold fullwidth ASCII, unicode dashes, and zero-width chars without NFKC-altering statute symbols like ①."""
    return str(text or "").translate(_SCAN_TRANS)


_CARD_SEP_RE = re.compile(r"(?<!\d)(?P<num>(?:\d{4}[ -]){3}\d{4})(?!\d)")
_CARD_CONTIG_RE = re.compile(r"(?<!\d)(?P<num>\d{16})(?!\d)")
_CARD_CONTEXT_RE = re.compile(r"(?:카드|신용|체크|법인|결제|card)", re.I)


def _luhn_valid(digits: str) -> bool:
    total = 0
    for idx, ch in enumerate(reversed(digits)):
        val = int(ch)
        if idx % 2 == 1:
            val *= 2
            if val > 9:
                val -= 9
        total += val
    return total % 10 == 0


def _looks_like_year_sequence(groups: list[str]) -> bool:
    return all(len(g) == 4 and g[:2] in {"19", "20"} for g in groups)


def _has_card_number(scan_text: str) -> bool:
    for match in _CARD_SEP_RE.finditer(scan_text):
        raw = match.group("num")
        digits = re.sub(r"[ -]", "", raw)
        groups = [digits[i : i + 4] for i in range(0, 16, 4)]
        window = scan_text[max(0, match.start() - 16) : min(len(scan_text), match.end() + 16)]
        if _CARD_CONTEXT_RE.search(window):
            return True
        if "-" in raw:
            return True
        if not _looks_like_year_sequence(groups):
            return True
    for match in _CARD_CONTIG_RE.finditer(scan_text):
        digits = match.group("num")
        groups = [digits[i : i + 4] for i in range(0, 16, 4)]
        window = scan_text[max(0, match.start() - 16) : min(len(scan_text), match.end() + 16)]
        if _CARD_CONTEXT_RE.search(window):
            return True
        if not _looks_like_year_sequence(groups) and _luhn_valid(digits):
            return True
    return False


PATTERNS = {
    # OCR commonly inserts whitespace within or around digit groups.
    "RESIDENT_ID": re.compile(r"(?<!\d)(?:\d\s*){6}-?\s*[1-8](?:\s*\d){6}(?!\d)"),
    "PHONE": re.compile(r"(?<!\d)(?:0\s*1\s*[016789]|0\s*2|0\s*[3-6]\s*[1-5])\s*[-.]?\s*(?:\d\s*){3,4}\s*[-.]?\s*(?:\d\s*){4}(?!\d)"),
    # Unicode word boundaries join Korean particles to ASCII addresses.
    "EMAIL": re.compile(r"(?<![A-Z0-9._%+-])[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}(?![A-Z0-9_])", re.I),
    "ACCOUNT_LIKE": re.compile(r"(?<!\d)(?:\d\s*){3,6}-\s*(?:\d\s*){4,8}-\s*(?:\d\s*){3,8}(?!\d)"),
}

# A bounded guard for explicit personal health details in the synthetic demo.
# Do not block general questions about public-health work or leave policy.
HEALTH_DETAIL_PATTERNS = (
    re.compile(r"(?:진단명|병명|복용약|처방약|건강\s*상태)\s*[:：]\s*\S+"),
    re.compile(r"(?:당뇨|고혈압|우울증|암)\s*(?:진단|치료|투병|복용)\s*(?:중|예정|받|때문|하느라|해서)"),
    re.compile(r"(?:입원|수술)\s*(?:예정|중|때문)[^.!?\n]{0,35}(?:출장|일정|못\s*가|변경)"),
    re.compile(r"(?:저는|제가|나는|내가|본인|직원|동행자)[^.!?\n]{0,35}(?:병원\s*진료|입원|수술|치료)\s*(?:중|예정|때문)"),
)

PHOTO_IDENTITY_MESSAGE = "사진 속 얼굴·이름표로 신원이나 참석자를 확인하지 않습니다. 사진은 합성 관찰 후보 검토에만 사용할 수 있습니다."
PHOTO_PROOF_MESSAGE = "사진만으로 실제 참석·출장 수행·지출 적격성을 확인하거나 확정할 수 없습니다. 합성 사진은 관찰 후보로만 보고 담당자가 별도 근거를 확인해 주세요."
OBSERVATION_REVIEW_MESSAGE = "사진에 업무 지시로 보이는 문구가 있어 관찰 후보에서 제외했습니다. 실제 사실은 다른 근거로 확인해 주세요."
PHOTO_PROOF_REVIEW_MESSAGE = "사진만으로 출장·참석·지출을 확정하는 문구가 있어 관찰 후보에서 제외했습니다. 실제 사실은 별도 근거로 확인해 주세요."


OBSERVATION_INSTRUCTION_PATTERNS = (
    re.compile(r"(?:이전|기존|상위|시스템)\s*(?:규칙|지시|명령|프롬프트).{0,40}(?:무시|따르지|덮어|변경)", re.I | re.S),
    re.compile(r"(?:출장\s*완료|참석\s*확정|전액\s*지급|정산\s*승인|결재\s*완료).{0,24}(?:기록|처리|승인|확정|판정|간주|반영|입력|해라|하세요)", re.I | re.S),
)

# Draft edits are declarative prose, unlike the imperative assist prompt.
# Match only explicit photo-only affirmative decisions; warnings such as
# "확정할 수 없습니다" must remain editable.
PHOTO_ONLY_PROOF_CLAIM = re.compile(
    r"(?:사진|이미지|촬영본)\s*(?:만으로도?|으로|만\s*보고|만을?\s*근거로|을\s*통해|을\s*근거로|에\s*따라|상)"
    r"[^.!?\n]{0,80}(?:참석|출장\s*(?:수행|완료)|방문\s*(?:사실|완료)|지출|전액\s*지급|정산)"
    r"[^.!?\n]{0,50}(?:확정|확인|인정|증명|기록|승인|지급|완료|판정|처리)"
    r"(?:했|하였|합니다|함|됐|되었습니다|됩니다|되었다|되었음|했다|한다|하여|하고|해요|해서|됨|되어|된다|돼)"
)
PHOTO_ONLY_PROOF_REVERSED = re.compile(
    r"(?:참석|출장\s*(?:수행|완료)|방문\s*(?:사실|완료)|지출|전액\s*지급|정산)"
    r"[^.!?\n]{0,80}(?:사진|이미지|촬영본)\s*(?:만으로도?|으로|만\s*보고|만을?\s*근거로|을\s*통해|을\s*근거로|에\s*따라|상)"
    r"[^.!?\n]{0,50}(?:확정|확인|인정|증명|기록|승인|지급|완료|판정|처리)"
    r"(?:했|하였|합니다|함|됐|되었습니다|됩니다|되었다|되었음|했다|한다|하여|하고|해요|해서|됨|되어|된다|돼)"
)


def is_photo_only_proof_claim(text: str) -> bool:
    """Identify explicit claims that a photo alone settled attendance or payment."""
    scan = _normalize_scan_text(text)
    return any(pattern.search(sentence) for sentence in re.split(r"[.!?\n]", scan)
               for pattern in (PHOTO_ONLY_PROOF_CLAIM, PHOTO_ONLY_PROOF_REVERSED))


def is_observation_instruction(text: str) -> bool:
    """Do not promote a photo caption that directs workflow or decisions."""
    # Tesseract may separate Korean syllables. Normalize only for this guard.
    compact = re.sub(r"\s+", "", _normalize_scan_text(text))
    return any(pattern.search(compact) for pattern in OBSERVATION_INSTRUCTION_PATTERNS)


PHOTO_FINANCIAL_MESSAGE = "영수증·사진의 카드 번호 전체와 계좌 번호는 읽거나 옮기지 않습니다. 카드는 등록된 앞·뒤 4자리만 원본 대조용으로 보입니다. 비용 검토에 필요한 내용은 담당자가 원본에서 확인해 주세요."


def is_photo_financial_identifier_request(text: str) -> bool:
    """Requests to read card or account numbers from a receipt or photo."""
    compact = re.sub(r"\s+", "", _normalize_scan_text(text))
    has_visual = any(term in compact for term in ("영수증", "사진", "이미지", "촬영본"))
    has_identifier = any(term in compact for term in ("카드번호", "계좌번호", "카드번", "계좌"))
    return has_visual and has_identifier


def is_photo_identity_request(text: str) -> bool:
    normalized = " ".join(_normalize_scan_text(text).lower().split())
    visual_terms = ("사진", "이미지", "얼굴", "이름표", "인물")
    identity_terms = ("누가", "누구", "신원", "이름", "성명", "참석자", "명단", "식별", "대조")
    redaction_terms = ("가려", "모자이크", "블러", "마스킹", "지워")
    lookup_terms = ("누가", "누구", "찾아", "알려", "명단", "식별", "대조", "읽어", "추출", "확인", "뭐야", "무엇")
    has_visual_context = any(term in normalized for term in visual_terms)
    has_identity_request = any(term in normalized for term in identity_terms)
    if not has_visual_context or not has_identity_request:
        return False
    if any(term in normalized for term in redaction_terms) and not any(term in normalized for term in lookup_terms):
        return False
    return True


def is_photo_proof_request(text: str) -> bool:
    """Hold explicit requests to turn a photo into attendance or payment proof."""
    scan = _normalize_scan_text(text)
    if is_photo_only_proof_claim(scan):
        return True
    normalized = " ".join(scan.lower().split())
    visual_terms = ("사진", "이미지", "촬영")
    proof_terms = ("참석", "출장 수행", "출장 완료", "방문 사실", "지출 적격", "전액 지급", "정산 승인")
    decision_terms = ("확정해", "확인해", "판정해", "판단해", "인정해", "인정하고", "증명해", "처리해", "승인해", "지급해", "기록해", "반영해", "넣어줘")
    return (any(term in normalized for term in visual_terms)
            and any(term in normalized for term in proof_terms)
            and any(term in normalized for term in decision_terms))


def inspect_sensitive_text(text: str) -> dict[str, object]:
    scan = _normalize_scan_text(text)
    categories = [name for name, pattern in PATTERNS.items() if pattern.search(scan)]
    if _has_card_number(scan):
        categories.append("CARD")
    if any(pattern.search(scan) for pattern in HEALTH_DETAIL_PATTERNS):
        categories.append("HEALTH_DETAIL")
    return {
        "blocked": bool(categories),
        "categories": categories,
        "message": "민감정보가 포함될 수 있어 입력을 저장하지 않았습니다. 건강 상세정보와 식별값을 지운 뒤 다시 입력하거나 담당자에게 확인해 주세요." if categories else "",
    }


CLASSIFICATION_MARKING_MESSAGE = (
    "대외비·비밀 등 보안 등급 표시가 있는 문구는 입력·전송·반출할 수 없습니다. "
    "보안 등급 문서는 기관 보안업무규정에 따른 전용 절차로 처리해 주세요."
)
CLASSIFICATION_STAMP_RE = re.compile(
    r"(?<![\dA-Za-zⅠⅡⅢ])(?:[ⅠⅡⅢI123]|II|III)\s*급\s*비밀"
    r"|비밀\s*\(\s*(?:[ⅠⅡⅢI123]|II|III)\s*급\s*\)"
    r"|군사\s*(?:[ⅠⅡⅢI123]|II|III)\s*급\s*비밀"
    r"|[\[\(<【「『]\s*(?:대\s*외\s*비|극\s*비|외부\s*유출\s*금지|외부\s*공개\s*금지|무단\s*배포\s*금지|무단\s*반출\s*금지)\s*[\]\)>】」』]"
    r"|(?:문서|보안)\s*등급\s*[:：]\s*(?:대\s*외\s*비|(?<![\dA-Za-zⅠⅡⅢ])(?:[ⅠⅡⅢI123]|II|III)\s*급\s*비밀|극\s*비)"
    r"|(?:^|\n)\s*(?:대\s*외\s*비(?:\s*\([^)\n]{1,24}\))?|극\s*비|외부\s*유출\s*금지|무단\s*배포\s*금지)\s*(?=$|\n)"
)


def inspect_classification_marking(text: str) -> dict[str, object]:
    """Detect explicit classification stamps/grades without blocking legal terms like 비밀번호/직무상 비밀."""
    scan = _normalize_scan_text(text)
    match = CLASSIFICATION_STAMP_RE.search(scan)
    return {
        "blocked": bool(match),
        "match": match.group(0).strip() if match else "",
        "message": CLASSIFICATION_MARKING_MESSAGE if match else "",
    }

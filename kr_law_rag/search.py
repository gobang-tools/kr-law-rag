from __future__ import annotations

import re
from collections import Counter
from datetime import date
from typing import Any

from kr_law_rag.domain_aliases import domain_terms
from kr_law_rag.packs import is_reference_pack, is_reference_source, load_packs, public_source
from kr_law_rag.semantic import SEMANTIC_STRONG, SEMANTIC_WEAK, cosine


ALIASES = {
    "여비": {"출장", "교통", "숙박", "정산"},
    "출장비": {"출장", "교통", "숙박", "정산"},
    "잠잘 곳": {"숙박", "숙박비"},
    "호텔": {"숙박", "숙박비"},
    "자고": {"숙박", "숙박비"},
    "기안문": {"기안"},
    "기안용": {"기안"},
    "보고서": {"보고"},
    "돌아온": {"복귀일"},
    "정산": {"여비", "증빙", "제출"},
    "기한": {"제출", "기한", "근무일"},
    "밥값": {"식비"},
    "식사비": {"식비"},
    # Everyday wording and the compound used by the registered service rule.
    "국외출장": {"공무국외출장"},
    "신용카드": {"카드"},
    "정부구매카드": {"카드"},
    "카드결제": {"카드", "결제"},
    # Everyday words for the word a statute uses (2026-10-31). Narrow: each names the same thing.
    "보관 기간": {"보존기간", "보존"},
    "보관기간": {"보존기간", "보존"},
    "축의금": {"경조사비"},
    "조의금": {"경조사비"},
    "부조금": {"경조사비"},
    "화환": {"경조사비"},
    "식사": {"음식물"},
    "커피": {"음식물"},
    "선급금": {"선금급", "선급", "선금"},
    "당직비": {"당직"},
    "숙직비": {"숙직"},
    # Nicknames of 부정청탁 및 금품등 수수의 금지에 관한 법률.
    "김영란법": {"부정청탁", "금품", "청탁"},
    "청탁금지법": {"부정청탁", "금품", "청탁"},
}

QUESTION_FILLER = {
    "어떤", "무엇", "뭐", "언제", "어디", "어떻게", "정보", "필요한",
    "넣어야", "적나요", "하나요", "되나요", "해도", "있나요", "없나요",
    # Document genre alone is not a subject shared with a long regulation.
    "서식", "양식", "신청서", "기안문", "보고서", "초안",
    "찾아줘", "찾아주세요", "알려줘", "알려주세요", "보여줘", "보여주세요",
    "관한", "있는", "함께", "같이",
    "아닌", "아니라", "아니고", "말고", "제외", "제외하", "제외하고",
}
FORM_GENERIC_TERMS = QUESTION_FILLER | {
    "기안", "보고", "결과", "결과보고", "결과보고서", "신청", "계획", "계획서",
    "업무", "내용", "실제", "확인", "필요", "대상", "주요", "일정", "목적", "문서", "자료", "요약",
    "적을", "적는", "기록할", "기록하는", "작성할", "작성하는", "찾아줘", "찾아주세요",
    "알려줘", "알려주세요", "보여줘", "보여주세요", "필요합니다",
}
DOCUMENT_COMPOUND = re.compile(r"^([가-힣]{2,}?)(결과보고서|신청서|계획서|보고서|기안문|납부서)(은|는|이|가|을|를|에|의)?$")
BROAD_CONTEXT = {"출장", "업무", "합성", "안내", "결과", "보고", "결과보고", "요약"}
# 에게·한테 (외국인에게 → 외국인) and 해야 (신고해야 → 신고) added 2026-11-01. Not 해도: "확정해도" → 확정
# matched unrelated rules.
QUESTION_SUFFIXES = ("만으로", "에서는", "에게", "한테", "해야", "으로", "에서", "까지", "부터", "은", "는", "이", "가", "을", "를", "에", "와", "과", "도", "만", "의")
REQUIRED_FACETS = {"시간", "기한", "마감", "기간", "횟수", "금액", "인원", "합계"}
# These identify what is being asked about a rule, not its business subject.
# They still help rank a matching subject (e.g. 연가 신청); they cannot by
# themselves make a startup notice query match relocation or lodging rules.
LAW_LOOKUP_FACETS = {
    "신청", "대상", "접수", "제출", "자격", "요건", "조건", "절차",
    "서류", "첨부", "기준", "기간", "기한", "마감", "공고", "방법", "지급", "등록", "통보", "통지",
    "연장", "청구", "결정", "처리", "이송",
    "근거", "조항", "결과보고서",  # Citation/document requests are not business subjects.
    "허가", "승인", "허가권자", "승인권자", "사전", "원칙", "전환", "받는", "받을", "받은", "따른",
    "소속", "기관", "소속기관", "기관장", "장이", "장에게", "장한테",
    # Rule genres, requested facets and connective wording are not the subject
    # of a statute. Keep them in citation/ranking terms, but they cannot alone
    # turn e.g. a leave-reason query into a petition or record-transfer rule.
    "규정", "규칙", "법령", "법률", "조문", "사유", "구분", "구성",
    "일반", "다른", "같은", "이런", "위해", "한다", "하고", "어느", "있으면", "부분", "관련", "이미", "다시",
    "실제", "것으로", "계속", "신규", "작성", "사용", "부여", "정기", "점검", "실시",
    # A document genre, negation or requested action cannot identify its
    # governing subject (e.g. 병가 vs a fire inspection report).
    "계획서", "않는", "게시", "최소",
    # Grammar, document scaffolding and discourse markers are not a work
    # subject. They remain in the query and citation/facet checks.
    "경우", "사항", "하는", "내용", "없는", "별지", "특별한", "여부",
    "따로", "이유", "있어", "끝난", "각각", "현재",
    "적용",  # Applying a rule is a requested action, not its business subject.
}
LAW_LOOKUP_VERB = re.compile(r"^(관리|분류|공개|신청|접수|제출|첨부|지급|허가|승인|전환|등록|연장|처리|구분|통보|통지|청구|결정|이송|규정|작성|사용|부여|점검|실시|적용)(?:하|할|한|합|했|해|되|될|된|됩|됐)")
LAW_LIST_CONNECTIVE = re.compile(r"등(?:의|을|이|은|과|도|으로|에서)*")
PERMISSION_RECEIPT_VERB = re.compile(r"^(허가|승인)받")
LAW_AUTHORITY_ROLE = re.compile(r"^(?:소속)?(?:중앙)?(?:행정)?기관(?:장)?$")
TIME_CHANGE_TOPIC = re.compile(r"시간(?:을|를)?\s*(?:바꾸|바꿀|변경|조정|옮기|옮길)")
TIME_QUANTITY_QUESTION = re.compile(
    r"(?:몇|[0-9]+(?:\.[0-9]+)?|반|한|두|세|네|다섯|여섯|일곱|여덟|아홉|열|스무|서른|마흔|쉰|예순|일흔|여든|아흔|[일이삼사오육칠팔구십]+)\s*(?:시간|분)"
    r"|시간.{0,10}(?:얼마|몇|산정|계산|한도|상한|최대)"
)
CONDITION_QUESTION = re.compile(r"조건|기준|요건")
CONDITION_EVIDENCE = re.compile(r"경우에만|조건|한정|지장이\s*없는")
LIMIT_QUESTION = re.compile(r"상한|한도|최대")
# Monetary magnitudes are written as 2천만원/1억원 in the official text.
# This detects evidence presence only; it never parses or calculates a price.
AMOUNT_LITERAL = r"\d[\d,]*(?:\.\d+)?\s*(?:(?:억|(?:천|백|십)?\s*만|천)\s*)?원"
LIMIT_EVIDENCE = re.compile(r"상한|한도|최대|이내")
AMOUNT_LIMIT_EVIDENCE = re.compile(AMOUNT_LITERAL + r"\s*(?:이하|미만)")
AMOUNT_QUESTION = re.compile(r"얼마(?!나)|몇\s*(?:원|만\s*원)")
NON_MONETARY_LIMIT_QUESTION = re.compile(
    r"몇\s*(?:명|사람|년|개월|달|주|일|개|건)|얼마(?:나)?\s*(?:동안|오래)"
)
# Keep particles/copulas, but do not turn 번지/회차/원칙 into a quantity.
QUANTITY_UNIT_END = (
    r"(?=$|[^가-힣]|(?:(?:으로|로|은|는|이|가|을|를|에|의|와|과|부터|까지|보다|만큼|처럼|라도|조차|마저|만|씩|도|이내|이상|이하|초과|미만))+"
    r"(?:$|[^가-힣])|(?:이다|입니다|이며|이고|인|이나|이지만|이면|이라고|이라면)(?:$|[^가-힣]))"
)
AMOUNT_EVIDENCE = re.compile(AMOUNT_LITERAL + QUANTITY_UNIT_END)
COUNT_QUESTION = re.compile(r"몇\s*(?:번|회)")
COUNT_EVIDENCE = re.compile(r"\d[\d,]*\s*(?:번|회)" + QUANTITY_UNIT_END)
SPECIFIC_EXPENSES = {"교통비": "교통", "숙박비": "숙박", "식비": "식비", "밥값": "식비", "식사비": "식비"}
REPORT_RECIPIENT_QUESTION = re.compile(
    r"누구(?:에게|한테)|(?:보고|제출|송부)\s*대상|수신(?:인|자|처)|제출처"
    r"|어디(?:에|로).{0,15}(?:제출|송부|보내)"
)
REPORT_RECIPIENT_EVIDENCE = re.compile(r"(?:에게|한테).{0,40}(?:보고|제출|송부)|보고.{0,20}(?:대상|수신)")
EXCLUDED_OVERSEAS_TRIP = re.compile(r"(?:(?:공무)?국외|외국)\s*출장(?:이|은|는|을|를)?\s*(?:아닌|아니라|아니고|말고(?!도)|제외)")
DEADLINE_QUESTION = re.compile(r"기한|마감|언제\s*까지")
DEADLINE_EVIDENCE = re.compile(
    r"(?:신청|접수|제출|정산|보고|등록)\s*(?:기간|기한|마감)"
    r"|(?:신청|접수|제출|정산|보고|등록).{0,40}(?:까지|마감)"
    r"|(?:까지|마감).{0,30}(?:신청|접수|제출|정산|보고|등록)"
    r"|(?:\d+|[일이삼사오육칠팔구십]+)\s*(?:일|주일|주|개월|월|시간)\s*이내(?:에)?[^.!?。]{0,160}(?:신청|접수|제출|정산|보고|등록|결정|처리|이송)"
    r"|처리기간의\s*범위에서[^.!?。]{0,100}연장"
)
DAY_COUNT_QUESTION = re.compile(r"며칠|몇\s*일")
DAY_COUNT_EVIDENCE = re.compile(r"(?:\d+|[일이삼사오육칠팔구십]+)\s*일(?:로|을|의|간|까지|이내|이상|\b)")
NON_ILLNESS_QUESTION = re.compile(r"질병(?:이나\s*부상)?\s*(?:이\s*)?(?:아닌|외의|외)")
DOCUMENT_QUESTION = re.compile(r"서류|첨부")
DOCUMENT_EVIDENCE = re.compile(r"서류|첨부|신청서|계획서|증빙|서식|통지서|결정서|기안문")
_SUBSIDY_GATE = r"보조|중복\s*(?:수혜|수급|지원)|부정\s*수급|교부\s*(?:신청|결정)|정산\s*보고"
_CONTRACT_GATE = r"계약|입찰|낙찰|견적|용역|하자|지체상금|검사|검수|협상|제안서|발주|납품|보증금"
# 경조사비, not 경조사: "경조사 휴가" is a leave question. A meal or coffee is 청렴 only when it is
# received or priced ("식사 3만원 받아도"), never an agency's own spending ("업무추진비로 식사를 결제").
_INTEGRITY_GATE = (r"청탁|김영란|금품|선물|상품권|사례금|접대|향응|행동\s*강령|이해\s*충돌|청렴|외부\s*강의|강의료"
                   r"|경조사비|축의금|조의금|부조금|화환|조화|음식물|직무\s*관련"
                   r"|(?:식사|음식)[^.?!]{0,6}(?:한도|금액|가액|상한|접대|대접)"
                   r"|(?:식사|밥|커피|음식|술)[^.?!]{0,12}(?:받|얻어|대접|사\s*주|제공|만\s*원|\d+\s*원)")
# 이해충돌방지법 (added 2026-11-01): its own duties only. A bare 직무관련자 or 수의계약 stays with
# 청탁금지법 and the contract statutes; the family or private side has to be named.
_CONFLICT_GATE = (r"이해\s*충돌|사적\s*이해\s*관계|회피\s*신청|기피\s*신청|가족\s*채용"
                  r"|(?:가족|친족|배우자|자녀|형제|부모)[^.?!]{0,15}(?:채용|수의\s*계약|계약)"
                  r"|수의\s*계약[^.?!]{0,15}(?:가족|친족|배우자|자녀)"
                  r"|부동산[^.?!]{0,6}(?:보유|매수)\s*신고|퇴직자[^.?!]{0,15}(?:접촉|골프|만나|식사)|사적\s*접촉"
                  r"|직무\s*관련\s*외부\s*활동|(?:물품|차량|관용차|공용차|시설)[^.?!]{0,10}사적|사적\s*(?:사용|용도|이용)"
                  r"|직무상\s*비밀|미공개\s*정보"
                  # 2026-11-02: the statute's own duty wording, without the law's name (retired-set trace).
                  r"|수의\s*계약\s*체결\S{0,2}\s*제한|(?:국회|지방|시|구|도|군)?\s*의원[^.?!]{0,30}수의\s*계약|특수\s*관계\s*사업자|민간\s*부문\s*업무\s*활동|청렴\s*포털"
                  r"|고위\s*공직자[^.?!]{0,20}수의\s*계약|(?:노무|조언|자문)[^.?!]{0,20}대가"
                  r"|(?:친척|매형|처남|사촌|사위|며느리|장인|장모|조카)[^.?!]{0,20}(?:채용|인사|수의\s*계약|계약)"
                  r"|부동산\s*개발|직무\s*관련자[^.?!]{0,25}(?:빌려|대여|금전|거래|매매)")
# 공직자윤리법: 재산등록·취업제한, and gifts from abroad. A domestic gift is 청탁금지법, so 선물 alone
# does not open it.
_ETHICS_GATE = (r"공직자\s*윤리|재산\s*(?:등록|신고|공개)|취업\s*(?:제한|심사|승인)|백지\s*신탁"
                r"|(?:외국|외국인|해외|달러)[^.?!]{0,15}선물|선물[^.?!]{0,15}(?:외국|외국인|해외|달러)")
# 2026-11-01 full-article packs: a whole statute shares 기관의 장·허가·승인·조정·신청 with every 복무
# question, which the 3-11 hand-picked provisions never did. Same rule as the 10/31 packs, applied
# only when the whole statute is searched (the hand-picked provisions stay ungated, as before).
# Contract cost and change words (2026-11-08, from the 조달청 development set): a question about 보험료 정산,
# 하도급 금액, 간접노무비 or 공기 연장 is a contract question although it names no 계약·입찰 word. These open
# the contract statutes' whole text and the three 계약예규 packs; they are not in _CONTRACT_NAMED, so they do
# not by themselves open a statute beside another statute's answer.
# 2026-11-08 night (retired 7A: 22 of 24 unopened cases named only words like these): 추정가격·유찰·원가·제비율·
# 사급자재·공사비·낙찰률. This list feeds the statutes' whole-text gate and the three 계약예규 gates alike.
_CONTRACT_COST_WORDS = (r"|보험료|정산|하도급|단가|노임|간접\s*(?:노무)?비|개산|공기\s*연장|공사\s*(?:중지|기간)|사전\s*규격"
                        r"|규격\s*(?:공개|수정|변경)|품질\s*시험|승률|일위\s*대가|손료"
                        r"|추정\s*가격|유찰|원가|제비율|사급\s*자재|공사비|낙찰률")
_CONTRACT_STATUTE_GATE = (_CONTRACT_GATE + r"|물가\s*변동|대가|선금|선급|설계\s*변경|수의|조달|공사|개찰"
                          r"|보증|적격\s*심사|계약\s*상대자|부정\s*당업자" + _CONTRACT_COST_WORDS)
_GOODS_GATE = r"물품|비품|집기|불용|재물\s*조사|내용\s*연수|관리\s*전환"
_PROPERTY_GATE = r"재산|대부|사용료|변상금|매각|양여|토지|부지"
_FIRE_GATE = (r"소방|소화|화재|피난|방화|스프링클러|경보\s*설비|자체\s*점검|성능\s*위주\s*설계"
              r"|(?:점검|안전)\s*(?:기록표|기록\s*양식)")
_PETITION_GATE = r"민원|진정|고충|건의|다수인|질의\s*회신"
_DISCLOSURE_GATE = (r"정보\s*공개|비공개|부분\s*공개|공개할|청구인"
                    r"|공개\s*(?:청구|여부|결정|대상|기간|범위|하(?:지|는|면|여|려))")
_ADMIN_WORK_GATE = (r"행정\s*업무|문서|공문|기안|결재|접수|발송|발신|수신|시행문|서명|관인|직인|간인|붙임|첨부"
                    r"|보고|회의|협업|업무\s*(?:관리|편람|분장|인계|인수)|인수\s*인계|정책\s*(?:실명|연구)|서식"
                    r"|영상\s*회의|업무\s*혁신|행정\s*효율")
_RECORDS_GATE = (r"기록물|기록관|보존|이관|폐기|파기|편철|등록\s*번호|분류\s*번호"
                 r"|(?:문서|공문서|서류|기록)[^.?!]{0,6}보관|보관\s*기간")
FULL_ARTICLE_GATES = {
    **{pid: _CONTRACT_STATUTE_GATE for pid in ("law-national-contract", "decree-national-contract",
                                              "rule-national-contract", "law-local-contract",
                                              "decree-local-contract", "rule-public-enterprise-contract")},
    **{pid: _GOODS_GATE for pid in ("law-national-goods", "decree-national-goods", "rule-national-goods")},
    "law-local-goods": _GOODS_GATE + "|" + _PROPERTY_GATE, "decree-local-goods": _GOODS_GATE + "|" + _PROPERTY_GATE,
    **{pid: _FIRE_GATE for pid in ("law-fire-facilities", "rule-fire-facilities")},
    **{pid: _PETITION_GATE for pid in ("law-civil-petitions", "decree-civil-petitions", "rule-civil-petitions")},
    **{pid: _DISCLOSURE_GATE for pid in ("law-info-disclosure", "rule-info-disclosure")},
    "law-records": _RECORDS_GATE, "decree-records": _RECORDS_GATE,
    **{pid: _ADMIN_WORK_GATE for pid in ("law-admin-work", "rule-admin-work")},
}
# A question that names one of these businesses opens that whole statute even when other statutes'
# hand-picked provisions already answered (2026-11-01): '민원서류를 이송' must reach the 민원 statute
# although a 공유재산 provision matched first. Stricter than the gates above: a 홍보물품 or 사용료
# alone names no goods or property business, and 행정업무운영 규정 is never named this way.
# Words that open a contract statute's whole text even beside another statute's answer must be contract-
# specific: 추정가격·유찰·낙찰률·제비율·사급자재·원가계산 are; bare 원가·단가·정산 are not (물품·공유재산 use them too).
_CONTRACT_NAMED = (r"계약|입찰|낙찰|개찰|선금|선급|하자|물가\s*변동|설계\s*변경|수의|보증금|예정\s*가격"
                   r"|부정\s*당업자|지체\s*상금|추정\s*가격|유찰|낙찰률|제비율|사급\s*자재|원가\s*계산")
_GOODS_NAMED = r"불용|재물\s*조사|내용\s*연수|관리\s*전환|물품\s*(?:관리|출납|취득|처분|대장|매각)"
_PROPERTY_NAMED = (r"공유\s*재산|행정\s*재산|일반\s*재산|잡종\s*재산|(?:시|구|군|도)유\s*재산|대부\s*(?:료|계약|신청|기간)"
                   r"|\[대부|변상금|불용품")
FULL_ARTICLE_DOMAINS = {
    **{pid: _CONTRACT_NAMED for pid in ("law-national-contract", "decree-national-contract", "rule-national-contract",
                                        "law-local-contract", "decree-local-contract", "rule-public-enterprise-contract")},
    **{pid: _GOODS_NAMED for pid in ("law-national-goods", "decree-national-goods", "rule-national-goods")},
    "law-local-goods": _GOODS_NAMED + "|" + _PROPERTY_NAMED, "decree-local-goods": _GOODS_NAMED + "|" + _PROPERTY_NAMED,
    **{pid: r"소방|화재|자체\s*점검" for pid in ("law-fire-facilities", "rule-fire-facilities")},
    **{pid: r"민원" for pid in ("law-civil-petitions", "decree-civil-petitions", "rule-civil-petitions")},
    **{pid: r"정보\s*공개|비공개|공개\s*청구" for pid in ("law-info-disclosure", "rule-info-disclosure")},
    **{pid: r"기록물|기록관|보존\s*기간" for pid in ("law-records", "decree-records")},
}


def names_full_article_domain(pack_id: str, query: str) -> bool:
    """True when the question names the business of this full-article statute (see FULL_ARTICLE_DOMAINS).

    A 청렴·이해충돌·공직자윤리 question mentions 수의계약·입찰·민원인 only as the setting ('배우자가
    대표인 업체와 수의계약'); it asks about the duty, not the contract procedure, so it names none.
    """
    pattern = FULL_ARTICLE_DOMAINS.get(pack_id)
    if not pattern or not re.search(pattern, query):
        return False
    return not re.search(f"{_INTEGRITY_GATE}|{_CONFLICT_GATE}|{_ETHICS_GATE}|청탁\\s*금지|이해\\s*충돌\\s*방지", query)


# Packs added 2026-10-31 share generic statute wording (누구든지, 소속 공무원, 공고, 신고) with every
# question. Each is searched only when the question names its business; the patterns also match the
# pack's own title, so an explicit title always opens it. Earlier packs have no gate.
PUBLIC_TOPIC_GATES = {
    "law-subsidy": _SUBSIDY_GATE, "decree-subsidy": _SUBSIDY_GATE, "law-local-subsidy": _SUBSIDY_GATE,
    "decree-local-subsidy": _SUBSIDY_GATE, "rule-local-subsidy": _SUBSIDY_GATE,
    "rule-subsidy-guideline": _SUBSIDY_GATE, "rule-local-subsidy-standard": _SUBSIDY_GATE,
    "decree-treasury": r"국고금|관서운영경비|지출|출납|세입|세출|선금|선급|개산|과오납|반납|정부\s*구매\s*카드|구매\s*카드|법인\s*카드|국고\s*예금",
    "decree-local-accounting": r"회계|일상경비|지출|출납|세입|세출|금고|선급|과오납|반납|채권|계산\s*증명",
    "rule-local-accounting": (r"회계|일상경비|지출|출납|세입|세출|금고|구매\s*카드|법인\s*카드|증빙|영수증|과오납|반납"
                              r"|업무추진비|강사료|강연료|집행\s*(?:내역|현황)|채권|장부"),
    "rule-local-budget-standard": r"예산|편성|강사|업무추진비|기준\s*경비",
    "rule-local-business-expense": r"업무추진비|격려\s*금품|기부\s*행위",
    # 보수 is pay, but 하자보수(보증금) is a contract repair.
    "law-public-allowance": (r"수당|초과\s*근무|시간외\s*근무|야간\s*근무|휴일\s*근무|(?<!하자)보수(?!\s*보증)|봉급"
                             r"|당직|숙직|일직|연가\s*보상|성과\s*상여|정근|명절\s*휴가비|직급\s*보조비"),
    "law-anti-graft": _INTEGRITY_GATE, "decree-anti-graft": _INTEGRITY_GATE,
    "law-code-of-conduct": _INTEGRITY_GATE, "rule-code-of-conduct-guideline": _INTEGRITY_GATE,
    "law-conflict-of-interest": _CONFLICT_GATE, "decree-conflict-of-interest": _CONFLICT_GATE,
    "law-public-ethics": _ETHICS_GATE, "decree-public-ethics": _ETHICS_GATE,
    # 국가공무원법 is long (378 sources); here it answers 청렴의 의무(제61조) and gifts from abroad.
    # 겸직·영리 stay with 국가공무원 복무규정, which holds the permission procedure.
    "law-national-public-officials": _INTEGRITY_GATE + r"|국가\s*공무원\s*법|외국\s*정부.{0,6}영예",
    "rule-contract-execution": _CONTRACT_GATE + _CONTRACT_COST_WORDS, "rule-contract-negotiation": _CONTRACT_GATE + _CONTRACT_COST_WORDS,
    "rule-service-contract-terms": _CONTRACT_GATE + _CONTRACT_COST_WORDS,
    "law-committee": r"위원회|위원", "decree-committee": r"위원회|위원",
    "law-official-vehicles": r"차량|관용차|공용차|공무용\s*차량|최단\s*주행\s*거리|최단\s*운행\s*연한|내용연수",
    "rule-records": _RECORDS_GATE,
}


def topic_gate_open(pack_id: str, query: str, packs: dict) -> bool:
    """False when a gated public pack is not about this question and is not named by title."""
    gate = PUBLIC_TOPIC_GATES.get(pack_id)
    pack = packs.get(pack_id) or {}
    if gate is None and pack.get("primary_source_ids") and not pack.get("_primary_view"):
        gate = FULL_ARTICLE_GATES.get(pack_id)
    if gate is None or re.search(gate, query):
        return True
    return pack_id in (named_public_scope(query, {pack_id: packs[pack_id]}) or set()) if pack_id in packs else False


def named_public_scope(query: str, packs: dict) -> set[str] | None:
    """Exact registered legal titles constrain direct lookup, not applicability.

    Longest occurrence wins (Act vs Act Enforcement Rule); a separate mention
    of the Act still survives. Excluded titles never become positive scope.
    No inferred abbreviations, source IDs or unregistered authorities.
    """
    compact=re.sub(r'\s+', '', query)
    matches=[]
    for pack_id,pack in packs.items():
        if pack.get('kind')!='public_law':continue
        names={pack.get('name',''),*(s.get('title','') for s in pack.get('sources',[]))}
        # The 법제처 official short name (2026-11-02) is a registered name, not an inferred one.
        short=re.sub(r'\s+', '', pack.get('short_name',''))
        for name in names|({pack['short_name']} if short else set()):
            title=re.sub(r'\s+', '', name)
            if len(title)<4 or not re.search(r'법|규칙|규정|조례|지침',title):continue
            for match in re.finditer(re.escape(title),compact):
                matches.append((match.start(),match.end(),pack_id))
    short_family={}
    for pack_id,pack in packs.items():
        short=re.sub(r'\s+', '', pack.get('short_name',''))
        if short and pack.get('kind')=='public_law':
            # 이해충돌방지법 also names 이해충돌방지법 시행령·시행규칙: a decree table often holds the answer.
            short_family[pack_id]={p for p,q in packs.items() if q.get('kind')=='public_law'
                                   and re.fullmatch(re.escape(short)+r'(?:시행령|시행규칙)?',re.sub(r'\s+','',q.get('short_name','')))}
    selected=set()
    for start,end,pack_id in matches:
        if any(a<=start and end<=b and (a,b)!=(start,end) for a,b,_ in matches):continue
        tail=compact[end:]
        tail=tail.lstrip('」』”’"\'')
        if re.match(r'(?:이라는|라는|이란|란)(?:문구|표현|글자|문자|예시|명칭)',tail):continue
        if re.match(r'(?:은|는|을|를|이|가)?(?:말고(?!도)|제외|아닌|아니라|묻는게아닙)',tail):continue
        selected.add(pack_id)
        if compact[start:end]==re.sub(r'\s+','',packs[pack_id].get('short_name','')):
            selected|=short_family.get(pack_id,set())
    return selected or None


def cited_articles(query: str, packs: dict) -> list[tuple[str, str]]:
    """Articles the question cites right after a registered statute name ('국가계약법 시행규칙 제74조').

    Each 제N조 goes to the longest registered name ending nearest before it, so '국가계약법 제19조 및 같은
    법 시행령 제64조' is not guessed: only an article written right after a name counts (2026-11-03). The
    hand-picked provisions shown first can leave such an article out (artifacts/clarify-options-20261103).
    """
    compact = re.sub(r'\s+', '', query)
    names = []
    for pack_id, pack in packs.items():
        if pack.get('kind') != 'public_law':
            continue
        raw = {pack.get('name', ''), pack.get('short_name', '')}
        # '(계약예규)정부 입찰ㆍ계약 집행기준' is written without its bracketed kind.
        titles = {re.sub(r'\s+', '', t) for name in raw for t in (name, re.sub(r'^\([^)]*\)', '', name))}
        for title in titles:
            if len(title) >= 4:
                names += [(m.end(), m.end() - m.start(), pack_id) for m in re.finditer(re.escape(title), compact)]
    found = []
    for art in re.finditer(r'제(\d+)조(?:의(\d+))?', compact):
        before = [n for n in names if 0 <= art.start() - n[0] <= 1]  # name, then at most one character ('」')
        if not before:
            continue
        pack_id = max(before, key=lambda n: (n[0], n[1]))[2]
        unit = f'제{art[1]}조' + (f'의{art[2]}' if art[2] else '')
        if (pack_id, unit) not in found:
            found.append((pack_id, unit))
    return found


def asks_for_case_value(query: str) -> bool:
    # One owner for record grammar; pure analysis must never import search.
    from kr_law_rag.query_intent import analyze_query, legacy_case_value_request
    if not query.strip():return False
    if len(query)>500:return legacy_case_value_request(query)
    return analyze_query(query).status == 'CASE_FACT_REQUIRED'


def deadline_supported(query: str, quote: str) -> bool:
    # Past actions locate the requested deadline; they are not another request.
    if re.match(r"\s*\[별(?:지|표)", quote):
        return False
    request = re.split(r"(?:제출|등록|신청|접수)(?:한|하고|한 다음|한 후)\s*(?:뒤|후|다음)", query)[-1]
    request = re.split(r"[.!?。]", request)[-1] or request
    if re.search(r'게시(?:해야|할|하는)?\s*(?:기한|마감)|언제\s*까지[^.!?。]{0,20}게시', request):
        # A posting deadline must govern posting, not a report/submission
        # elsewhere in the same quotation or a completed posting background.
        deadline = r'(?:\d+|[일이삼사오육칠팔구십]+)\s*(?:일|주일|주|개월|월|시간)\s*이내(?:에)?'
        between = r'(?:(?!(?:신청|접수|제출|정산|보고|등록|결정|처리|이송))[^.!?。]){0,160}'
        return bool(re.search(deadline + between + r'게시(?:해야|하여야|한다|할|하는|하도록)', quote))
    if re.search(r'검[사수]\s*(?:기한|마감)', request):
        # The deadline must govern completion of inspection itself, not payment
        # or submission after inspection. Parentheses may state an exception.
        days=r'(?:\d+|[일이삼사오육칠팔구십]+)\s*일(?:\([^)]{0,500}\))?\s*이내(?:에)?'
        for sentence in re.split(r'[.!?。]',quote):
            if (re.search(days+r'\s*검[사수](?:를)?\s*완료',sentence)
                    or re.search(r'검[사수](?:는|를)\s+[^.!?。]{0,500}?'+days+r'\s*완료',sentence)):
                return True
        return False
    actions = [a for a in ("등록", "정산", "접수", "신청", "제출", "송부", "통보", "통지", "결정", "처리", "이송")
               if re.search(re.escape(a) + r"(?!받)", request)]
    # 정산 서류의 제출/신청은 같은 정산 절차를 가리킬 수 있다.
    if "정산" in actions:
        actions = ["정산"]
    else:
        if "이의신청" in query:
            actions = [a for a in actions if a != "신청" or re.search(r"(?<!이의)신청", request)]
            actions = ["(?:처리|결정)" if a == "처리" else a for a in actions]
    for sentence in re.split(r"[.!?。]", quote):
        if not DEADLINE_EVIDENCE.search(sentence):
            continue
        # 제출받은 is a recipient's background, never a submission duty.
        if all(re.search(a + r"(?!받)", sentence) for a in actions):
            return True
    return False


DURATION_EVIDENCE = re.compile(
    r"(?:\d+|[일이삼사오육칠팔구십]+)\s*(?:일|주일|주|개월|시간|분)"
    r"(?=$|[^가-힣]|(?:을|의|로|간|까지|이내|이상|이하|미만|한도))"
)
DOCUMENT_PRESENTATION = re.compile(r'(?:날짜|일자|금액|숫자).{0,25}(?:표기|병기|적는|쓰는|기재|표시)')
CONTRACT_CHANGE = re.compile(r'계약\s*(?:기간|내용|조건|금액|이행\s*기간)?(?:의|을|를)?\s*(?:연장|변경)|변경\s*계약')
NAMED_PLAN_ATTACHMENT = re.compile(r'(?P<topic>[가-힣]{2,})\s*계획서(?:를|을|는|은)?\s*(?:첨부|붙이|붙여|붙일)')
INSPECTION_ROLE = re.compile(r'검[수사]\s*(?:담당(?:자)?|조서)')
PROPOSAL_COMMITTEE = re.compile(r'제안서\s*(?:평가\s*)?위원(?:회)?')
WARRANTY_PERIOD = re.compile(r'하자\s*보수\s*보증\s*기간')
OVERSEAS_LEARNING_USE = re.compile(
    r'(?=[^.!?。]*(?:국외|해외)\s*출장)'
    r'[^.!?。]*?(?:배운|습득한|얻은)\s*(?:지식|기술)[^.!?。]*?활용(?:에\s*관한|하는)?'
)
TRIP_RESULT_REQUEST = re.compile(r'결과\s*보고|복명')
TRIP_EXPENSE = r'여비(?:\s*정산)?|정산|운임|숙박비|일비|식비|경비|비용|영수증|지출|실비|대금|대가'


def report_expense_request(query: str) -> str:
    """Remove explicit expense exclusions/completion only within report work."""
    if '출장' not in query or not TRIP_RESULT_REQUEST.search(query):
        return query
    return re.sub(
        r'(?:' + TRIP_EXPENSE + r')(?:\s*(?:정산|지급|청구|증빙|서류))?'
        r'(?:은|는|을|를)?\s*(?:이미\s*)?'
        r'(?:말고(?!도)|제외(?:해줘|해주세요|해|하고)?(?=$|[\s.!?。])'
        r'|(?P<completed>(?:끝났|완료했|확인했)(?:고|으며)))',
        # "그 근거를 결과보고에" can refer back to the completed settlement.
        # Keep that explicit antecedent instead of guessing a different one.
        lambda m: m[0] if m['completed'] and re.search(
            r'(?:그|해당)\s*(?:근거|기준|규정|조문|정산|비용|내용|서류)', query[m.end():]) else '', query)


def active_focus_request(query: str) -> str:
    """Completed or excluded presentation/change work is background."""
    query = report_expense_request(query)
    # A follow-up asking for "그 기간의 근거" still refers to this subject.
    # Completion alone does not imply that the user changed their question.
    period_followup = r'(?:(?:그|해당)\s*기간(?:의)?\s*)?(?:관련\s*)?(?:근거|조문|규정)(?:를|을)?\s*(?:다시\s*)?(?:찾아|알려|보여)'
    query = re.sub(
        WARRANTY_PERIOD.pattern + r'(?:은|는|이|가)?\s*'
        r'(?:필요\s*없(?:고|으며|는데)|(?P<completed>(?:이미\s*)?(?:확인했|검토했)(?:는데|지만))|아닌)\s+',
        lambda m: m[0] if m['completed'] and re.match(period_followup, query[m.end():]) else '', query)
    if not (DOCUMENT_PRESENTATION.search(query) or CONTRACT_CHANGE.search(query) or NAMED_PLAN_ATTACHMENT.search(query)
            or INSPECTION_ROLE.search(query) or PROPOSAL_COMMITTEE.search(query)
            or OVERSEAS_LEARNING_USE.search(query) or WARRANTY_PERIOD.search(query)):
        return query
    request = re.split(
        r'(?:확인했|검토했|작성했|제출했)(?:고|으며)\s*'
        r'|(?:확인했|검토했|작성했)(?:어요|습니다|다)[.!。]\s*'
        r'|(?:확인한|검토한|작성한)\s*(?:뒤|후)\s*'
        r'|첨부했(?:고|는데|으며)\s*'
        r'|첨부한\s*(?:뒤|후)\s*|첨부하지\s*않고\s*'
        r'|말고(?!도)\s*|제외하고\s*'
        r'|(?:' + CONTRACT_CHANGE.pattern + r')하지\s*않고\s*'
        r'|(?:' + CONTRACT_CHANGE.pattern + r'|' + DOCUMENT_PRESENTATION.pattern
        + r'|' + INSPECTION_ROLE.pattern + r'|' + PROPOSAL_COMMITTEE.pattern + r'|' + OVERSEAS_LEARNING_USE.pattern + r'|' + WARRANTY_PERIOD.pattern
        + r')(?:\s*(?:절차|방법|규정|기준))?(?:이|가)?\s*아니라\s*', query)[-1]
    return request


def law_request_focus_supported(query: str, source: dict[str, Any]) -> bool:
    if source.get('source_kind') != 'PUBLIC_LAW':
        return True
    quote, clause = source['quote'], source['clause']
    # Result reporting and expense settlement are separate work. Exclude
    # only expense-only quotations for a report-only request; retain mixed
    # requests and general drafting/scope context without a blanket report gate.
    request = report_expense_request(query)
    report = r'결과\s*보고|복명|출장[^.!?。]{0,8}보고|귀국[^.!?。]{0,8}보고'
    if ('출장' in request and TRIP_RESULT_REQUEST.search(request)
            and not re.search(TRIP_EXPENSE, request)
            and re.search(r'여비|운임|숙박비|일비|식비|경비', quote)
            and re.search(r'정산|지급|실비', quote)
            and not re.search(report, quote)):
        return False
    if OVERSEAS_LEARNING_USE.search(query):
        # Learned knowledge use is post-trip management, not any rule that
        # mentions technology, duties or travel. Keep its scope/management
        # context without treating those clauses as the utilization duty.
        return bool(re.search(r'(?:국외|해외)\s*출장', quote)
                    and (re.search(r'(?:지식|기술).{0,60}활용', quote)
                         or re.search(r'사후\s*관리', quote)
                         or re.search(r'적용\s*범위', clause)))
    if INSPECTION_ROLE.search(query):
        return bool(re.search(r'검[수사]\s*조서', quote)
                    or (re.search(r'검[수사]', clause) and re.search(r'계약|납품|물품', quote)))
    if PROPOSAL_COMMITTEE.search(query):
        return bool(PROPOSAL_COMMITTEE.search(quote)
                    or ('계약' in source['title'] and re.search(r'협상.*계약|다른\s*법령.*관계', clause)))
    plan = NAMED_PLAN_ATTACHMENT.search(query)
    if plan:
        # A named attachment is the requested object; generic travel/event
        # overlap does not answer its obligation. Keep general drafting
        # authority as context, without declaring an attachment duty.
        return bool(re.search(re.escape(plan['topic']) + r'\s*계획서', quote)
                    or (re.search(r'문서의\s*기안', clause) and '계획서' in quote))
    # Keep the presentation subject for ranking. A follow-up such as "어떻게
    # 쓰나요" does not repeat it; absence of repetition is not a new request.
    # Only an explicitly named business object and criterion can supersede it.
    background = re.split(r'(?:기재|표기)하려는데\s*', query, maxsplit=1)
    other_business = (len(background) > 1
                      and not DOCUMENT_PRESENTATION.search(background[1])
                      and not re.search(r'표기|병기|기재|표시|한글|적(?:는|어)|쓰(?:는|나)|써야', background[1])
                      and any(re.search(asked, background[1]) for asked, _ in NAMED_WORK_OBJECTS)
                      and re.search(r'기준|조건|요건|절차|한도', background[1]))
    if not other_business and DOCUMENT_PRESENTATION.search(query) and re.search(r'공문|문서|기안|보고서', query):
        return bool(re.search(r'(?:문서|기안|시행문).*(?:작성|기안|구성)', clause)
                    or re.search(r'(?:문서|기안문|시행문)(?:에\s*쓰는|에|의)?\s*(?:금액|날짜|숫자).{0,30}(?:표기|기재|표시|쓴다|적)', quote))
    if CONTRACT_CHANGE.search(query):
        # Preserve contract-form and governing-rule context, without treating
        # inspection/complaint extensions as contract-period changes.
        return bool(CONTRACT_CHANGE.search(quote)
                    or ('계약' in source['title'] and re.search(r'계약서.*작성|다른\s*법령.*관계|적용\s*범위', clause))
                    or re.fullmatch(r'\[별지[^\]]+\]\s*[가-힣ㆍ·.() ]*표준계약서', quote))
    return True

# Split only explicitly requested evidence/document units, not arbitrary 과/와
# syllables in nouns such as 결과. Each branch must still match its own subject.


def evidence_queries(query: str) -> list[str]:
    # A period and a certificate submission are separate evidence requests.
    # The certificate clause need not repeat the work's liability period.
    period_list = re.search(r'(' + WARRANTY_PERIOD.pattern + r')(?:과|와)\s+(?=보증서\s*제출)', query)
    if period_list:
        return [*evidence_queries(query[:period_list.end(1)]),
                *evidence_queries('하자보수 ' + query[period_list.end():])]
    if INSPECTION_ROLE.search(query) or PROPOSAL_COMMITTEE.search(query):
        # Explicitly listed roles/documents are separate requests. Do not
        # impose the inspection constraint on a neighboring contract form.
        units = re.sub(r'(' + INSPECTION_ROLE.pattern + r'|' + PROPOSAL_COMMITTEE.pattern
                       + r'|계약서|청구서)(?:과|와|,)\s+', r'\1\n', query).splitlines()
        if len(units) > 1:
            return [unit for part in units for unit in evidence_queries(part)]
    if (DOCUMENT_PRESENTATION.search(query) or CONTRACT_CHANGE.search(query) or NAMED_PLAN_ATTACHMENT.search(query)
            or INSPECTION_ROLE.search(query) or PROPOSAL_COMMITTEE.search(query)
            or OVERSEAS_LEARNING_USE.search(query) or WARRANTY_PERIOD.search(query)):
        parts = re.split(r'(?:방법|기준|절차|규정|조항|여부|의무)(?:과|와|랑|이랑|하고|\s+및|,)\s+|알아보고\s+', query)
        if len(parts) > 1:
            # A 담당자 and its inspection record share one work context.
            # Keep the supplied 물품/납품 context instead of leaving a bare
            # colloquial 검수조서 branch with no legal subject match.
            if all(INSPECTION_ROLE.search(part) for part in parts):
                return [query]
            return [unit for part in parts for unit in evidence_queries(part)]
    # A deadline and its notification form are separate evidence units.
    # Preserve the written business context, but require document evidence
    # for the form branch below; a pointer cannot answer the deadline branch.
    if (DEADLINE_QUESTION.search(query) and re.search(r"양식|서식", query)
            and (re.search(r"(?:양식|서식)(?:과|와|,|\s+및)\s+", query)
                 or re.search(r"(?:기한|마감|절차)(?:과|와|,|\s+및)\s+[^.!?。]*(?:양식|서식)", query))):
        deadline = re.sub(r"(?:연장\s*)?(?:결정서|통지(?:서)?|안내문)?\s*(?:양식|서식)(?:과|와|을|를)?", "", query)
        parts = [deadline, DEADLINE_QUESTION.sub("", query)]
        if re.search(r"절차[와과]\s*(?:양식|서식)", query):
            parts.append(re.sub(r"절차[와과]\s*(?:양식|서식)", "절차", parts[1]))
        return parts
    if re.search(r"날짜[와과]\s*금액", query) and re.search(r"표기|작성", query):
        return [re.sub(r"날짜[와과]\s*", "", query), re.sub(r"[와과]\s*금액", "", query)]
    # 안내와 서식 names one document request, not two independent subjects.
    return re.split(r"(?:(?<=양식)[과와]|(?<=서식)[과와]|(?<=안내)[과와])\s+(?!\s*(?:양식|서식))", query)


def facet_supported(facet: str, query: str, quote: str) -> bool:
    if facet in {"기한", "마감"}:
        return deadline_supported(query, quote)
    if facet == "기간":
        return "기간" in quote or bool(DURATION_EVIDENCE.search(quote))
    return facet in quote


# Necessary evidence for explicitly named work objects, not legal applicability.
# Keep separate requested documents independent; do not require one quotation
# to contain every document in a list or infer a new object from generic 계약.
POWER_SUPPLY_EVIDENCE = re.compile(
    r"정전|(?:비상|예비)\s*전원|전기\s*(?:시설|설비)|"
    r"(?<![가-힣])(?:전원|전력)(?:공급|수급|차단|중단|복구|상실|장치|설비)|"
    r"(?<![가-힣])(?:전원|전력)(?:을|를|이|의|은|는|가|도)?(?=\s|[^가-힣]|$)"
    r"[^.!?;\n]{0,40}(?:공급|수급|차단|중단|복구|상실|끊|장치|설비)"
)
NAMED_WORK_OBJECTS = (
    (r"견적(?:서)?", r"견적"),
    (r"(?:위임\s*)?전결", r"전결"),
    (r"지출\s*결의(?:서)?", r"지출결의"),
    (r"청렴\s*(?:계약\s*)?(?:이행\s*)?서약(?:서)?|청렴\s*계약", r"청렴(?:계약|서약)|청렴.{0,20}서약"),
    (r"기록물|기록관", r"기록물|기록관"),
    (r"전자\s*문서\s*인계[ㆍ·\s]*인수", r"업무(?:를)?인계[ㆍ·]*인수"),
    (r"불용(?:품)?", r"불용"),
    (r"소방\s*시설", r"소방"),
    # 전력기술 (contract eligibility), 근무 전력 and 위원 전원 are not
    # electrical supply evidence. Require supply context for ambiguous nouns.
    (r"정전(?:\s*대응)?", POWER_SUPPLY_EVIDENCE),
    (r"비공개[^.!?。]*이의\s*신청", r"비공개|이의신청"),
    (r"대금\s*청구", r"대금|대가"),
)
OTHER_REQUESTED_DOCUMENT = r"(?:계약|청구|검수조|검사조|신청|보고|계획|통지|결정|신고)서"


def named_work_object_supported(query: str, quote: str) -> bool:
    # A completed earlier task is background, not a requirement on the next
    # requested evidence. Keep the original query intact for normal ranking.
    request = re.split(
        r"(?:받았|제출했|작성했|확인했|검토했|승인받았|승인했|마쳤|완료했)(?:고|으며)"
        r"|(?:받은|제출한|작성한|확인한|검토한)\s*(?:뒤|후)", query)[-1]
    # A source's line wrapping is whitespace, not an electrical-word boundary.
    # Preserve word separation so 전력기술 cannot turn into 전력 + supply context.
    original_quote = re.sub(r"\s+", " ", quote)
    quote = re.sub(r"\s+", "", quote)
    required = []
    for asked, evidence in NAMED_WORK_OBJECTS:
        # '없이/생략/제외 조건' requests exceptions. A bare list exclusion
        # needs a word boundary; it must not swallow '제외하는 조건'.
        positive = re.sub(
            r"(?:" + asked + r")(?:은|는|이|가|을|를)?\s*"
            r"(?:말고(?!도)|제외하고|제외한(?![가-힣])|제외(?=$|[\s,.;])(?!(?:\s*)(?:조건|기준|사유|대상|요건|방법|가능|여부))|아닌|아니라)",
            "", request)
        if re.search(asked, positive):
            required.append(evidence)
        # Only an explicit list can ask for this object and another document.
        # '계약서에 첨부할 청렴서약서' requests one object, not two.
        connector = (r"(?:의)?\s*(?:(?:양식|서식|규정|기준|절차)\s*)?"
                     r"(?:와|과|및|,|이랑|랑|하고)\s*(?:[가-힣]+\s+){0,3}")
        if (re.search(r"(?:" + asked + r")" + connector + OTHER_REQUESTED_DOCUMENT, positive)
                or re.search(OTHER_REQUESTED_DOCUMENT + connector + r"(?:" + asked + r")", positive)):
            return True
    # Compiled evidence predicates retain word/sentence boundaries. Compact
    # matching for the existing document-name predicates stays unchanged.
    return not required or any(
        pattern.search(original_quote) if isinstance(pattern, re.Pattern)
        else re.search(pattern, quote) for pattern in required)


MONETARY_RULE_QUESTION = re.compile(
    r"상한|하한|한도|가액|단가|금액|얼마|몇\s*만?\s*원|\d[\d,]*\s*만?\s*원|받아도\s*(?:돼|되|괜찮)|받을\s*수\s*있")


def table_holds_requested_amount(query: str, source: dict[str, Any]) -> bool:
    """User decision 2026-10-31: a money limit or amount question is answered with the 별표 that
    holds the figure. The table is offered as a pointer: its note says the amount is only in the
    original file, and no number is read from it. Day, count and headcount questions keep the rule
    that a pointer cannot answer a quantity."""
    if not (MONETARY_RULE_QUESTION.search(query) and source.get("attachment_url")
            and str(source.get("clause", "")).startswith("별표")):
        return False
    return not any(pattern.search(query) for pattern in (
        COUNT_QUESTION, DAY_COUNT_QUESTION, TIME_QUANTITY_QUESTION, NON_MONETARY_LIMIT_QUESTION))


def quote_supports_requested_fact(query: str, quote: str | None) -> bool:
    """Do not promote a title or keyword to evidence for an absent fact."""
    if not isinstance(quote, str) or not quote.strip():
        return False
    if not named_work_object_supported(query, quote):
        return False
    # A mentioned but explicitly excluded topic is not positive evidence.
    # Preserve common/domestic rules; do not offer an overseas-only quotation.
    if EXCLUDED_OVERSEAS_TRIP.search(query) and re.search(r"국외\s*출장", quote) and not re.search(r"국내\s*출장", quote):
        return False
    if LIMIT_QUESTION.search(query) and not LIMIT_EVIDENCE.search(quote):
        # A currency ceiling supports only a monetary limit request. It must
        # not supply a missing time/headcount limit, including mixed requests.
        monetary = AMOUNT_QUESTION.search(query) or re.search(r"금액|가격|대금|비용", query)
        other_limits = (any(facet in query for facet in REQUIRED_FACETS - {"금액"})
                        or any(pattern.search(query) for pattern in (
                            COUNT_QUESTION, DAY_COUNT_QUESTION, TIME_QUANTITY_QUESTION,
                            NON_MONETARY_LIMIT_QUESTION)))
        if not (monetary and not other_limits and AMOUNT_LIMIT_EVIDENCE.search(quote)):
            return False
    if AMOUNT_QUESTION.search(query) and not AMOUNT_EVIDENCE.search(quote):
        return False
    if COUNT_QUESTION.search(query) and not COUNT_EVIDENCE.search(quote):
        return False
    if DOCUMENT_QUESTION.search(query) and not DOCUMENT_EVIDENCE.search(quote):
        return False
    if "보고" in query and REPORT_RECIPIENT_QUESTION.search(query) and not REPORT_RECIPIENT_EVIDENCE.search(quote):
        return False
    if DEADLINE_QUESTION.search(query) and not deadline_supported(query, quote):
        return False
    if DAY_COUNT_QUESTION.search(query) and not DAY_COUNT_EVIDENCE.search(quote):
        # A threshold condition can cite a governing limit without inventing a
        # number. A mere annex pointer still cannot answer a quantity question.
        if not ("초과" in query and re.search(r"정한.{0,15}일수.{0,10}초과", quote)):
            return False
    if NON_ILLNESS_QUESTION.search(query) and "질병" in quote and not re.search(r"질병(?:이나\s*부상)?\s*(?:외의|외|이\s*아닌)", quote):
        return False
    if any(term in query and topic not in quote for term, topic in SPECIFIC_EXPENSES.items()):
        return False
    return True


def tokens(text: str, *, expand_aliases: bool = True) -> set[str]:
    normalized = re.sub(r"[^0-9a-zA-Z가-힣]+", " ", text.lower())
    found = {part for part in normalized.split() if len(part) > 1}
    # Keep an explicitly written subject in 출장신청서/휴가신청서. This
    # decomposes the written noun; it never infers 출장 from 신청서 alone.
    for part in tuple(found):
        compound = DOCUMENT_COMPOUND.fullmatch(part)
        if compound and compound[1] not in FORM_GENERIC_TERMS:
            found.remove(part)
            found.update((compound[1], compound[2]))
    expanded = set(found)
    for alias, values in (ALIASES.items() if expand_aliases else ()):
        if alias in text:
            expanded.update(values)
    return expanded


def _return_topic(term: str, text: str) -> str:
    # Count a verb and its equivalent noun as one topic, never two independent
    # matches. A return date/time field remains distinct from a general return.
    if (term in {"돌아왔", "돌아온"}
            and not re.search(rf"{term}(?:을)?\s+(?:날|날짜|일자|시간|시각)", text)):
        return "복귀"
    return term


def _normalized_terms(text: str, *, expand_aliases: bool = True) -> set[str]:
    normalized = set()
    for term in tokens(text, expand_aliases=expand_aliases):
        while True:
            suffix = next((part for part in QUESTION_SUFFIXES
                           if term.endswith(part) and len(term) - len(part) >= 2), None)
            if suffix is None:
                break
            term = term[:-len(suffix)]
        if term in {"카드로", "신용카드로", "정부구매카드로", "기록물로"}:
            term = term[:-1]
        lookup = LAW_LOOKUP_VERB.match(term) or PERMISSION_RECEIPT_VERB.match(term)
        if lookup and lookup[1] in {"신청", "허가", "승인", "등록", "관리", "분류", "공개"}:
            term = lookup[1]
        normalized.add(_return_topic(term, text) if expand_aliases else term)
        numeric_unit = re.fullmatch(r"\d+(시간|일|주일|개월|원)", term)
        if numeric_unit:
            normalized.add(numeric_unit[1])
    return normalized


# Form intent is separate from law tokenization: report/plan are not law
# subjects, but they distinguish two forms for the same business workflow.
FORM_DOCUMENT_KIND = re.compile(
    r"(?:(?P<report>결과\s*(?:보고(?:서)?|요약(?:서)?)|보고서)"
    r"|(?P<plan>기안(?:문|서)?|계획서))"
    r"(?=$|[^가-힣]|(?:은|는|이|가|을|를|와|과|도|만|의|이랑|랑|하고)(?:$|[^가-힣])"
    r"|말고|제외|아닌|아니라|아니고)"
)
FORM_EXCLUDED_SUFFIX = re.compile(
    r"^\s*(?:(?:양식|서식|초안)\s*)?(?:은|는|이|가|을|를|만|도)?\s*"
    r"(?:말고(?!도)|제외|아닌|아니라|아니고|필요\s*없)"
)


def _form_kinds(text: str) -> tuple[set[str], set[str]]:
    wanted, excluded = set(), set()
    for match in FORM_DOCUMENT_KIND.finditer(text):
        destination = excluded if FORM_EXCLUDED_SUFFIX.match(text[match.end():]) else wanted
        destination.add(match.lastgroup)
    # Explicit document names take precedence over fields quoted for comparison.
    if not wanted and not excluded:
        if re.search(r"실제\s*복귀일", text):
            wanted.add("report")
        if (re.search(r"복귀\s*예정일", text)
                or re.search(r"계획(?:에|의|을|은)?\s+(?:공통|양식|서식|항목)", text)
                or re.search(r"방문\s*일정\s*(?:양식|서식)", text)):
            wanted.add("plan")
    return wanted, excluded


def form_topic_terms(text: str) -> set[str]:
    """Match literal workflow/field topics, not document genres or inferred travel."""
    # Separating an explicit compound keeps 출장 in 출장결과보고 and 외부업무
    # in 외부업무결과요약서, without changing search terms for legal references.
    text = FORM_DOCUMENT_KIND.sub(" ", text)
    return _normalized_terms(text, expand_aliases=False) - FORM_GENERIC_TERMS


def form_matches_query(query: str, form: dict[str, Any]) -> bool:
    wanted, excluded = _form_kinds(query)
    title_kinds, _ = _form_kinds(form['title'])
    if title_kinds & excluded or (wanted and not wanted & title_kinds):
        return False
    topics = form_topic_terms(query)
    title_topics = form_topic_terms(form['title'])
    if topics & title_topics:
        return True
    # The other agency calls the same registered trip workflow 외부업무.
    # Require an explicit form request and a positive business mention, not
    # 출장비, a visitor's schedule, or a form the user has excluded.
    positive_clauses = [part for part in re.split(r"[.!?。]", query)
                        if not re.search(r"필요\s*없|제외|말고(?!도)|아닌|아니라", part)]
    if (form.get('kind') in {'trip_order', 'trip_report'}
            and re.search(r"양식|서식", query)
            and any(re.search(r"출장(?=$|[^가-힣]|계획|(?:은|는|을|를|의|에)(?:$|[^가-힣]))|외부\s*(?:업무|협의)", part)
                    for part in positive_clauses)):
        return True
    # Field-only lookup is useful, but an unrelated business noun (교육/휴가,
    # or any other word absent from this field) must not be ignored. Parenthetic
    # review hints are UI guidance, not subjects that qualify a form.
    return bool(topics) and any(
        topics <= form_topic_terms(re.sub(r"\([^)]*\)", "", label))
        for label in form.get('field_labels', {}).values()
    )


def _leave_question_wording(query: str, *, ranking: bool = False) -> str:
    # Everyday leave wording is a retrieval bridge only: it never decides the
    # applicable leave, pay status or which days count. Keep it query-only and
    # bounded to an explicit leave context, not 반차량/주말농장/무급인지도.
    ending = r'(?=$|[^가-힣]|(?:은|는|이|가|을|를|의|도|에|로|과|와|부터|까지)(?=$|[^가-힣]))'
    leave = re.compile(r'(?<![가-힣])(?:연가|병가|공가|(?:가족돌봄|특별|출산|육아)?휴가)(?:기간)?'+ending)
    excluded = r'^(?:은|는|이|가|을|를|의|도)?\s*(?:아닌|아니라|아니고|말고(?!도)|제외)'
    if any(not re.search(excluded, query[m.end():]) for m in leave.finditer(query)):
        half_days = list(re.finditer(r'(?<![가-힣])반차'+ending, query))
        if any(not re.search(excluded, query[m.end():]) for m in half_days) and '반일' not in query:
            query = re.sub(r'(?<![가-힣])반차'+ending,
                           lambda m: m[0] if re.search(excluded, query[m.end():]) else '반일',
                           query) if ranking else query+' 반일 연가'
        weekend = r'(?<![가-힣])주말(?:은|는|이|을|의|도|에)?\s*'
        inclusion = r'포함(?:(?:되는지|하는지|되나요|하나요|될까|할까)(?=$|[^가-힣])|'+ending+r')'
        day_action = r'(?:산입|계산)'+ending+r'|(?:끼면|끼는|끼어|낀|끼었|빼면|빼는|빼야)(?=$|[^가-힣])'
        if re.search(weekend+'(?:'+inclusion+'|'+day_action+')', query):
            # In leave-day questions, inclusion is expressed as 산입 in the
            # rule. Preserve the requested concept in lexical ranking too.
            query = re.sub('('+weekend+')'+inclusion, r'\1산입', query)
            if '토요일' not in query:
                query = re.sub(r'(?<![가-힣])주말'+ending, '토요일', query) if ranking else query+' 토요일 휴가'
        query = re.sub(r'(?<![가-힣])(유급|무급)(?:인지|인가요|인가|일까요|일까)(?=$|[^가-힣])', r'\1', query)
    return query


def _question_nouns(query: str) -> str:
    # Normalize only an explicit question ending, never the cited text or
    # embedded wording such as "근로소득인가요라는 문구".
    return re.sub(r'([가-힣]{2,})(?:인가요|입니까)(?=\s*[?？.!]?\s*$)', r'\1', query)


def _travel_question_wording(query: str, *, leave_aliases: bool = True) -> str:
    query = _question_nouns(query)
    # Query paraphrases must not add new subject words to source quotations.
    if leave_aliases:
        query = _leave_question_wording(query)
    # The work's defect-liability period is distinct from a certificate's
    # validity period. Only expand the explicit 하자보수 보증기간 phrase.
    query = WARRANTY_PERIOD.sub(lambda m: m[0] + " 하자담보책임기간 담보책임 기간", query)
    query = re.sub(r'(보증보험증권)(?:의)?\s*유효\s*기간', r'\1 유효기간 보증기간', query)
    query = re.sub(r"(?:국외|외국)\s+출장", "국외출장", query)
    query = re.sub(r"공문(?=$|\s|[의을를은는])", "공문서", query).replace("문서작성", "문서 작성")
    # A ledger name is a document alias, not an agency asset-number rule.
    query = re.sub(r"물품\s*대장(?=$|[^가-힣]|[의을를은는과와])", "물품관리대장", query)
    return query.replace("고충민원", "고충민원 민원")


# Only these packs read 가족 as their own words; elsewhere (가족여비, 가족수당) 가족 stays itself.
CONFLICT_PACKS = {"law-conflict-of-interest", "decree-conflict-of-interest"}


def _conflict_question_wording(query: str) -> str:
    """The conflict-of-interest act's own words for a family question.

    It says 가족 (제11조 채용) or 배우자·직계존속ㆍ비속 (제12조 수의계약) where people write 자녀, 아들,
    부모. "채용해도 되나요" asks about 채용.
    """
    if not re.search(_CONFLICT_GATE, query):
        return query
    query = re.sub(r"([가-힣]{2,})해도(?=\s|$)", r"\1", query)
    if re.search(r"가족|친족|배우자|자녀|아들|딸|부모|형제", query):
        query += " 가족 배우자 직계존속"
    return query


def _question_topics(query: str) -> set[str]:
    return _normalized_terms(_travel_question_wording(query)) - QUESTION_FILLER - BROAD_CONTEXT


def _explicit_heading_topics(query: str) -> set[str]:
    # Preserve prior ranking for excluded/quoted/background subjects rather
    # than guessing which clause the user still wants to emphasize.
    if re.search(r'''말고|빼고|제외|아닌|아니라|예시|문구|이미|완료|필요\s*없|필요하지\s*않|["'“”‘’「」]''', query):
        return set()
    # Merely mentioning a heading (e.g. 정보공개) must not displace the
    # deadline/form the user actually requested. This bonus is only for an
    # explicit classification question naming that subject at its end.
    requested = re.search(r'(?<![가-힣])([가-힣]{2,})(?:인가요|입니까)\s*[?？.!]?\s*$', query)
    if not requested:
        return set()
    written = _normalized_terms(requested[1], expand_aliases=False)
    return written & _law_subject_topics(query, leave_aliases=False)


def _law_subject_topics(query: str, *, leave_aliases: bool = True) -> set[str]:
    """Keep subject aliases, but do not promote a lookup facet's aliases."""
    def is_subject(term: str) -> bool:
        return (term not in LAW_LOOKUP_FACETS and not LAW_LOOKUP_VERB.match(term)
                and not LAW_LIST_CONNECTIVE.fullmatch(term)
                and not LAW_AUTHORITY_ROLE.fullmatch(term))

    query = _travel_question_wording(query, leave_aliases=leave_aliases)
    # Citation numbers identify a provision or form, not its business subject.
    # Remove before tokenization so spaced and compound references stay whole.
    query = re.sub(
        r"(?:제\s*\d+\s*(?:조|항|호)(?:\s*의\s*\d+)?\s*)+(?:서식)?"
        r"(?=(?:은|는|이|가|을|를|의|에서|에|으로|로|도|만|과|와|부터|까지)?(?:[^가-힣A-Za-z0-9]|$))",
        " ", query,
    )
    subjects = {term for term in _normalized_terms(query, expand_aliases=False)
                if is_subject(term)}
    for alias, values in ALIASES.items():
        if alias in query and is_subject(alias):
            subjects.update(_normalized_terms(" ".join(values), expand_aliases=False))
    return {_return_topic(term, query) for term in subjects if is_subject(term)} - QUESTION_FILLER - BROAD_CONTEXT


def _raw_topics(query: str) -> set[str]:
    """Topics the asker actually wrote, without alias expansion. Used for ranking, not eligibility."""
    # Narrow expense synonyms have the same meaning, unlike the broad 여비
    # expansion. Count 식비 as the requested subject when the user says 밥값.
    query = _question_nouns(query).replace("밥값", "식비").replace("식사비", "식비")
    # Same-meaning words count as the statute's own word for ranking (식사 is left out: in a
    # travel question it is 식비, not the 음식물 of the anti-graft act).
    for written, statute in (("보관 기간", "보존기간"), ("보관기간", "보존기간"), ("축의금", "경조사비"),
                             ("조의금", "경조사비"), ("부조금", "경조사비"), ("선급금", "선금급")):
        query = query.replace(written, statute)
    if re.search(_INTEGRITY_GATE, query):
        # A meal or coffee offered to an official is the act's 음식물; elsewhere it stays a meal.
        query = re.sub(r"식사|커피", "음식물", query)
    # Count the explicitly requested leave/day/pay concept once under its
    # registered wording, without scoring the broad recall expansions too.
    query = _leave_question_wording(query, ranking=True)
    normalized = re.sub(r"[^0-9a-zA-Z가-힣]+", " ", query.lower())
    raw = {part for part in normalized.split() if len(part) > 1}
    stripped = set()
    for term in raw:
        while True:
            suffix = next((part for part in QUESTION_SUFFIXES if term.endswith(part) and len(term) - len(part) >= 2), None)
            if suffix is None:
                break
            term = term[:-len(suffix)]
        if term in {"카드로", "신용카드로", "정부구매카드로", "기록물로"}:
            term = term[:-1]
        lookup = LAW_LOOKUP_VERB.match(term) or PERMISSION_RECEIPT_VERB.match(term)
        if lookup and lookup[1] in {"신청", "허가", "승인", "등록", "관리", "분류", "공개"}:
            term = lookup[1]
        stripped.add(_return_topic(term, query))
    return stripped - QUESTION_FILLER - BROAD_CONTEXT


def _eligible_source_period(source: dict[str, Any]) -> tuple[date, date] | None:
    if source.get("approval_status") != "APPROVED":
        return None
    public_law = source.get("rights_status") == "PUBLIC_LAW_NO_COPYRIGHT" and source.get("source_kind") == "PUBLIC_LAW"
    institution = (source.get("rights_status") == "INSTITUTION_PUBLISHED_ALIO"
                   and source.get("source_kind") == "INSTITUTION_RULE")
    if source.get("rights_status") != "SYNTHETIC_DEMO_ONLY" and not public_law and not institution:
        return None
    required = ("id", "title", "version", "scope", "clause", "quote", "effective_from")
    if any(not isinstance(source.get(key), str) or not source[key].strip() for key in required):
        return None
    start_text, end_text = source["effective_from"], source.get("effective_to")
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", start_text):
        return None
    # A statute or institution rule stays in force until amended; synthetic packs must state an end date.
    if end_text is None and not (public_law or institution):
        return None
    if end_text is not None and (not isinstance(end_text, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", end_text)):
        return None
    try:
        start = date.fromisoformat(start_text)
        end = date.fromisoformat(end_text) if end_text is not None else date.max
    except ValueError:
        return None
    if end < start:
        return None
    return start, end


def _current(source: dict[str, Any], on: date) -> bool:
    period = _eligible_source_period(source)
    return bool(period and period[0] <= on <= period[1])


def source_identity_conflict(pack: dict[str, Any], pack_id: str) -> bool:
    """A duplicate ID makes this pack's question-search provenance ambiguous."""
    counts = Counter(
        source["id"] for source in pack["sources"]
        if source.get("pack_id") == pack_id and isinstance(source.get("id"), str)
    )
    return any(count > 1 for count in counts.values())


def explicit_form_use(annex_clause: str, quote: str, query: str) -> bool:
    """A same-sentence positive use rule, not a passing form mention."""
    text = re.sub(r"\s+", "", quote)
    form = re.escape(re.sub(r"\s+", "", annex_clause))
    # Do not turn a quoted predicate, condition, or withdrawn rule into a
    # positive use authority. Ordinary retrieval may still show its full text.
    if re.search(r"(?:이|해당)(?:조항|규정)(?:은|을)적용하지않는다", text):
        return False
    end = r"(?=$|[.。](?![”’\"']))"
    if re.search(form + r"(?:에따라|으로)작성(?:(?:한다|하여야한다|해야한다)" + end + r"|하되|하는경우)", text):
        return True
    # A semantic annex hit alone cannot widen a named contract subject.
    if not any(any(term.startswith(topic) for term in _normalized_terms(quote))
               for topic in _law_subject_topics(query)):
        return False
    citation = r"별지제\d+호(?:의\d+)?서식"
    uses = re.finditer(
        rf"(?P<forms>{citation}(?:(?:,|또는|및|와|과){citation})*)"
        r"의표준계약서에(?:따라|의하여)계약을체결(?:하여야한다|해야한다|한다)" + end, text)
    target = re.sub(r"\s+", "", annex_clause)
    return any(target in re.findall(citation, use['forms']) for use in uses)


def record_annex_terms(source: dict[str, Any]) -> set[str]:
    """Literal document-name components, never an inferred annex body."""
    if source.get('source_kind') != 'PUBLIC_LAW' or not source.get('attachment_url'):
        return set()
    name = re.fullmatch(r'\[별(?:표|지)[^\]]+\]\s*([^()]*)\s*(?:\([^()]*\))?', source['quote'])
    if not name:
        return set()
    return {term for kind in re.findall(r'[가-힣]*(기록|점검)표', name[1])
            for term in (kind, kind + '표')}


def _trip_procedure_match(query: str, quote: str) -> bool:
    """Corroborate paired trip/action concepts in question and quoted text.

    This is lexical evidence only: it cannot relax validity, fact or semantic
    gates. Background/completed trip work is deliberately not expanded.
    """
    if not re.search(r"출장(?:[은을이의도]|에서|으로|\s|공무원|결과|복명|기간|일정)", query):
        return False
    if re.search(r"말고(?!도)|제외|아닌|아니라|필요\s*없|(?:하|꾸)지\s*않|이미|끝났|완료|냈고|제출했", query):
        return False
    if re.search(r"글꼴|글자|줄\s*간격|파일|파일명|자간|서체|크기|테두리", query):
        return False
    # Special overseas procedures cannot answer an unspecified domestic trip.
    if re.search(r"국외|해외|귀국", quote) and not re.search(r"국외|해외|귀국", query):
        return False
    report_name = re.search(
        r"출장(?:을|의)?\s*"
        r"(?:(?:다녀와서|다녀왔는데|다녀온\s*뒤|후|이후|종료\s*후|복귀\s*후|"
        r"(?:업무|용무)(?:를|을)?\s*마치고\s*돌아오면)\s*)?"
        r"(?:결과\s*보고(?:서)?|복명)", query)
    report = False
    if report_name:
        # The obligation must refer to this report, not another report later
        # in the question. A sentence boundary ends this local request.
        tail = re.split(r"[.!?;]", query[report_name.end():], maxsplit=1)[0]
        obligation = re.search(
            r"의무|내야|말로|구두|제출\s*(?:해야|하여야|하나요|할|하는|기준|절차|여부)", tail)
        if obligation:
            between = tail[:obligation.start()]
            report = not re.search(r"결과\s*보고|보고서|복명|참고해서|읽었|작성한\s*뒤|제출한|제출했", between)
    change = bool(re.search(
        r"출장\s*(?:기간|일정)(?:을|를|이|이랑|은|의)?\s*"
        r"(?:변경(?=할|해야|하는|하려|사유|절차|보고|[은을의이]?\s|$)|바꾸|바꿔|바뀌|늘려|늘리|연장)", query)
        and re.search(r"보고|지시|절차", query))
    compact = re.sub(r"\s+", "", quote)
    return bool(
        (report and "출장" in compact and "결과보고" in compact
         and "제출" in compact)
        or (change and "출장기간" in compact and "변경" in compact
            and "보고" in compact and "지시" in compact)
    )


def _compound_head_cited(token: str, cited_text: set[str], anchor: str) -> bool:
    """True when a written compound's head noun (its last three or more syllables) starts a cited term
    and its modifier is written in the same source: '민원처리기간' matches 처리기간 in the 민원 statute,
    '근로계약서' never matches a procurement 계약서."""
    return len(token) >= 5 and any(
        token[:k] in anchor and any(term.startswith(token[k:]) for term in cited_text)
        for k in range(1, len(token) - 2))


_HEADING_DF: dict[tuple, int] = {}
# Same exclusions as _explicit_heading_topics: excluded, quoted, example or completed subjects get no heading credit.
HEADING_BONUS_GUARD = re.compile(r'''말고|빼고|제외|아닌|아니라|예시|문구|이미|완료|필요\s*없|필요하지\s*않|["'“”‘’「」]''')
LOOKUP_HEADING_WORDS = {"규정", "기준", "절차", "방법", "신청", "조항", "사항", "일반", "적용", "정의", "목적"}


def _heading_words(clause: str, quote: str = "") -> set[str]:
    """Words of a provision heading '(…)', or of an annex name ('[별지 제7호서식] 정보공개 결정기간 연장 통지서')."""
    heading = re.search(r"\(([^()]+)\)", clause or "")
    if heading:
        return _normalized_terms(heading[1], expand_aliases=False)
    annex = re.match(r"\[별[지표][^\]]*\]\s*([^\n]{1,60})", quote or "") if re.match(r"별[지표]", clause or "") else None
    return _normalized_terms(annex[1], expand_aliases=False) if annex else set()


def _whole_statute(pack: dict[str, Any] | None) -> bool:
    """A full-article statute searched as a whole, not cut back to its hand-picked provisions."""
    return bool(pack and pack.get("primary_source_ids") and not pack.get("_primary_view"))


def _source_anchor(source: dict[str, Any]) -> str:
    return re.sub(r"\s+", "", f"{source.get('title', '')}{source.get('clause', '')}{source.get('quote', '')}")


def _heading_matches(token: str, words: set[str], anchor: str) -> bool:
    return any(word.startswith(token) for word in words) or _compound_head_cited(token, words, anchor)


def heading_rarity_hits(query_topics: set[str], source: dict[str, Any], pack: dict[str, Any]) -> set[str]:
    """Asked topics written in this provision's heading that at most three headings of the statute share.

    '처리기간' in 제21조(처리기간의 연장 등) counts; '정보공개', in nearly every heading of that act, does not.
    """
    words = _heading_words(source.get("clause", ""), source.get("quote", ""))
    hits = set()
    for token in query_topics:
        if len(token) < 2 or not _heading_matches(token, words, _source_anchor(source)):
            continue
        key = (pack.get("id"), pack.get("revision"), len(pack.get("sources", [])), token)
        if key not in _HEADING_DF:
            _HEADING_DF[key] = sum(1 for s in pack.get("sources", [])
                                   if _heading_matches(token, _heading_words(s.get("clause", ""), s.get("quote", "")),
                                                       _source_anchor(s)))
        if _HEADING_DF[key] <= 3:
            hits.add(token)
    return hits


def _heading_names_subject(clause: str, subjects: set[str]) -> bool:
    """A three-or-more-syllable asked subject written inside the provision heading '(…)'."""
    heading = re.search(r"\(([^()]+)\)", clause or "")
    if not heading:
        return False
    words = _normalized_terms(heading[1], expand_aliases=False)
    return any(len(subject) >= 3 and any(word.startswith(subject) for word in words) for subject in subjects)


def primary_view(packs: dict[str, dict[str, Any]], pack_ids) -> dict[str, dict[str, Any]]:
    """The packs with each full-article statute cut back to its hand-picked provisions.

    A full statute (2026-11-01) lists the provisions bundled before it in ``primary_source_ids``.
    Those are searched first, with the ranking every earlier test and measurement fixed.
    """
    view = dict(packs)
    for pid in pack_ids:
        pack = packs.get(pid)
        ids = set(pack.get("primary_source_ids") or ()) if pack else set()
        if ids:
            view[pid] = {**pack, "sources": [s for s in pack["sources"] if s.get("id") in ids], "_primary_view": True}
    return view


def ranked_sources(
    query: str,
    pack_id: str,
    as_of: str,
    packs: dict[str, dict[str, Any]] | None = None,
    limit: int = 5,
    scope_context: dict[str, str] | None = None,
    query_vector: list[float] | None = None,
    tier: str = "auto",
) -> list[tuple[float, dict[str, Any]]]:
    """Internal matching scores plus the existing bounded candidate list.

    Scores are ranking inputs, not probabilities or applicability decisions.
    The public search wrapper discards them; the bank uses them across packs.
    ``tier``: "primary" searches only the hand-picked provisions of full-article statutes, "full" the
    whole statutes (behind their topic gates), "auto" the hand-picked ones and, when they find nothing,
    the whole statutes.
    """
    packs = packs or load_packs()
    pack = packs.get(pack_id)
    if not pack:
        return []
    involved = [pack_id, *pack.get("reference_packs", [])]
    if tier in ("auto", "primary") and any(packs.get(p, {}).get("primary_source_ids") for p in involved):
        rows = _ranked_sources(query, pack_id, as_of, primary_view(packs, involved), limit, scope_context, query_vector)
        if rows or tier == "primary":
            return rows
    return _ranked_sources(query, pack_id, as_of, packs, limit, scope_context, query_vector)


def _ranked_sources(
    query: str,
    pack_id: str,
    as_of: str,
    packs: dict[str, dict[str, Any]],
    limit: int,
    scope_context: dict[str, str] | None,
    query_vector: list[float] | None,
) -> list[tuple[float, dict[str, Any]]]:
    pack = packs.get(pack_id)
    if not pack:
        return []
    # A rule citation can explain what to record, but cannot supply a case's field value.
    if asks_for_case_value(query):
        return []
    focused_query = active_focus_request(query)
    if focused_query != query:
        # This vector represents the original question, including background
        # that has just been excluded. Fall back to the active text's terms.
        query_vector = None
    query = focused_query
    if source_identity_conflict(pack, pack_id):
        return []
    if pack.get("kind") == "public_law" and not topic_gate_open(pack_id, query, packs):
        return []
    on = date.fromisoformat(as_of)
    current_sources = [
        source for source in pack["sources"]
        if source.get("pack_id") == pack_id
        and isinstance(source.get("id"), str)
        and _current(source, on)
    ]
    dimensions = {
        dimension
        for form in pack.get("forms", [])
        for dimension in form.get("scope_fields", {})
    }
    # Referenced public statutes apply to every scope of the agency pack.
    for reference in pack.get("reference_packs", []):
        law = packs.get(reference)
        if not is_reference_pack(law) or source_identity_conflict(law, reference):
            continue
        if not topic_gate_open(reference, query, packs):
            continue
        current_sources.extend(
            {**source, "applies_to": {dimension: "*" for dimension in dimensions}}
            for source in law["sources"]
            if source.get("pack_id") == reference and isinstance(source.get("id"), str) and _current(source, on)
        )
    named_scope = named_public_scope(query, packs)
    if named_scope is not None:
        current_sources = [s for s in current_sources if s.get('source_kind') != 'PUBLIC_LAW' or s['pack_id'] in named_scope]
    context = scope_context or {}
    known_scopes: dict[str, set[str]] = {dimension: set() for dimension in dimensions}
    for source in current_sources:
        applies_to = source.get("applies_to")
        if isinstance(applies_to, dict):
            for dimension in dimensions:
                value = applies_to.get(dimension)
                if isinstance(value, str) and value.strip() and value != "*":
                    known_scopes[dimension].add(value)
    if any(
        dimension not in dimensions
        or not isinstance(value, str)
        or value not in known_scopes[dimension]
        for dimension, value in context.items()
    ):
        return []
    query_tokens = _question_topics(query)
    raw_topics = _raw_topics(query)
    law_subjects = _law_subject_topics(query)
    # The statute's own words for an everyday phrase, for this pack only (KR_LAW_RAG_DOMAIN_ALIASES).
    statute_words = domain_terms(query, pack_id)
    query_tokens, raw_topics, law_subjects = (query_tokens | statute_words, raw_topics | statute_words,
                                              law_subjects | statute_words)
    heading_topics = _explicit_heading_topics(query)
    short_subject_query = bool(re.fullmatch(r'[가-힣]{3,}\s+(?:규정|기준|조항)[.?]?', query.strip()))
    # Lexical paraphrases must not independently corroborate a weak vector
    # match. Keep the pre-bridge semantic gate (e.g. family-care vs other leave).
    semantic_subjects = _law_subject_topics(query, leave_aliases=False)
    # A form mentioned as the subject of a numeric question is not itself
    # a request for a download. Require a positive request beside its name.
    record_link_request = bool(
        re.search(r'(?:양식|서식|기록표|점검표)(?:을|를|이|가|은|는|도)?\s*'
                  r'(?:함께\s*)?(?:찾아|보여|필요(?!하지|\s*없))', query))
    excluded_record_forms = re.findall(
        r'([가-힣]*(?:기록|점검)표|(?:기록|점검)\s*(?:양식|서식))'
        r'(?:\s*(?:양식|서식))?(?:을|를|이|가|은|는|도)?\s*'
        r'(?:아닌|아니라|말고(?!도)|제외|필요\s*없|필요하지\s*않)', query)
    compact_query = re.sub(r'\s+', '', query)
    named_annexes = set(re.findall(r'별지제\d+호(?:의\d+)?서식', compact_query))
    excluded_annexes = set(re.findall(
        r'(별지제\d+호(?:의\d+)?서식)(?:은|는|이|가|을|를|도|만)?'
        r'(?:말고(?!도)|제외하고|제외해(?:줘|주세요)?|아닌|아니라)', compact_query))
    wanted_annexes = named_annexes - excluded_annexes
    required_facets = query_tokens & REQUIRED_FACETS
    fact_queries = evidence_queries(query)
    # Changing the schedule is a subject, not a request for a duration.
    # A separately requested quantity still needs actual time evidence.
    if TIME_CHANGE_TOPIC.search(query) and not TIME_QUANTITY_QUESTION.search(query):
        required_facets = required_facets - {"시간"}
        # A schedule change must not match an unrelated duration rule merely
        # because both quotations contain 시간 (e.g. maternity or travel time).
        law_subjects = law_subjects - {"시간"}
        semantic_subjects = semantic_subjects - {"시간"}
    broad_query = not query_tokens
    if broad_query:
        query_tokens = tokens(query)
    conflict_wording = _conflict_question_wording(query)
    conflict_tokens = query_tokens if conflict_wording == query else _question_topics(conflict_wording)
    conflict_raw = raw_topics if conflict_wording == query else _raw_topics(conflict_wording)
    conflict_subjects = law_subjects if conflict_wording == query else _law_subject_topics(conflict_wording)
    # Bundled vectors for this pack and its referenced statutes.
    vectors: dict[str, list[float]] = {}
    for candidate in [pack, *(packs.get(ref) for ref in pack.get("reference_packs", []))]:
        if candidate and candidate.get("semantic_index"):
            vectors.update(candidate["semantic_index"]["vectors"])
    # A question vector of another size cannot be compared with these; search lexically.
    if query_vector is not None and any(len(vector) != len(query_vector) for vector in vectors.values()):
        query_vector = None
    ranked: list[tuple[float, dict[str, Any]]] = []
    eligible_sources = []
    scoped_sources = []
    for source in current_sources:
        applies_to = source.get("applies_to", {} if not dimensions else None)
        if (
            not isinstance(applies_to, dict)
            or set(applies_to) != dimensions
            or any(
                not isinstance(value, str)
                or not value.strip()
                or (value != "*" and context.get(dimension) != value)
                for dimension, value in applies_to.items()
            )
        ):
            continue
        annex_clause = re.sub(r'\s+', '', source['clause'])
        if (named_annexes and source.get('attachment_url')
                and re.fullmatch(r'별지제\d+호(?:의\d+)?서식', annex_clause)
                and (annex_clause in excluded_annexes
                     or (wanted_annexes and annex_clause not in wanted_annexes))):
            continue
        scoped_sources.append(source)
        quote = source["quote"]
        record_terms = record_annex_terms(source)
        if record_terms and any(
                re.sub(r'\s+|양식|서식', '', name) in re.sub(r'\s+', '', quote)
                for name in excluded_record_forms):
            scoped_sources.pop()
            continue
        if (re.search(r"정보\s*공개(?:가|는|를|은)?\s*(?:아닌|아니라|아니고|말고(?!도)|제외)", query)
                and "정보공개" in source["title"].replace(" ", "")):
            continue
        raw_source_text = " ".join((source["title"], source["clause"], quote))
        if source.get("source_kind") == "INSTITUTION_RULE":
            raw_source_text = re.sub(r"(?<![가-힣])([가-힣](?: [가-힣])+)(?![가-힣])", lambda m: m.group(1).replace(" ", ""), raw_source_text)
        cited_text = _normalized_terms(raw_source_text)
        if record_link_request:
            cited_text |= record_terms
        if (EXCLUDED_OVERSEAS_TRIP.search(query) and re.search(r"국외\s*출장", quote)
                and not re.search(r"국내\s*출장", quote)):
            continue
        # A newly normalized facet (기한 → 15일 이내) still needs a written
        # subject in this quotation. Do not widen the existing semantic path.
        relaxed_facets = {f for f in required_facets if f not in quote} if len(fact_queries) == 1 else set()
        if relaxed_facets and not any(
                any(term.startswith(topic) for term in _normalized_terms(quote))
                for topic in law_subjects):
            continue
        table_answer = table_holds_requested_amount(query, source)
        if len(fact_queries) == 1:
            if (not law_request_focus_supported(query, source)
                    or not (table_answer or quote_supports_requested_fact(query, quote))
                    or any(not facet_supported(facet, query, quote) for facet in required_facets
                           if not (table_answer and facet == "금액"))):
                continue
        else:
            # A schedule source need not contain the attachment in a separately
            # requested unit. A branch without its own subject cannot relax gates.
            if not any(
                law_request_focus_supported(part, source)
                and (table_holds_requested_amount(part, source) or quote_supports_requested_fact(part, quote))
                and (source.get("source_kind") != "PUBLIC_LAW"
                     or not re.search(r"양식|서식", part) or DOCUMENT_EVIDENCE.search(quote))
                and all(facet_supported(facet, part, quote)
                        for facet in _question_topics(part) & REQUIRED_FACETS
                        if not (facet == "금액" and table_holds_requested_amount(part, source)))
                and (any(any(term.startswith(topic) for term in cited_text)
                         for topic in _law_subject_topics(part))
                     # A generic contract-form branch can use a registered
                     # standard-contract annex. Do not erase a named contract
                     # subject (e.g. employment/lease), or widen all tokens.
                     or (_law_subject_topics(part) == {"계약서"}
                         and source.get("source_kind") == "PUBLIC_LAW"
                         and source.get("attachment_url")
                         and re.fullmatch(r"\[별지[^\]]+\]\s*[가-힣ㆍ·.() ]*표준계약서", quote)))
                for part in fact_queries
            ):
                continue
        eligible_sources.append(source)
        is_law = is_reference_source(source)
        # Ranking aids added with the full-article statutes (2026-11-01) apply only while a whole
        # statute is searched; the hand-picked provisions keep the ranking every earlier test fixed.
        whole = _whole_statute(packs.get(source.get("pack_id")))
        if is_law:
            # Statute text keeps particles ("일비의", "이용하는"); match on word stems. In a whole statute a
            # compound the asker wrote as one word ('민원처리기간') also matches its head noun ('처리기간').
            anchor = _source_anchor(source) if whole else ""
            citation_matches = {
                token for token in (conflict_tokens if source.get("pack_id") in CONFLICT_PACKS else query_tokens)
                if len(token) >= 2 and (any(term.startswith(token) for term in cited_text)
                                        or (whole and _compound_head_cited(token, cited_text, anchor)))
            }
        else:
            citation_matches = query_tokens & cited_text
        subject_matches = (citation_matches & (conflict_subjects if source.get("pack_id") in CONFLICT_PACKS else law_subjects)
                           if is_law else citation_matches)
        semantic_subject_matches = (
            {t for t in semantic_subjects if len(t) >= 2 and any(term.startswith(t) for term in cited_text)}
            if is_law else subject_matches
        )
        similarity = cosine(query_vector, vectors[source["id"]]) if query_vector is not None and source["id"] in vectors else None
        semantic_hit = similarity is not None and (
            similarity >= SEMANTIC_STRONG or (similarity >= SEMANTIC_WEAK and bool(semantic_subject_matches))
        )
        # A statute is long and generic; cite it only when the question names
        # at least two of its topics (or the meaning clearly matches), and
        # never on a broad one-word question.
        lexical_hit = bool(subject_matches) and not (is_law and len(citation_matches) < 2)
        # One topic is enough when the provision's own heading names it ('하자담보책임기간의 산정' →
        # 제60조(공사계약의 하자담보책임기간)); a mention in the body still needs two (2026-11-01).
        if (is_law and whole and not lexical_hit and len(query_tokens) >= 2 and not HEADING_BONUS_GUARD.search(query)
                and _heading_names_subject(source["clause"], subject_matches - LOOKUP_HEADING_WORDS)):
            lexical_hit = True
        # A complete, explicitly written clause subject can be enough even
        # when the caller adds only a generic lookup word such as 규정.
        # This does not infer a subject from the statute title or its scope.
        clause_heading = re.sub(r'제\d+(?:조(?:의\d+)?|항|호)', '', source["clause"])
        exact_heading_subject = (raw_topics & law_subjects & subject_matches
                                 & _normalized_terms(clause_heading, expand_aliases=False))
        short_heading_match = (is_law and short_subject_query and len(raw_topics & law_subjects) == 1
                and not re.search(r'말고|제외|아닌|아니라|필요\s*없', query)
                and _law_subject_topics(clause_heading) == (raw_topics & law_subjects)
                and any(len(topic) >= 3 for topic in exact_heading_subject))
        if short_heading_match:
            lexical_hit = True
        # A registered annex can have a single-word name (물품관리대장).
        # Match its complete named topics for an explicit form request; do not
        # relax fact, validity or scope gates, or infer a name from 서식 alone.
        annex_name = re.fullmatch(r"\[별지[^\]]+\]\s*(.+)", quote)
        if (is_law and source.get('attachment_url') and annex_name
                and re.search(r"양식|서식|찾아|보여", query)
                and not re.search(r"말고(?!도)|제외|아닌|아니라|필요\s*없", query)):
            named_topics = _law_subject_topics(annex_name[1])
            if named_topics and named_topics <= law_subjects:
                lexical_hit = True
        procedure_hit = is_law and _trip_procedure_match(query, quote)
        lexical_hit = lexical_hit or procedure_hit
        # The table named for the asked subject is the answer to an amount question, even when the
        # question shares only that one subject with it (eligibility gates above still apply).
        amount_table_hit = is_law and table_answer and bool(subject_matches)
        lexical_hit = lexical_hit or amount_table_hit
        if broad_query:
            lexical_hit = not is_law
        if not lexical_hit and not semantic_hit:
            continue
        # Ranking counts only words the asker wrote: alias expansion (여비 → 교통·숙박·정산)
        # keeps recall but matches every travel text equally, and a long article would
        # otherwise outrank a short, exact one. Scope is metadata: at most one point.
        source_raw = conflict_raw if source.get("pack_id") in CONFLICT_PACKS else raw_topics
        raw_matches = ({t for t in (source_raw & law_subjects if short_subject_query else source_raw) if any(term.startswith(t) for term in cited_text)} if is_law
                       else raw_topics & cited_text)
        scope_matches = query_tokens & _normalized_terms(source["scope"])
        score = (2 * len(raw_matches) + (1 if citation_matches and not raw_matches else 0)
                 + min(len(scope_matches), 1) + (6 * similarity if semantic_hit else 0))
        if short_heading_match:
            score += 2  # exact short subject outranks an incidental 규정 mention
        if amount_table_hit:
            score += 1  # for an amount question the table outranks an article that only mentions it
        # A named clause subject is stronger than an incidental mention in a
        # long article. Only explicit business topics count, never aliases or
        # lookup words (신청/기준). Eligibility above remains unchanged.
        heading = re.sub(r'제\d+(?:조(?:의\d+)?|항|호)', '', source["clause"])
        heading_names_topic = bool(is_law and heading_topics & _normalized_terms(heading, expand_aliases=False))
        if heading_names_topic:
            score += 1
        if is_law and whole and not HEADING_BONUS_GUARD.search(query):
            # Only business subjects the asker wrote count, never lookup words or aliases.
            subjects = (_normalized_terms(query, expand_aliases=False)
                        & _law_subject_topics(query, leave_aliases=False)) - LOOKUP_HEADING_WORDS
            rarity = heading_rarity_hits(subjects, source, packs.get(source["pack_id"]) or pack)
            # 2026-11-08 night (retired 7A, same-statute misses): a short article whose heading names the asked
            # subject (제69조 장기계속계약, 666자) lost to a long catch-all article (제76조 부정당업자, 5,450자) that
            # merely mentions more of the question's words. A heading hit is worth two words; a long article whose
            # heading names none of the asked subjects gives one back. A long article that is the subject (제26조
            # 수의계약) keeps its score.
            score += min(2 * len(rarity), 4)
        # Two explicit concepts support a lexical fallback, without boosting
        # already ranked results or changing the semantic corroboration gate.
        if procedure_hit:
            score = max(score, 2)
        # Prefer a rule whose subject is the requested expense over a long
        # paragraph that mentions it incidentally among several other costs.
        if any(term in query and re.match(rf"^{re.escape(topic)}(?:는|은|의|를|을|\s)", quote)
               for term, topic in SPECIFIC_EXPENSES.items()):
            score += 2
        if score > 0:
            ranked.append((score, {**source, "match_kind": "both" if lexical_hit and semantic_hit else "semantic" if semantic_hit else "lexical",
                                   "similarity": round(similarity, 3) if similarity is not None else None}))
    # The agency's own approved rules get a bonus, not absolute precedence: a
    # synthetic rule that shares one word must not outrank a statute that
    # answers the question.
    ranked.sort(key=lambda pair: (-(pair[0] + (0 if pair[1].get("source_kind") == "PUBLIC_LAW" else 1.5)), pair[1]["id"]))
    scores = {(source['pack_id'], source['id']): score for score, source in ranked}
    ordered = [source for _, source in ranked]
    if ordered:
        # A same-article definition or explicitly requested condition can explain the
        # leading paragraph despite low embedding similarity (e.g. 제1항에서
        # "소속 기관의 장"이란...). Expand only that explicit reference, after
        # the same validity/scope/fact gates, never arbitrary neighboring text.
        parent = ordered[0]
        match = re.fullmatch(r"(LAW-\d+-제\d+조(?:의\d+)?)-제(\d+)항", parent["id"])
        if match:
            related = [source for source in eligible_sources
                       if source['id'] != parent['id']
                       and source['pack_id'] == parent['pack_id']
                       and source['id'].startswith(match[1]+'-제')
                       and (re.match(rf'^제{match[2]}항에서\s*.+?이란', source['quote'])
                            or (CONDITION_QUESTION.search(query)
                                and re.match(rf'^제{match[2]}항(?:의|에\s*따른)\s', source['quote'])
                                and CONDITION_EVIDENCE.search(source['quote'])))]
            related_ids = {(source['pack_id'],source['id']) for source in related}
            ordered = [parent, *[{**s,'match_kind':'context','similarity':None,
                                  'related_context_of':parent['id']} for s in related],
                       *[s for s in ordered[1:] if (s['pack_id'],s['id']) not in related_ids]]
    if re.search(r"양식|서식", query) or record_link_request:
        # In a whole statute a form the provision names sits beside it even when
        # the form also matched on its own further down: many similar forms tie
        # and the named one would otherwise fall past the limit.
        fixed = {(s['pack_id'], s['id']) for s in ordered if not _whole_statute(packs.get(s['pack_id']))}
        seen = set()
        expanded = []
        for parent in ordered:
            if (parent['pack_id'], parent['id']) in seen:
                continue
            seen.add((parent['pack_id'], parent['id']))
            expanded.append(parent)
            for annex in scoped_sources:
                key = (annex['pack_id'], annex['id'])
                if (key not in seen and key not in fixed and annex['pack_id'] == parent['pack_id']
                        and annex.get('attachment_url')
                        and (annex['clause'].startswith('별지 ')
                             or (record_link_request and annex['clause'].startswith('별표 ')
                                 and record_annex_terms(annex)))
                        and re.search(re.escape(annex['clause'].replace(' ', '')) + r'(?!\d|의\d)',
                                      parent['quote'].replace(' ', ''))):
                    seen.add(key)
                    expanded.append({**annex, 'match_kind': 'context', 'similarity': None,
                                     'related_context_of': parent['id']})
        # Keep every existing hit ahead of reverse context. A found annex may
        # name the form without explaining which provision requires its use.
        # Only an explicit drafting rule for that exact form in the same pack
        # can supplement it, after the normal validity/scope/fact gates above.
        authorities = []
        for annex in expanded:
            if (annex.get('source_kind') != 'PUBLIC_LAW'
                    or not annex.get('attachment_url')
                    or not annex['clause'].startswith('별지 ')):
                continue
            for source in eligible_sources:
                key = (source['pack_id'], source['id'])
                if (key not in seen and source['pack_id'] == annex['pack_id']
                        and source.get('source_kind') == 'PUBLIC_LAW'
                        and explicit_form_use(annex['clause'], source['quote'], query)):
                    seen.add(key)
                    authorities.append({**source, 'match_kind': 'context', 'similarity': None,
                                        'related_context_of': annex.get('related_context_of', annex['id'])})
        ordered = [*expanded, *authorities]
    return [(scores[(source['pack_id'], source.get('related_context_of', source['id']))],
             {**public_source(source, dimensions), "synthetic": not is_reference_source(source),
             "match_kind": source["match_kind"], "similarity": source["similarity"],
             **({'related_context_of':source['related_context_of']} if 'related_context_of' in source else {})})
            for source in ordered[:limit]]


def search_sources(
    query: str,
    pack_id: str,
    as_of: str,
    packs: dict[str, dict[str, Any]] | None = None,
    limit: int = 5,
    scope_context: dict[str, str] | None = None,
    query_vector: list[float] | None = None,
    tier: str = "auto",
) -> list[dict[str, Any]]:
    return [source for _, source in ranked_sources(
        query, pack_id, as_of, packs, limit, scope_context, query_vector, tier
    )]


def delegation_context(query: str, as_of: str, items: list[dict[str, Any]],
                       packs: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Supplement found statutes with explicit, topic-matched decree references.

    The caller supplies only the agency's registered public packs. Existing
    results retain their order and metadata; this does not decide applicability.
    """
    if asks_for_case_value(query):
        return items
    on = date.fromisoformat(as_of)
    topics = {t.replace('검수조서', '검사조서') for t in _law_subject_topics(query)}
    seen = {(s['pack_id'], s['id']) for s in items}
    additions = []
    for pid, pack in packs.items():
        if pack.get('kind') != 'public_law' or source_identity_conflict(pack, pid):
            continue
        for child in pack['sources']:
            if ((pid, child.get('id')) in seen or child.get('pack_id') != pid
                    or child.get('source_kind') != 'PUBLIC_LAW' or not _current(child, on)
                    or child.get('applies_to', {}) != {}):
                continue
            ref = re.match(r'^법\s*제(\d+조(?:의\d+)?)\s*제(\d+)항\s*(단서)?\s*(?:에서|의\s*규정에\s*의하여)', child['quote'])
            heading = re.sub(r'^제\d+조(?:의\d+)?', '', child['clause'])
            # Match the heading's named subject, not a shared action such as
            # 작성/생략 that could amplify an unrelated semantic parent.
            nouns = re.findall(r'[가-힣]+', heading)
            subject = nouns[0].removesuffix('의') if nouns else ''
            matched_topics = {t for t in topics if len(t) >= 2 and t == subject}
            if not ref or not matched_topics:
                continue
            for parent in items:
                parent_pack = packs.get(parent['pack_id'])
                if (not parent_pack or parent.get('match_kind') == 'context'
                        or source_identity_conflict(parent_pack, parent['pack_id'])
                        or child['title'] != parent['title'] + ' 시행령'
                        or not re.match(r'^제' + re.escape(ref[1]) + r'(?:\(|$)', parent['clause'])):
                    continue
                raw = next((s for s in parent_pack['sources'] if s.get('id') == parent['id']), None)
                if (not raw or raw.get('pack_id') != parent['pack_id']
                        or raw.get('source_kind') != 'PUBLIC_LAW' or not _current(raw, on)
                        or raw.get('applies_to', {}) != {}
                        or any(raw.get(k) != parent.get(k) for k in ('title', 'quote', 'clause'))):
                    continue
                paragraphs = dict(re.findall(r'([①-⑳])([^①-⑳]*)', raw['quote']))
                number = int(ref[2])
                paragraph = paragraphs.get(chr(ord('①') + number - 1), '') if 1 <= number <= 20 else ''
                main, _, proviso = paragraph.partition('다만,')
                delegated = proviso if ref[3] else main
                quoted_objects = re.findall(r'[“"](대통령령으로\s*정하는[^”"]+)[”"]', child['quote'])
                if (not re.search(r'대통령령으로\s*정하는', delegated)
                        # A definition introduced by "에서" must expose a
                        # recognized delegated object; unknown quoting fails closed.
                        or (ref[0].endswith('에서') and not quoted_objects)
                        or any(re.sub(r'\s+', '', term) not in re.sub(r'\s+', '', delegated)
                               for term in quoted_objects)
                        or not any(t in paragraph for t in matched_topics)
                        or not quote_supports_requested_fact(query, paragraph + ' ' + child['quote'])
                        or not all(facet_supported(f, query, child['quote'])
                                   for f in _question_topics(query) & REQUIRED_FACETS)):
                    continue
                additions.append({**public_source(child, set()), 'synthetic': False,
                                  'match_kind': 'context', 'similarity': None,
                                  'related_context_of': parent['id'],
                                  'related_context_pack_id': parent['pack_id'],
                                  'context_relation': 'statutory_delegation'})
                seen.add((pid, child['id']))
                break
    return [*items, *additions]


def current_sources_by_ids(pack: dict[str, Any], source_ids: list[str], as_of: str) -> list[dict[str, Any]]:
    """Resolve form-owned evidence links without depending on query word overlap."""
    on = date.fromisoformat(as_of)
    sources: dict[str, dict[str, Any]] = {}
    duplicates: set[str] = set()
    for source in pack["sources"]:
        if source.get("pack_id") != pack["id"]:
            continue
        source_id = source.get("id")
        if source_id in sources:
            duplicates.add(source_id)
        sources[source_id] = source
    return [dict(sources[source_id]) for source_id in source_ids if source_id in sources and source_id not in duplicates and _current(sources[source_id], on)]


def expired_sources_by_ids(pack: dict[str, Any], source_ids: list[str], as_of: str) -> list[dict[str, Any]]:
    """Return uniquely linked, approved synthetic sources that expired before the requested date."""
    on = date.fromisoformat(as_of)
    sources: dict[str, dict[str, Any]] = {}
    duplicates: set[str] = set()
    for source in pack["sources"]:
        if source.get("pack_id") != pack["id"]:
            continue
        source_id = source.get("id")
        if source_id in sources:
            duplicates.add(source_id)
        sources[source_id] = source
    expired = []
    for source_id in source_ids:
        source = sources.get(source_id)
        period = _eligible_source_period(source) if source and source_id not in duplicates else None
        if period and period[0] <= on and period[1] < on:
            expired.append(dict(source))
    return expired

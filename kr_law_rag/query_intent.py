"""Pure request analysis. No search, network, database, model or environment access.

Versioned source spans retain quotations and inactive context. API integration is
separate; these analysis results never confirm a document or legal applicability.
"""
from __future__ import annotations
from dataclasses import dataclass, asdict, replace
import re
from kr_law_rag.request_scope import (bind_lookup, resource_subject_is_omitted,
                               BACKGROUND_TRANSITION, excludes_named_request)

CASE_VALUE_QUESTION = re.compile(
    r"(?:^|\s)(?:출장지|방문지|목적지|복귀일|출발일|출장일|방문일|목적|일정|승인번호|귀국일|(?:복귀|귀국)\s*(?:날짜|일자)|(?:돌아온|복귀한|귀국한)\s*(?:날짜|일자|날))"
    r"\s*(?:은|는|이|가|을|를|(?:만|도)(?:은|는|을|를)?)?\s*"
    r"(?:(?:언제|어디|무엇|뭐)(?:인가요|입니까|였나요|였습니까|였어(?:요)?|인가|야|죠|[?？]|$)(?=$|\s|[.?？!])"
    r"|(?:언제|어디|무엇|뭐)(?:인지|였는지|이었는지)\s*(?:좀\s*)?(?:(?:알려|말해|보여|확인해|조회해|찾아)\s*(?:줘(?:요)?|주세요)(?=$|\s|[,.?？!])|궁금(?:해|해요|합니다)(?=$|\s|[.?？!])|[?？]|$)"
    r"|어떻게\s*(?:되나요|됩니까|될까요|됐나요)(?=$|\s|[.?？!])"
    r"|(?:좀\s*)?(?:알려|말해|보여|확인해|조회해|찾아)\s*(?:줘(?:요)?|주세요)(?=$|\s|[,.?？!])"
    r"|[?？](?=$|\s))"
)
TRIP_HISTORY_DESTINATION_QUESTION = re.compile(r"어디(?:로|에)?\s+출장\s*(?:갔|다녀왔)")
DATED_MEETING_HISTORY_QUESTION = re.compile(
    r"(?:회의|간담회).*"
    r"(?:어디(?:서|에)?\s*(?:했|열렸|진행)|장소\s*(?:는|가|를)?\s*(?:알려|확인|어디(?:야|였)))"
)
RECORD_DATE = re.compile(r"\d{1,2}월\s*\d{1,2}일")

# Ask for the stored balance/history itself, not rules about using or calculating it.
LEAVE_RECORD_FIELD = (
    r"(?:(?:남은|잔여|남아\s*있는|사용한)\s*(?:연가|연차|휴가)(?:\s*(?:일수|시간|현황))?"
    r"|(?:연가|연차|휴가)\s*(?:사용\s*(?:내역|기록)|잔여\s*(?:일수|시간|현황)))"
)
# Match a request/question predicate, not a stem shared by conditional clauses.
LEAVE_REMAINING_QUESTION = (
    r"(?:남았(?:나요|습니까|는지|어요|어|니)|남아\s*(?:있(?:나요|습니까|는지|어요|어)|요))(?=$|\s|[.?？!])"
)
LEAVE_RECORD_REQUEST = re.compile(
    LEAVE_RECORD_FIELD + r"\s*(?:은|는|이|가|을|를)?\s*(?:총\s*)?"
    r"(?:(?:며칠|몇\s*(?:일|시간)|얼마(?:나)?)\s*"
    r"(?:인(?:지|가)|입니까|이(?:에요|야|죠)|되(?:나요|었|어)|" + LEAVE_REMAINING_QUESTION + r"|[?？]|$)"
    r"|어떻게\s*되(?:나요|었나요|는지)"
    r"|(?:좀\s*)?(?:(?:알려|보여)\s*(?:줘|주세요|주세|주실|주시|주셔|줄|주고|달라)"
    r"|(?:확인|조회)(?:해)?\s*(?:줘|주세요|주세|주실|주시|주셔|줄|주고|달라|부탁))|[?？])"
)
LEAVE_REMAINING_REQUEST = re.compile(
    r"(?:연가|연차|휴가)(?:\s*(?:일수|시간))?\s*(?:은|는|이|가)?\s*"
    r"(?:얼마나|며칠|몇\s*(?:일|시간))\s*" + LEAVE_REMAINING_QUESTION
)


ACTUAL_ATTENDANCE_QUESTION = re.compile(
    r"실제\s*(?:참석|참여)\s*(?:인원|인원수|자\s*수)(?:은|는|이|가|을|를)?\s*"
    r"(?:몇\s*명(?:이야|인가요|입니까|이었나요|이었어(?:요)?)(?=$|\s|[.?？!])"
    r"|몇\s*명(?:인지|이었는지)?\s*(?:[?？]|$)"
    r"|(?:몇\s*명(?:인지|이었는지)\s*)?(?:좀\s*)?(?:알려|보여|확인해)\s*(?:줘(?:요)?|주세요)(?=$|\s|[.?？!]))"
)


# Bind the amount to a completed payment or an explicitly actual expense.
# Request endings must not consume modifiers such as "알려주는 규정".
PAYMENT_RECORD_REQUEST = re.compile(
    r"(?:(?:지급한|지출한|수령한|입금된|받은)\s*(?:실제\s*)?(?:금액|내역)"
    r"|실제\s*(?:(?:지급|지출|수령|입금)\s*금액|수령액|지급액|지출액)"
    r"|(?:지급|지출|수령|입금)\s*내역)"
    r"\s*(?:은|는|이|가|을|를)?\s*"
    r"(?:얼마(?:인가요|입니까|야|예요|였나요)(?=$|[.?？!](?:\s|$))"
    r"|(?:얼마인지\s*)?(?:알려|보여|확인해|조회해)\s*(?:줘(?:요)?|주세요)(?=$|[.?？!](?:\s|$))"
    r"|[?？](?=$|\s))"
    r"|얼마(?:를|나)?\s*(?:지급했|지출했|수령했|받았)"
    r"(?:나요|습니까|어(?:요)?|는지\s*(?:알려|보여|확인해|조회해)\s*(?:줘(?:요)?|주세요))(?=$|[.?？!](?:\s|$))"
)


# Stored personal history is distinct from a rule governing how to check it.
# Bind a record field/completed event to an active request predicate, not merely
# to a word such as 참석 or 확인. Quoted text is already masked by analyze_query.
_ACTIVE_RECORD_END = (
    r"(?:(?:알려|보여)\s*(?:줘(?:요)?|주세요|주고)"
    r"|(?:확인|조회)(?:해)?\s*(?:줘(?:요)?|주세요|주고|하고))(?=$|\s|[,.!?？])"
)
_PERSONAL_LEAVE_RECORD = re.compile(
    r"(?:연가|연차|휴가|병가|공가|특별휴가)\s*사용\s*(?:일수|시간|내역|기록)"
    r"(?:은|는|이|가|을|를)?\s*(?:(?:현재|지금까지|올해|이번\s*달)\s*)*"
    r"(?:(?:며칠|몇\s*(?:일|시간)|얼마(?:나)?)\s*(?:인가요|입니까|예요|야)(?=$|\s|[,.!?？])"
    r"|(?:(?:며칠|몇\s*(?:일|시간)|얼마(?:나)?)\s*(?:인지|인지를|였는지)\s*)?"+_ACTIVE_RECORD_END+r")"
)
_PERSONAL_EVENT_RECORD = re.compile(
    r"(?:제가|내가|저희가|우리가|실제(?:로)?)[^.!?？。]{0,60}?"
    r"(?:참석|참여|출석)했(?:나요|습니까|어요|니)(?=$|\s|[,.!?？])"
    r"|(?:제가|내가|저희가|우리가|실제(?:로)?)[^.!?？。]{0,60}?"
    r"(?:참석|참여|출석)했는지\s*"+_ACTIVE_RECORD_END
)


def personal_record_request(query: str) -> bool:
    for pattern in (_PERSONAL_LEAVE_RECORD,_PERSONAL_EVENT_RECORD):
        for match in pattern.finditer(query):
            tail=query[match.end():]
            # A completed/ongoing check or a governed process is background,
            # not a new instruction to retrieve the person's record.
            if re.match(r'\s*(?:있|계|나서|난\s*뒤|싶을\s*때)',tail):continue
            if re.match(r'\s*[^,.!?？]{0,35}(?:하는|되는|쓰는|하도록\s*한)\s*(?:규정|기준|절차|서식|시스템)',tail):continue
            return True
    return False


def leave_record_request(query: str) -> bool:
    for match in LEAVE_RECORD_REQUEST.finditer(query):
        tail=query[match.end():]
        if re.match(r'\s*(?:확인|조회|기재|기록|계산)(?:하는|할|한|해야|하도록)',tail):continue
        if re.match(r'\s*(?:에\s*따라|를?\s*기준으로)',tail):continue
        return True
    return False


def payment_record_object(value: str) -> bool:
    """Record-valued nominal shared by definite and ambiguous scope checks."""
    return bool(re.search(
        r'(?:지급|지출|수령|입금)\s*내역$'
        r'|실제\s*(?:(?:지급|지출|수령|입금)\s*금액|수령액|지급액|지출액)$'
        r'|(?:지급한|지출한|수령한|입금된|받은)\s*(?:실제\s*)?금액$',value))


def explicit_record_request(query: str) -> bool:
    """Bind record objects to interrogative or shared lookup predicates.

    A form mentioned elsewhere cannot exempt an independent record request;
    a relative description of what a form records is not such a request.
    """
    attendance = re.search(
        r'(?:참석자|참여자)(?:은|는|이|가)?\s*누구(?:였나요|였습니까|였어(?:요)?)[.!?？]?\s*$'
        r'|누가\s*(?:참석|참여)했(?:나요|습니까|어(?:요)?)[.!?？]?\s*$', query)
    frame=bind_lookup(query)
    payment=bool(frame and any(
        not obj.children and payment_record_object(query[obj.span.start:obj.span.end])
        for obj in frame.objects))
    return bool(attendance or payment)


def legacy_case_value_request(query: str) -> bool:
    return (personal_record_request(query)
            or ACTUAL_ATTENDANCE_QUESTION.search(query) is not None
            or PAYMENT_RECORD_REQUEST.search(query) is not None
            or leave_record_request(query)
            or LEAVE_REMAINING_REQUEST.search(query) is not None
            or CASE_VALUE_QUESTION.search(query) is not None
            or TRIP_HISTORY_DESTINATION_QUESTION.search(query) is not None
            or bool(RECORD_DATE.search(query) and DATED_MEETING_HISTORY_QUESTION.search(query)))


@dataclass(frozen=True)
class Span:
    start: int
    end: int

@dataclass(frozen=True)
class Relation:
    rule_id: str
    kind: str
    span: Span

@dataclass(frozen=True)
class RequestUnit:
    id: str
    span: Span
    context_spans: tuple[Span, ...]
    kind: str
    facets: tuple[str, ...]
    families: tuple[str, ...]
    query_text: str

@dataclass(frozen=True)
class QueryAnalysis:
    version: str
    status: str
    units: tuple[RequestUnit, ...]
    clarification: dict | None
    relations: tuple[Relation, ...] = ()

# Grammar markers identify relationships; no source IDs or ranking scores occur
# here. Each removal/split has a corresponding source interval in the trace.
_INACTIVE = BACKGROUND_TRANSITION
_REQUEST = re.compile(r'(?:알려|찾아|보여|조회해|확인해|말해)\s*(?:줘요?|주세요|주고)')
_RELATIVE = re.compile(r'라는\s*질문|(?:기록|기재|적어야|작성|조회|알려).{0,35}(?:하는|한|할|주는|있는|있던|계신|싶을|도록|되는|쓰는)|언제인가에\s*따라')
_LINKED_RELATIVE = re.compile(r'^(?:있는|있던|계신|나서|난\s*뒤|싶을\s*때)|(?:하는|쓰는|되는)\s*(?:시스템|절차)|하도록\s*한\s*규정')
_POLICY = re.compile(r'안내|조항|한도|주기|궁금|원칙|사유|기간|언제까지|신청|여부|유급|무급|포함|단위|승인|여비|첨부|야\s*(?:하|되)|되나요|검사|제출|어야|하여야|필요한지|어떻게|얼마나\s*자주|언제부터|같은지|확정되는지|유출\s*방지|허가|누구의|조치|처리|계산|공개|카드|결제|규정|규칙|법령|법률|조문|근거|기준|기한|절차|방법|권한|요건|조건|표기|표현|붙임|정산|근무|며칠|적나요|쓰는지|적는지')
# A limit or permission question about an amount asks for the rule (its 별표 holds the figure),
# not a person's own spending, which stays out of rule search (2026-10-31).
_AMOUNT_RULE = re.compile(r'상한|하한|가액|단가|(?:얼마|몇\s*만?\s*원)\s*까지|받아도\s*(?:돼|되|괜찮)|받을\s*수\s*있'
                          r'|(?:일비|식비|숙박비|숙박료|운임|체재비)(?:[^.?!]{0,12}얼마|(?:은|는|이|가|도)?\s*[?？]\s*$)')
_OWN_AMOUNT = re.compile(r'실제|지난|이번\s*달|썼|냈|받은|지출한|사용한|였지|였는지|얼마였')
# Whether a rule covers a case ('해당하나요', '신고 대상인가요', '위반인가요') asks for that rule.
# The answer shows its articles, never a ruling; the chat says 적용 여부 is the officer's call (2026-11-01).
_APPLICABILITY = re.compile(
    r'(?:해당|성립|의미)(?:하|되|할\s*수\s*있|될\s*수\s*있)(?:나요|는지|습니까|는가|을까요)'
    r'|(?:해당|성립)(?:합니까|됩니까)'
    r'|(?:대상|위반|예외|가능)(?:인가요|인가|인지|입니까|일까요)'
    r'|가능(?:한가요|한지|합니까|할까요)'
    r'|[가-힣]\s*수\s*있(?:나요|는지|습니까|을까요)'
    r'|(?:되|하)지\s*않(?:나요|는지|습니까)'
    r'|아닌가요|아닌지|아닙니까'
    r'|(?:이란|란)\s*무엇'
    r'|어디까지(?:인가요|인지|입니까)')
# A plain statement before a question describes the case ('저는 시청 주무관입니다.'); it is that
# question's context, not a request of its own. Wishes ('궁금합니다') and reported lookups are not.
_CASE_STATEMENT = re.compile(r'(?:니다|어요|아요|에요|예요|인데요|거든요|었다|였다|이다|한다|했다)\s*[.]?$')
_STATEMENT_REQUEST = re.compile(r'궁금|알고\s*싶|싶습니다|싶어요|필요합니다|필요해요|부탁|문의|바랍니다|주시기|알려|확인|검토|조회|찾'
                                r'|바람\s*[.]?$|요망|요청(?:함|합니다|드립니다|드림)')
# Indirect and polite question endings ('저촉되는지요?', '적용을 받는지?', '문제가 될까요?') and a bare
# topic question ('직무관련자의 범위는?') ask for the rule as the direct forms above do (2026-11-01).
_INDIRECT_QUESTION = re.compile(
    r'(?:는|은|인|한|된|던|을|할|될|일)지(?:요)?\s*[?？]'
    r'|(?:는|은|인|한)지요\s*[.]?\s*$'
    r'|(?:될|일)까요'
    r'|(?:처벌|제재|징계|과태료|불이익|적용)(?:을|를)?\s*받(?:나요|습니까|는지|을까요|게\s*되나요)'
    r'|맞(?:나요|습니까)'
    r'|(?:범위|의미|정의|차이|책임|효력|대상|예외|종류|주체|요건|시점|기한)(?:은|는)\s*[?？]\s*$'
    r'|[가-힣](?:이란|란)\s*[?？]\s*$')
# A FAQ-style topic phrase ('입찰보증금 면제대상', '중복민원과 반복민원의 차이점', '계약금액 조정은!') names the
# rule it asks about, unless it is about the asker's own record ('제 연가 일수 산정') (2026-11-01).
# A bare '조정' ends ordinary statements ('회의 일정 조정'); it counts only as a topic ('계약금액 조정은!').
_TOPIC_PHRASE = re.compile(r'(?:(?:범위|차이점|면제\s*대상|대상|종류|구분|임기|산정|요건)(?:은|는)?|조정(?:은|는))'
                           r'\s*[?？!]?\s*$')
# An inquiry title ('수의계약 관련 질의', '용역 변경계약 시점문의', '~에 관한 문의드립니다.') names its topic and
# asks about it: 조달청 해석사례 titles were asked back 35 of 113 times (2026-11-03 dev set) although
# each names what it is about. A cited article ('국가계약법 시행령 제26조') asks for that rule. A title
# that is only the inquiry word ('문의드립니다', '관련 문의') still asks back: there is no topic to search.
_INQUIRY_TITLE = re.compile(r'(?:문의|질의)(?:\s*(?:사항|합니다|드립니다|드려요|입니다|드림))?\s*(?:\([^()]*\))?\s*[.!]?\s*$'
                            r'|(?:관련|에\s*대한|에\s*관한)\s*(?:문의|질의)')
_CITED_ARTICLE = re.compile(r'(?:법|령|규칙|규정|기준|조건)\s*(?:시행령|시행규칙)?\s*제\s*\d+\s*조')
# '공고' with a statute or procurement word is a rule question (재공고입찰, 입찰공고 기간, 긴급공고), not a
# municipal support-program notice; 지원사업·모집 still mean a notice (2026-11-09, 16/17 held-out hits were empty).
_STATUTE_NOTICE_WORD = re.compile(r'입찰|낙찰|유찰|계약|수의|견적|조달|(?<![방편])법(?:률)?(?![인])|시행령|시행규칙|예규|제\s*\d+\s*조')


# A noun-phrase title that names a contract subject ('보상지연으로 인한 물가변동', '디지털서비스 계약 관련',
# '수의계약 체결 후 상호 및 대표자 변경') is a rule question even without an inquiry word: 조달청 해석사례
# titles of this shape were asked back 49 of 279 times (2026-11-08 retired set 7A). It must name a contract
# word, end in a noun (no predicate ending, no question mark), be short (40 chars), and not be about 청렴.
# The word list is a copy of app.search's _CONTRACT_GATE and _CONTRACT_COST_WORDS plus title-only words
# (query_intent must not import search); tests/test_query_intent_contract_titles.py pins them in step (A', 2026-11-08 night:
# '날씨로 인한 공기연장 관련', '지체상금 산정 관련' were still asked back).
_CONTRACT_TITLE_WORDS = re.compile(r'계약|입찰|낙찰|개찰|수의|물가\s*변동|설계\s*변경|선금|하도급|용역|조달|부정당'
                                   r'|추정\s*가격|예정\s*가격|유찰|공동\s*도급|과업'
                                   r'|견적|하자|지체상금|검사|검수|협상|제안서|발주|납품|보증금'
                                   r'|보험료|정산|단가|노임|간접\s*(?:노무)?비|개산|공기\s*연장|공사\s*(?:중지|기간)|사전\s*규격'
                                   r'|규격\s*(?:공개|수정|변경)|품질\s*시험|승률|일위\s*대가|손료'
                                   r'|원가|제비율|사급\s*자재|공사비|낙찰률|기성|대가|자재비|제잡비|설계')
_INTEGRITY_TITLE_WORDS = re.compile(r'청탁|김영란|금품|선물|상품권|향응|이해\s*충돌|청렴|행동\s*강령')
# A bare parenthetical after a title ('…문의 입니다.(수의계약)') belongs to that title.
_PAREN_NOTE = re.compile(r'^\s*\([^()]{1,40}\)\s*$')


_PREDICATE_END = re.compile(r'(?:다|요|까|니|죠|음|함|임|네|데|고|며|서)\s*[.!]?\s*$')


def _contract_title(text: str) -> bool:
    v = text.strip().strip('.!')
    if not (4 <= len(v) <= 40) or re.search(r'[?？]', v) or _PREDICATE_END.search(v):
        return False
    # A list item ('가. 동생 회사의 입찰 참여'), a heading or a bare parenthetical is a fragment of its question.
    if _LIST_ITEM.match(v) or _HEADING.match(v) or _PAREN_NOTE.match(v):
        return False
    if len(v.split()) < 2 and len(v) < 6:
        return False
    return bool(_CONTRACT_TITLE_WORDS.search(v)) and not _INTEGRITY_TITLE_WORDS.search(v) and not _RECORD_VALUE.search(v)


def _inquiry_title_with_topic(text: str) -> bool:
    return bool(_INQUIRY_TITLE.search(text)) and len(re.sub(r'(?:관련|에\s*대한|에\s*관한)?\s*(?:문의|질의).*$', '', text).strip()) >= 2


_QUOTED_TERM_NOUN = re.compile(r'제한|상한|하한|기준|사유|규정|법령|조문|절차|요건|면제|회피|기피|신고|계약|수당|여비|휴가|징계|보증금|지체상금')
_QUOTED_LOOKUP_END = re.compile(r'(?:알려|찾아|보여|확인해|조회해)\s*(?:줘요?|주세요|주고)|어떻게\s*되(?:나요|습니까)|[?？]\s*$')


def _quoted_rule_term_lookup(text: str, raw: str, v: str, span: Span, quotes: list[Span]) -> bool:
    """Allow short quoted legal terms ('"수의계약 체결 제한" 알려줘') without unmasking arbitrary quoted records/clauses."""
    if _FIRST_PERSON.search(raw) or _OWN_AMOUNT.search(raw) or _RECORD_VALUE.search(raw) or _EXAMPLE.search(raw):
        return False
    if explicit_record_request(raw) or legacy_case_value_request(raw):
        return False
    if not (_REQUEST.search(v) or _INDIRECT_QUESTION.search(v) or _QUOTED_LOOKUP_END.search(v)):
        return False
    for q in quotes:
        if span.start <= q.start and q.end <= span.end:
            inner = text[q.start + 1:q.end - 1].strip()
            if not (2 <= len(inner) <= 32):
                continue
            if re.search(r'(?:다|요|습니다|습니까|까|나요|는지)\s*[.?？!]?$', inner):
                continue
            if (_POLICY.search(inner) or _AMOUNT_RULE.search(inner) or _TOPIC_PHRASE.search(inner)
                    or _CITED_ARTICLE.search(inner) or _contract_title(inner) or _QUOTED_TERM_NOUN.search(inner)):
                return True
    return False
# '제 1조' is an article number, not 'my'.
_FIRST_PERSON = re.compile(r'(?:^|\s)(?:제(?!\s*\d)|저의|나의|내|우리)\s')
# A value of one's own past record ('얼마였는지', '며칠 남았는지') is a record lookup, not a rule question.
_RECORD_VALUE = re.compile(r'(?:얼마|언제|누구|누가|며칠|몇)[^.?!？]{0,15}(?:였|었|았|했)')
# A question whose only subject is a bare demonstrative ('이거 해당하는지?') has nothing to search for.
_BARE_DEMONSTRATIVE = re.compile(r'^\s*(?:이|그|저)(?:거|것|게|건)(?:도|은|는|이|가|을|를|만)?(?=\s|[?？]|$)')
# A list item ('- 5만원 상품권 수령', '가. 동생 회사 입찰') or a heading ('[질의 요지]') belongs to the
# question it sits in; on its own it asks nothing. A bullet needs a following space: '○○군' is a placeholder name.
_LIST_ITEM = re.compile(r'^\s*(?:[-·•※▪◦○●■□◆◇▶→](?=\s)|\(?\d{1,2}[.)]|\(?[가-하][.)]|[①-⑳]|[A-Za-z][.)])\s*')
_HEADING = re.compile(r'^\s*[\[【<〈(（]?\s*(?:질의|질문|문의|사실\s*관계|사안|사례|요지|배경|상황|개요)'
                      r'(?:\s*(?:요지|내용|사항|개요))?\s*[\]】>〉)）:：]?\s*$')


def _nominal_statement(value: str) -> bool:
    """개조식 사례 문장: a period after a final syllable with ㅁ batchim ('있음.', '체결함.', '상황임.')."""
    m = re.search(r'([가-힣])\s*\.\s*$', value)
    return bool(m) and (ord(m[1]) - 0xAC00) % 28 == 16
# The requested object is distinct from a form mentioned as its subject.
# Anchor to the request ending so a rule word inside a form description does
# not turn '근거를 적는 서식을 찾아줘' into a rule lookup.
_RULE_REQUEST_OBJECT = re.compile(
    r'(?:근거|조문|조항|규정|기준|기한)(?:[을를은는이가도만]+)?\s*'
    r'(?:찾아|알려|확인|보여)[^.!?？]{0,16}[.!?？]?\s*$'
    r'|언제(?:부터|까지)?[^.!?？]{0,45}(?:하나요|해야\s*하나요|하는지|해야\s*하는지)[.!?？]?\s*$'
)
_EXAMPLE = re.compile(r'예시|가상|가정')
_NEW_RECORD = re.compile(r'(?:누가\s*참석했|참석자.{0,8}누구|결정사항.{0,8}무엇|겸직\s*신청.{0,15}승인됐|승인\s*일자|승인일)')
_FAMILIES = {'RULE':('public','agency'), 'FORM':('public','agency','forms','local_templates'),
             'NOTICE':('notices',), 'TEMPLATE':('local_templates',), 'CASE_FACT':(), 'EXAMPLE':(), 'AMBIGUOUS':()}


def _trim(text, start, end):
    while start < end and text[start] in ' \t\r\n,，;': start += 1
    while end > start and text[end-1].isspace(): end -= 1
    return Span(start,end)


def _quote_spans(text):
    pairs={'"':'"', "'":"'", '“':'”', '‘':'’'}
    spans=[];opened=None;start=0
    for i,ch in enumerate(text):
        if opened is not None:
            if ch==opened: spans.append(Span(start,i+1));opened=None
        elif ch in pairs: opened=pairs[ch];start=i
    return spans, opened is not None


def _masked(text, spans):
    value=list(text)
    for s in spans: value[s.start:s.end]=' '*(s.end-s.start)
    return ''.join(value)


def _segments(text, view, trace):
    """Split explicit sentence and parallel request boundaries, not quotations."""
    cuts=[]
    for m in re.finditer(r'[!?？。;\n]|(?<!\d)\.(?!\d)',view):
        # A list marker ('가. ') and a dot inside a domain ('ep.clean.go.kr') end no sentence.
        if m[0]=='.' and (re.search(r'(?:^|\s)[가나다라마바사아자차카타파하]$',view[:m.start()]) and re.match(r'\s',view[m.end():])
                          or re.search(r'[A-Za-z]$',view[:m.start()]) and re.match(r'[A-Za-z]',view[m.end():])):continue
        cuts.append((m.end(),m.end(),'sentence'))
    # A terminal request before a comma remains active even when a later
    # clause reports completion. Do not let that completion erase it.
    for m in re.finditer(r'(?:알려|찾아|보여|조회해|확인해)\s*(?:줘요?|주세요)(?P<boundary>\s*,\s*|\s+(?:그리고|또한|또)\s+)',view):
        cuts.append((m.start('boundary'),m.end(),'terminal-request'))
    for m in re.finditer(r'(?:알려|찾아|보여|조회해|확인해)\s*주고(?=\s|,)\s*,?\s*',view):
        tail=view[m.end():]
        # A relative predicate governs the earlier apparent request: the user
        # asks about a procedure/system, not the record itself.
        if not _LINKED_RELATIVE.search(tail): cuts.append((m.end(),m.end(),'request-conjunction'))
    for m in re.finditer(r'(?<=규정)과\s+|(?<=기준)과\s+|(?<=서식)과\s+|(?<=기한)과\s+|(?<=사항)과\s+|(?<=조건)과\s+|(?<=근거)와\s+|(?<!\d),(?!\d)\s*|，\s*',view):
        tail=view[m.end():]
        prefix=view[:m.start()]
        comma=m[0][0] in ',，'
        # New basis/method splitting needs a leading, source-bound shared
        # condition. Otherwise keep the coordinated request intact until its
        # shared object can be represented without dropping query terms.
        if m[0].startswith('와') and prefix.endswith('근거') and not re.search(r'(?:때|경우|뒤),\s*',prefix):
            continue
        if comma and re.fullmatch(
                r'(?:(?:관련|필요한)\s*)?(?:증거|증빙|제출|첨부)\s*서류\s*'
                r'(?:기준|요건|목록|종류)(?:까지|도)(?:\s*(?:같이|함께))?\s*'
                r'(?:찾아|알려|보여)\s*(?:주세요|줘요?)[.!?？]?',tail.strip()):
            trace.append(Relation('supporting-material-continuation','CONTINUATION',Span(m.start(),m.end())))
            continue
        if re.search(r'(?:때|경우|면|따라|뒤)\s*$',prefix):continue
        if comma and not re.search(r'어떤|어떻게|무엇|언제|얼마나|어디|누구|필요한지|해야|어야|찾고\s*$',prefix):continue
        if _POLICY.search(tail) or re.search(r'서식|양식|서류|언제까지|어디에',tail):
            # Keep the comma with the completed "찾고," request; the next
            # unit still starts after the separator and following spaces.
            end = m.start()+1 if comma and re.search(r'찾고\s*$',prefix) else m.start()
            cuts.append((end,m.end(),'parallel'))
    result=[];start=0
    for end,nxt,rule in sorted(set(cuts)):
        if end<start:continue
        span=_trim(text,start,end)
        if span.start<span.end: result.append(span)
        trace.append(Relation(rule,'BOUNDARY',Span(end,nxt)))
        start=nxt
    span=_trim(text,start,len(text))
    if span.start<span.end:result.append(span)
    merged=[]
    for span in result:
        if (merged and re.fullmatch(r'해당\s*(?:조항|근거|규정)(?:을|를)?\s*(?:찾아|알려|보여)\s*(?:주세요|줘요?)[.!?？]?',view[span.start:span.end].strip())
                and _POLICY.search(view[merged[-1].start:merged[-1].end])):
            prior=merged[-1];merged[-1]=Span(prior.start,span.end)
            trace.append(Relation('citation-followup','CONTINUATION',span))
        else:merged.append(span)
    return merged


def _trailing_constraints(text, view, spans, trace):
    """Bind an explicit nominal exclusion to its preceding request.

    Keep the raw sentence in the query and trace, masking it only for positive
    request classification. A constraint with no antecedent is unresolved.
    """
    merged=[];excluded=[]
    for span in spans:
        value=view[span.start:span.end].strip()
        constraint=re.fullmatch(
            r'[가-힣0-9ㆍ· \t]+(?:은|는|을|를)\s*'
            r'(?:묻는\s*(?:게|것이)\s*아닙니다|(?:제외해|빼)\s*주세요)[.!?？]?', value)
        if constraint and not (legacy_case_value_request(value) or _NEW_RECORD.search(value)):
            if not merged:return spans,view,True
            prior=merged[-1]
            merged[-1]=Span(prior.start,span.end)
            excluded.append(span)
            trace.append(Relation('trailing-topic-exclusion','CONSTRAINT',span))
        else:merged.append(span)
    return merged,_masked(view,excluded),False


def _share_explicit_source(text, view, units, trace):
    """Share a named source prefix only across explicit parallel boundaries."""
    source_prefix=re.compile(r'^.{1,90}?(?:안내|규정|규칙|법률|시행령|법)(?:에서|의)\s+')
    condition_prefix=re.compile(r'^.{1,100}?(?:때|경우|뒤),\s*')
    shared=None;shared_rule='parallel-source-scope'
    for index in range(1,len(units)):
        prior,unit=units[index-1],units[index]
        parallel=any(r.rule_id=='parallel' and prior.span.end<=r.span.start
                     and r.span.end<=unit.span.start for r in trace)
        current=view[unit.span.start:unit.span.end]
        if (not parallel or unit.kind not in {'RULE','FORM'} or prior.kind not in {'RULE','FORM'}
                or re.search(r'별도로|다른\s*업무|새로운\s*업무',current)
                or source_prefix.match(current) or condition_prefix.match(current) or unit.context_spans):
            shared=None;continue
        previous=view[prior.span.start:prior.span.end]
        prefix=source_prefix.match(previous)
        rule='parallel-source-scope'
        if prefix is None:
            prefix=condition_prefix.match(previous);rule='parallel-condition-scope'
        if prefix and not prior.context_spans:
            candidate=_trim(text,prior.span.start,prior.span.start+prefix.end())
            if _REQUEST.search(text[candidate.start:candidate.end]):
                shared=None;continue
            body=_trim(text,candidate.end,prior.span.end)
            if body.start==body.end:shared=None;continue
            shared=candidate;shared_rule=rule
            units[index-1]=replace(prior,span=body,context_spans=(shared,))
        if shared is None:continue
        units[index]=replace(unit,context_spans=(shared,),
            query_text=text[shared.start:shared.end]+' '+unit.query_text)
        trace.append(Relation(shared_rule,'SHARED_CONTEXT',shared))
    return units


def _coordinated_form_objects(text, view, units, trace):
    """Bind a shared lookup predicate to explicit nominal objects.

    Source/topic prefixes and object spans come from the original text. A
    comparison, exclusion, or quoted title is not a list of lookup objects.
    """
    prefix = re.compile(r'^.{1,100}?에\s*대해,\s*|^.{1,90}?(?:안내|규정|규칙|법률|시행령|법)(?:에서|의)\s+')
    document = r'[가-힣0-9ㆍ· ]{0,40}?(?:계약서|보고서|계획서|신청서|기록표|점검표|서약서|견적서|기안문|회의록)'
    lookup = r'(?:찾아|보여)\s*(?:주세요|줘요?)[.!?？]?'
    forms = re.compile(r'(?P<first>'+document+r')(?P<link>과|와)\s+(?P<second>'+document+r')'
                       r'(?P<predicate>(?:[을를]\s*(?:각각\s*)?|의\s*(?:등록\s*)?(?:서식|양식)[을를]?\s*)'+lookup+r')')
    authority = re.compile(r'(?P<first>[^.!?？]{1,40}?(?:서식|양식)의\s*(?:이름|명칭))(?P<link>과|와)\s+'
                           r'(?P<second>그\s*(?:서식|양식)[^.!?？]{1,40}(?:조문|근거)[을를]?\s*'+lookup+r')')
    result=[]
    for unit in units:
        if unit.kind!='FORM' or unit.context_spans:
            result.append(unit);continue
        raw=view[unit.span.start:unit.span.end];scope=prefix.match(raw)
        if scope is None:
            result.append(unit);continue
        body=raw[scope.end():].strip()
        match=forms.fullmatch(body);kinds=('FORM','FORM')
        if match is None:
            match=authority.fullmatch(body);kinds=('FORM','RULE')
        if match is None:
            result.append(unit);continue
        context=_trim(text,unit.span.start,unit.span.start+scope.end())
        offset=unit.span.start+scope.end()
        for name,kind in zip(('first','second'),kinds):
            span=_trim(text,offset+match.start(name),offset+match.end(name))
            query=text[context.start:context.end]+' '+text[span.start:span.end]
            result.append(replace(unit,span=span,context_spans=(context,),kind=kind,
                                  families=_FAMILIES[kind],query_text=query,facets=_facets(query)))
        trace.append(Relation('nominal-objects-scope','SHARED_CONTEXT',context))
        trace.append(Relation('nominal-objects-conjunction','BOUNDARY',Span(offset+match.start('link'),offset+match.end('link'))))
        if kinds==('FORM','RULE'):
            trace.append(Relation('nominal-form-antecedent','SHARED_OBJECT',result[-2].span))
        if kinds==('FORM','FORM'):
            trace.append(Relation('nominal-objects-predicate','SHARED_PREDICATE',Span(offset+match.start('predicate'),offset+match.end('predicate'))))
    return [replace(unit,id=f'u{index+1}') for index,unit in enumerate(result)]


def _facets(value):
    facets=[]
    if re.search(r'(?:시간|시각|날짜).{0,14}(?:표기|적|쓰)|표기',value):facets.append('CLOCK_NOTATION')
    if re.search(r'(?:최대|몇|한도|초과근무).{0,12}시간|시간.{0,8}(?:한도|계산|산정)',value):facets.append('DURATION')
    if re.search(r'기한|언제까지|며칠',value):facets.append('DEADLINE')
    if re.search(r'금액|얼마|한도',value):facets.append('AMOUNT')
    if re.search(r'서류|증빙|증거서류',value):facets.append('DOCUMENTS')
    if '붙임' in value and re.search(r'이름|명칭|개수|수량',value):facets.append('ATTACHMENT_LABEL')
    return tuple(facets)


def analyze_query(text: str) -> QueryAnalysis:
    if not isinstance(text,str) or not text.strip() or len(text)>500:raise ValueError('질문은 1~500자로 입력해 주세요.')
    quotes,unclosed=_quote_spans(text)
    trace=[Relation('quoted-text','QUOTE',s) for s in quotes]
    view=_masked(text,quotes)
    def answer(status,units=(),reason=None):
        clarification={'reason':reason,'question':'찾으려는 업무와 근거를 구체적으로 적어 주세요.','options':[]} if reason else None
        return QueryAnalysis('request-v1',status,tuple(units),clarification,tuple(trace))
    # Explicit hypothetical scope is kept as a unit; it is neither searched nor
    # answered here. A separate factual request is still handled below.
    spans=_segments(text,view,trace)
    spans,view,unbound_constraint=_trailing_constraints(text,view,spans,trace)
    facet_view=_masked(text,[r.span for r in trace if r.rule_id=='trailing-topic-exclusion'])
    active=[];completed_subjects={}
    for s in spans:
        v=view[s.start:s.end];last=None
        for m in _INACTIVE.finditer(v):
            # A relative governed action keeps its preceding condition/object.
            # Stop at a request verb: completed work followed by a new request
            # must not inherit a later relative clause from that new request.
            tail=v[m.end():]
            governed=re.match(r'[^.!?？;]{0,80}?(?:하는|되는|해야\s*하는|할\s*수\s*있는)\s*(?:경우|근거|절차|기준|규정)',tail)
            governed_exclusion=(re.search(r'제외하고|빼고',m[0]) and governed
                                and not _REQUEST.search(governed[0])
                                and not (excludes_named_request(v[:m.start()],tail)
                                         and re.search(r'(?:은|는)\s*$',v[:m.start()])))
            # A period ending is a legal condition, unlike an asserted
            # completion of checking a named resource.
            governed_end=(re.search(r'끝났고|마쳤고',m[0]) and governed
                          and not _REQUEST.search(governed[0]))
            # Completing an activity or not needing permission can be part of
            # the legal antecedent. It is not a completed resource lookup.
            condition=re.match(r'[^.!?？;]{0,80}?(?:하는|한|되는|된|인|있는)\s*경우',tail)
            governed_activity=(re.search(r'완료|필요\s*없고',m[0]) and condition
                               and _POLICY.search(tail) and not _REQUEST.search(condition[0])
                               and not excludes_named_request(v[:m.start()],tail)
                               and not re.search(r'검토|조회|확인|표기',v[:m.start()]))
            if governed_exclusion or governed_end or governed_activity:
                trace.append(Relation('governed-legal-condition','CONDITION',s))
                continue
            last=m
        excluded_request=bool(last and re.search(r'제외하고|빼고|필요\s*없고',last[0])
                              and excludes_named_request(v[:last.start()],v[last.end():]))
        if last and not excluded_request and re.search(r'제외|빼고|필요\s*없고',last[0]) and re.search(r'기안|보고|계획서|서식|양식',v[:last.start()]):last=None
        if last and not excluded_request and re.search(r'제외하고|빼고',last[0]):
            prefix=v[:last.start()].strip()
            # A nominal topic exclusion constrains the search; it is not
            # completed presentation work to discard.
            if re.fullmatch(r'[가-힣\s]+(?:은|는|이|가|을|를)',prefix) and not re.search(r'표기|작성|검토|확인',prefix):last=None
        if last:
            end=s.start+last.end();trace.append(Relation('inactive-prefix','INACTIVE',Span(s.start,end)))
            s=_trim(text,end,s.end)
            subject=re.fullmatch(r'(?P<subject>[가-힣0-9·ㆍ ]+?)\s+(?:규정|기준|절차)(?:은|는|을|를)?\s*',v[:last.start()])
            if subject and not re.search(r'제외|빼고|필요\s*없고',last[0]):
                completed_subjects[s.start]=_trim(text,end-last.end()+subject.start('subject'),end-last.end()+subject.end('subject'))
        if s.start<s.end and text[s.start:s.end].strip(' .!?？'):active.append(s)
    if not active:return answer('CLARIFICATION_REQUIRED',reason='NO_ACTIVE_REQUEST')
    units=[];example_context=False;notice_context=None;pending=[];ambiguous_scope=False;question_form_ids=set();title_release_ids=set()
    for position,s in enumerate(active):
        raw=text[s.start:s.end];v=view[s.start:s.end]
        # A declarative non-real-document preface scopes the following
        # explicit example; it is not an independent information request.
        if position<len(active)-1:
            following=active[position+1];next_view=view[following.start:following.end]
            if (re.fullmatch(r'실제(?:로)?\s*[^.!?？]{0,30}(?:문서|공문|보고서)(?:은|는|이|가)?\s*(?:아니(?:고요|에요|야|다)|아닙니다|아님)[.!?？]?',v.strip())
                    and _EXAMPLE.search(next_view)
                    and not re.search(r'(?:예시|가상)(?:가|은|는)?\s*(?:말고|아니라|제외)',next_view)
                    and not legacy_case_value_request(v)):
                pending.append(s);trace.append(Relation('nonactual-document-preface','CONTEXT',s));continue
        if position<len(active)-1 and re.search(r'(?:쓰려고\s*합니다|받으려고\s*해|준비합니다|선택하지\s*않았습니다|못\s*정했어|돌아왔어|바꿔야\s*해)[.]?$',v.strip()):
            pending.append(s);trace.append(Relation('preparatory-background','CONTEXT',s));continue

        hypothetical=bool(_EXAMPLE.search(v)) and not bool(re.search(r'(?:예시|가상)(?:가|은|는)?\s*(?:말고|아니라|제외)',v))
        example_marker=_EXAMPLE.search(v)
        if example_marker:
            before_example=v[:example_marker.start()]
            if legacy_case_value_request(before_example) or _NEW_RECORD.search(before_example):
                hypothetical=False  # requested output style cannot waive an actual record
        explicit_record=explicit_record_request(v)
        # Example output style and a completed example-building phase do not
        # turn the following actual record lookup into a fictional scenario.
        example_style=re.search(r'예시(?:처럼|와\s*같이|\s*(?:형식|형태|스타일|표현))',v)
        actual_after_example=re.search(r'(?:뒤|후|다음)\s*실제',v)
        fictional_record_scope=re.search(r'가상(?:의|으로\s*가정한)\s*[가-힣 ]{1,30}(?:에서|의)\s*(?:참석자|참여자|누가)',v)
        if ((explicit_record or legacy_case_value_request(v))
                and (actual_after_example or (example_style and not fictional_record_scope))):
            hypothetical=False
        if re.search(r'예시.{0,25}가정',v): example_context=True
        hypothetical=hypothetical or (example_context and bool(re.search(r'이\s*가정',v)))
        frame=bind_lookup(v)
        if frame and not hypothetical:
            for coordinate in frame.ambiguous_coordinates:
                value=v[coordinate.start:coordinate.end]
                if (re.search(r'실제|작년|지난|어제|지급한|지출한|수령한|입금된',value)
                        and payment_record_object(value)):
                    ambiguous_scope=True
                    trace.append(Relation('ambiguous-modifier-scope','AMBIGUOUS',Span(s.start+coordinate.start,s.start+coordinate.end)))
        form=bool(re.search(r'서식|양식|계약서|서약서|점검표|조사표|단가표|매뉴얼',v)) or bool(re.search(r'(?:신청서|계획서|기안문|보고서|요약서|기록표|기안|결과보고)(?:[을를은는도가만]+)?\s*(?:찾아|보여|필요|초안|제외|말고|$)',v.strip().rstrip('.?'))) or bool(
            re.search(r'기안|계획서|보고서|결과보고|회의록',v)
            and re.search(r'적을|적어|넣|첨부|정보|항목|작성|(?:기안|계획서|보고서)\s*[.?]?$',v)) or bool(
            re.search(r'기안|보고서|회의록|계획서|본문',v)
            and re.search(r'(?:어떤|무슨|무엇).{0,16}(?:내용|항목|정보|자료).{0,12}(?:적|넣|기재|붙|작성)',v))
        relative=bool(_RELATIVE.search(v))
        # Normalize only the connected request ending for the legacy safety
        # recognizer. The original source slice is retained in the unit.
        record_view=re.sub(r'주고\s*,?\s*$','줘.',v)
        if hypothetical:kind='EXAMPLE'
        elif explicit_record or legacy_case_value_request(record_view) or (not form and not relative and _NEW_RECORD.search(v)):kind='CASE_FACT'
        elif re.search(r'기관\s*전용',v) and re.search(r'업무계획|협조요청|서식',v):kind='TEMPLATE'
        elif (form and (rule_object := _RULE_REQUEST_OBJECT.search(v))
              and not re.search(r'(?:서식|양식)(?:의)?\s*(?:이름|명칭)(?:과|와|\s+및)',v[:rule_object.start()])):
            kind='RULE'
            trace.append(Relation('explicit-rule-request-object','REQUEST',Span(s.start+rule_object.start(),s.start+rule_object.end())))
        elif form:kind='TEMPLATE' if re.search(r'공통\s*업무계획',v) else 'FORM'
        elif re.search(r'지원사업|모집',v) or (re.search(r'공고',v) and not _STATUTE_NOTICE_WORD.search(v)):kind='NOTICE'
        elif (_POLICY.search(v) or relative or (_AMOUNT_RULE.search(v) and not _OWN_AMOUNT.search(v))
              or re.fullmatch(r'(?:출장|병가|연가|휴가|근무시간)(?:\s+(?:신청|기안|승인번호))?[.?]?',v)):kind='RULE'
        elif (_APPLICABILITY.search(v) or (_INDIRECT_QUESTION.search(v) and not _RECORD_VALUE.search(v))
              or ((_TOPIC_PHRASE.search(v) or _inquiry_title_with_topic(v) or _CITED_ARTICLE.search(v)
                   or _contract_title(v))
                  and not _FIRST_PERSON.search(v))):
            kind='RULE';question_form_ids.add(f'u{len(units)+1}')
            # A title that searches only because of the title rules (F2 inquiry title, F3 contract noun phrase) is
            # marked: the evidence search may hold it when its best match is weak (2026-11-08 night, release quality).
            if ((_inquiry_title_with_topic(v) or _contract_title(v)) and not _APPLICABILITY.search(v)
                    and not _INDIRECT_QUESTION.search(v) and not _TOPIC_PHRASE.search(v) and not _CITED_ARTICLE.search(v)):
                title_release_ids.add(f'u{len(units)+1}')
        elif (not hypothetical and not explicit_record
              and _quoted_rule_term_lookup(text, raw, v, s, quotes)):
            kind = 'RULE'
            trace.append(Relation('quoted-rule-term-lookup', 'REQUEST', s))
        else:kind='AMBIGUOUS'
        # Only fragments that would otherwise be asked back are folded into their question.
        if (kind=='AMBIGUOUS' and len(active)>1 and not re.search(r'[?？]',v)
                and not _REQUEST.search(v) and not _STATEMENT_REQUEST.search(v)):
            if (_LIST_ITEM.match(v) or _PAREN_NOTE.match(v)) and units:
                prior=units[-1]
                units[-1]=replace(prior,context_spans=(*prior.context_spans,s),query_text=prior.query_text+' '+raw)
                trace.append(Relation('list-item-of-question','CONTEXT',s));continue
            if position<len(active)-1 and (_LIST_ITEM.match(v) or _HEADING.match(v)):
                pending.append(s);trace.append(Relation('heading-or-list-before-question','CONTEXT',s));continue
        if (position<len(active)-1 and kind in {'RULE','AMBIGUOUS'} and not form and not relative
                and (_CASE_STATEMENT.search(v.strip()) or _nominal_statement(v)) and not _STATEMENT_REQUEST.search(v)
                and not _REQUEST.search(v)):
            pending.append(s);trace.append(Relation('case-statement-background','CONTEXT',s));continue
        if (form and s.start in completed_subjects
                and re.match(r'(?:필요한|관련|해당)\s*(?:서식|양식)',v)):
            subject=completed_subjects[s.start];pending.append(subject)
            trace.append(Relation('completed-work-subject','SHARED_CONTEXT',subject))
        contexts=tuple(pending);query=' '.join([text[c.start:c.end] for c in pending]+[raw]);pending=[]
        if notice_context is not None and re.match(r'(?:신청\s*전|제출서류|제출\s*서류)',v):
            kind='NOTICE';contexts=(notice_context,)
            query=text[notice_context.start:notice_context.end]+' '+raw
            trace.append(Relation('notice-subject-ellipsis','SHARED_CONTEXT',notice_context))
        if kind=='NOTICE' and notice_context is None:
            subject=re.search(r'^(.+?(?:지원사업|공고|모집))(?:은|는|을|를|의)?',raw)
            if subject:notice_context=Span(s.start,s.start+subject.end(1))
        families=_FAMILIES[kind]
        if kind=='FORM' and re.search(r'공고|지원사업|모집',v):families=(*families,'notices')
        facets=_facets(facet_view[s.start:s.end])
        if f'u{len(units)+1}' in title_release_ids:facets=(*facets,'TITLE_RELEASE')
        units.append(RequestUnit(f'u{len(units)+1}',s,contexts,kind,facets,families,query))
    if any(u.kind=='CASE_FACT' for u in units):return answer('CASE_FACT_REQUIRED',units if len(units)<=6 else ())
    if ambiguous_scope:
        return QueryAnalysis('request-v1','CLARIFICATION_REQUIRED',tuple(units),
            {'reason':'AMBIGUOUS_MODIFIER_SCOPE','question':'실제 내역도 별도로 조회하려는 뜻인가요, 아니면 내역을 기록할 서식만 찾으려는 뜻인가요? 질문에 구분해서 적어 주세요.','options':[]},tuple(trace))
    if unbound_constraint:return answer('CLARIFICATION_REQUIRED',units,'NO_ACTIVE_REQUEST')
    if unclosed:return answer('CLARIFICATION_REQUIRED',reason='UNBALANCED_QUOTE')
    if (units and units[0].id in question_form_ids and not units[0].context_spans
            and _BARE_DEMONSTRATIVE.match(view[units[0].span.start:units[0].span.end])):
        return answer('CLARIFICATION_REQUIRED',units,'UNRESOLVED_REFERENCE')
    units=_coordinated_form_objects(text,view,units,trace)
    if len(units)>6:return answer('CLARIFICATION_REQUIRED',reason='TOO_MANY_REQUESTS')
    units=_share_explicit_source(text,view,units,trace)
    for unit in units:
        notice_view=' '.join(view[c.start:c.end] for c in unit.context_spans)+' '+view[unit.span.start:unit.span.end]
        if (unit.kind=='FORM'
                and re.search(r'정보\s*공개\s*(?:통지|통보)(?:서)?(?:[는의를에가을]|\s)',notice_view)
                and not re.search(r'공개\s*(?:여부\s*)?결정|기간\s*연장|이의\s*신청|부존재|취하|이송|제(?:3|삼)자|비공개',notice_view)):
            return QueryAnalysis('request-v1','CLARIFICATION_REQUIRED',tuple(units),
                {'reason':'NOTICE_STAGE_REQUIRED','question':'정보공개의 어떤 통지 단계인가요? 공개 여부 결정, 기간 연장, 이의신청 결과 등 찾으려는 단계를 질문에 적어 주세요.','options':[]},tuple(trace))
    for index, unit in enumerate(units):
        # Resolve only active text: quoted examples and named expressions do
        # not ask us to recover an absent past document or event.
        reference_view=' '.join(view[c.start:c.end] for c in unit.context_spans)+' '+view[unit.span.start:unit.span.end]
        missing_reference=re.search(r'그\s*(?:부분|항목|기록|양식)(?=$|[은는이가을를의으로에\s,.!?？])|지난번처럼(?!이라는|이란)',reference_view)
        if missing_reference:
            before=reference_view[:missing_reference.start()]
            noun=re.sub(r'^그\s*','',missing_reference[0])
            prior=units[index-1] if index else None
            bound_form=(noun=='양식' and prior is not None and prior.kind=='FORM'
                        and prior.context_spans==unit.context_spans
                        and re.search(r'양식의\s*(?:이름|명칭)$',prior.query_text)
                        and any(r.rule_id=='nominal-form-antecedent' and r.span==prior.span for r in trace))
            if noun=='지난번처럼' or (noun not in before and not bound_form):
                return answer('CLARIFICATION_REQUIRED',units,'UNRESOLVED_REFERENCE')
        if re.search(r'그때|그\s*기준',unit.query_text):
            return answer('CLARIFICATION_REQUIRED',units,'UNRESOLVED_REFERENCE')
        if re.search(r'그\s*기한',unit.query_text):
            antecedents=[]
            for prior in units[:index]:
                if prior.kind not in {'RULE','NOTICE'}:continue
                raw=text[prior.span.start:prior.span.end]
                for m in re.finditer('기한',raw):
                    antecedents.append(Span(prior.span.start,prior.span.start+m.end()))
            if len(antecedents)!=1:return answer('CLARIFICATION_REQUIRED',units,'UNRESOLVED_REFERENCE')
            context=antecedents[0]
            units[index]=replace(unit,context_spans=(context,),query_text=text[context.start:context.end]+' '+unit.query_text)
            trace.append(Relation('single-deadline-antecedent','SHARED_CONTEXT',context))
    # A following form or approval principle reuses the named work, without
    # reusing the preceding question's requested deadline/quantity.
    for index,unit in enumerate(units):
        if index==0 or unit.context_spans:continue
        prior=units[index-1]
        raw=text[prior.span.start:prior.span.end]
        if prior.kind not in {'RULE','FORM'}:continue
        follow_form=unit.kind=='FORM' and not re.search(r'출장|회의|교육|계약|정보공개|휴가|소방|기록물|외부업무',unit.query_text)
        follow_approval=bool(re.match(r'승인(?:과\s*인사평가)?\s*원칙',unit.query_text))
        if not (follow_form or follow_approval):continue
        boundary=re.search(r'누구|어떤|무엇|언제|어떻게|얼마|어디|몇|기한|기간',raw)
        if not boundary and follow_form and resource_subject_is_omitted(unit.query_text):
            boundary=re.search(r'\s+(?:규정|기준|절차|방법|조건)\s*$',raw)
        if not boundary:continue
        shared=_trim(text,prior.span.start,prior.span.start+boundary.start())
        if shared.start==shared.end:continue
        units[index]=replace(unit,context_spans=(shared,),query_text=text[shared.start:shared.end]+' '+unit.query_text)
        trace.append(Relation('work-subject-followup','SHARED_CONTEXT',shared))
    # A leading explicit overseas exclusion remains in scope for coordinated
    # requests. It is a constraint, not a positive overseas search term.
    exclusion=re.match(r'.{0,10}?(?:(?:공무)?국외|외국)\s*출장(?:이|은|는|을|를)?\s*(?:아닌|아니라|말고|제외)',view)
    if exclusion:
        shared=Span(0,exclusion.end())
        for index,unit in enumerate(units):
            if unit.span.start<shared.end:continue
            units[index]=replace(unit,context_spans=(shared,*unit.context_spans),query_text=text[:shared.end]+' '+unit.query_text)
        trace.append(Relation('leading-exclusion-scope','CONSTRAINT',shared))
    # Explicit contrast/comparison/exception follow-ups depend on the preceding
    # condition. Copy its source interval, never invent the omitted object.
    for index, unit in enumerate(units):
        if index == 0 or unit.kind != 'RULE' or unit.context_spans:continue
        if re.search(r'별도로|다른\s*업무|새로운\s*업무',unit.query_text):continue
        if not re.search(r'에서는|같은지|예외(?:도|는|를|가|가\s*있는지)',unit.query_text):continue
        prior=units[index-1]
        if prior.kind!='RULE':continue
        raw=text[prior.span.start:prior.span.end]
        condition=re.search(r'(?:때|경우|려면|으면|쓰면)(?=\s)',view[prior.span.start:prior.span.end])
        if condition is None:continue
        shared=_trim(text,prior.span.start,prior.span.start+condition.end())
        units[index]=replace(unit,context_spans=(shared,),query_text=text[shared.start:shared.end]+' '+unit.query_text)
        trace.append(Relation('conditional-followup','SHARED_CONTEXT',shared))
    # A bare repeated work head (검사 기한/허가 조건) is an ellipsis, not a
    # newly named subject. Share only the preceding explicit pre-question
    # context; never copy its interrogative requirements into this request.
    for index, unit in enumerate(units):
        if index == 0 or unit.kind != 'RULE' or unit.context_spans:continue
        head=re.match(r'(허가|검사|신청|정산|제출|보고|처리|조사)\s+(?:조건|기한|기간|방법|절차|대상|보고서)',unit.query_text)
        if not head:continue
        prior=units[index-1]
        if prior.kind!='RULE' or head[1] not in prior.query_text:continue
        question=re.search(r'누구|어떤|무엇|언제|어떻게|얼마|어디|몇',text[prior.span.start:prior.span.end])
        if question is None:continue
        shared=_trim(text,prior.span.start,prior.span.start+question.start())
        if shared.start==shared.end:continue
        units[index]=replace(unit,context_spans=(shared,),query_text=text[shared.start:shared.end]+' '+unit.query_text)
        trace.append(Relation('repeated-work-head','SHARED_CONTEXT',shared))
    if any(u.kind=='AMBIGUOUS' for u in units):return answer('CLARIFICATION_REQUIRED',units,'UNSUPPORTED_RELATION')
    if all(u.kind=='EXAMPLE' for u in units):return answer('UNSUPPORTED',units)
    return answer('READY',units)


def analysis_payload(analysis: QueryAnalysis, text: str) -> dict:
    payload=asdict(analysis)
    for row in payload['units']:
        s=row['span']
        if not 0<=s['start']<s['end']<=len(text):raise ValueError('원문 구간 오류')
        row['text']=text[s['start']:s['end']]
    return payload

"""Build-time import of article-form administrative rules from official HTML.

Not an upload or network path. Unsupported tables/annexes remain outside this
reader rather than being flattened into misleading legal text.
"""
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from kr_law_rag.public_law import PUBLIC_LAW_RIGHTS
from kr_law_rag.public_law_html import _Tree, _class, _date, _official_url, _text


class _RuleTree(_Tree):
    """Official article fragments are balanced XHTML; never repair truncation."""
    _void = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link',
             'meta', 'param', 'source', 'track', 'wbr'}

    def handle_starttag(self, tag, attrs):
        if len({key for key, _ in attrs}) != len(attrs):
            raise ValueError('중복 HTML 속성')
        super().handle_starttag(tag, attrs)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self._void:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if len(self.stack) <= 1 or self.stack[-1].tag != tag:
            raise ValueError('닫힘이 맞지 않는 행정규칙 HTML')
        super().handle_endtag(tag)


def build_admin_html_pack(folder: Path, raw: bytes, *, pack_id: str, expected_title: str,
                          source_url: str, fetched_at: str, articles: list[str]):
    if not raw or len(raw) > 10_000_000 or not re.fullmatch(r'[a-z][a-z0-9-]*', pack_id):
        raise ValueError('행정규칙 원문 또는 팩 식별자 오류')
    if not articles or len(articles) != len(set(articles)) or any(
            not re.fullmatch(r'제\d+조(?:의\d+)?', a) for a in articles):
        raise ValueError('선별 조문이 비었거나 중복·잘못된 형식입니다')
    _official_url(source_url, '/LSW/admRulLsInfoR.do')
    if re.search(rb'[\x00-\x08\x0b\x0c\x0e-\x1f]', raw):
        raise ValueError('원문에 잘못된 제어문자가 있습니다')
    tree = _RuleTree(raw)
    tree.close()
    if len(tree.stack) != 1:
        raise ValueError('잘린 행정규칙 HTML')
    root = tree.root
    values = {}
    keys = {'admRulSeq', 'admRulId', 'lsNm', 'admNm', 'prmlNo', 'prmlYd', 'admRulJoTpYn'}
    for node in root.iter('input'):
        key = node.get('id')
        if key not in keys:
            continue
        if key in values:
            raise ValueError('중복된 행정규칙 메타데이터')
        values[key] = node.get('value', '')
    if values.keys() != keys or values['admRulJoTpYn'] != 'Y' or any(
            values[k] != expected_title for k in ('lsNm', 'admNm')):
        raise ValueError('조문형 행정규칙 제목·메타데이터 누락 또는 불일치')
    if any(not re.fullmatch(r'\d+', values[k]) for k in ('admRulSeq', 'admRulId', 'prmlNo')):
        raise ValueError('행정규칙 식별자 오류')
    bodies = [n for n in root.iter() if n.get('id') == 'contentBody']
    if len(bodies) != 1:
        raise ValueError('행정규칙 본문 영역 누락·중복')
    body = bodies[0]
    headings = list(body.iter('h2'))
    editions = _class(body, 'subtit1')
    ministries = _class(body, 'subtit2')
    if len(headings) != 1 or _text(headings[0]) != expected_title or len(editions) != 1 or len(ministries) != 1:
        raise ValueError('행정규칙 제목·판본·소관부처 누락 또는 중복')
    match = re.fullmatch(r'\[시행 ([\d. ]+)\]\s*\[(.+?)(훈령|예규|고시) 제(\d+)호, ([\d. ]+),[^\]]+\]', _text(editions[0]))
    ministry = re.split(r'[(,]', _text(ministries[0]), maxsplit=1)[0].strip()
    if not match or not ministry or match[2].strip() != ministry:
        raise ValueError('행정규칙 발령기관·종류·판본 확인 필요')
    meta = dict(law_id=values['admRulId'], rule_serial=values['admRulSeq'], title=expected_title,
                law_type=match[3], promulgation_no=match[4], promulgated_on=_date(match[5]),
                effective_on=_date(match[1]), ministry=ministry)
    query = parse_qs(urlsplit(source_url).query, keep_blank_values=True)
    expected = {k: values[k] for k in ('admRulSeq', 'admRulId', 'prmlNo', 'prmlYd')}
    expected['efYd'] = meta['effective_on'].replace('-', '')
    optional = {'joTpYn': ['Y'], 'languageType': ['KO'], 'chrClsCd': ['010202']}
    if set(query) - set(expected) - set(optional) or any(
            query[k] != value for k, value in optional.items() if k in query):
        raise ValueError('출처 URL에 허용하지 않은 조회 조건이 있습니다')
    if (values['prmlNo'] != meta['promulgation_no'] or
            values['prmlYd'] != meta['promulgated_on'].replace('-', '') or
            any(query.get(k) != [v] for k, v in expected.items())):
        raise ValueError('출처 URL·원문 판본·발령정보가 다릅니다')
    version = f"{ministry}{meta['law_type']} 제{meta['promulgation_no']}호 · 발령 {meta['promulgated_on']} · 시행 {meta['effective_on']}"
    scope = f'{expected_title} 선별 조문 · {ministry} 소관 · 기관 적용 확인 필요'
    sources = {}
    for node in _class(body, 'lawcon'):
        if not any(n.get('name') == 'joNoList' for n in node.iter('input')):
            continue
        labels = list(node.iter('label'))
        if len(labels) != 1:
            raise ValueError('조문 제목 누락·중복')
        heading = _text(labels[0])
        number = re.match(r'제\d+조(?:의\d+)?(?=\(|\s|$)', heading)
        if not number or number[0] not in articles:
            continue
        key = number[0]
        text = _text(node)
        if key in sources or not text.startswith(heading) or not text[len(heading):].strip():
            raise ValueError('선별 조문 중복 또는 본문 누락')
        for child in node.iter():
            hidden = ('hidden' in child.attrib or child.get('aria-hidden', '').lower() == 'true' or
                      re.search(r'(?:display\s*:\s*none|visibility\s*:\s*(?:hidden|collapse)|opacity\s*:\s*0(?:\D|$))',
                                child.get('style', ''), re.I))
            if hidden or child.tag not in {'div', 'p', 'span', 'label', 'a', 'br', 'input', 'script', 'style'}:
                raise ValueError('숨은 내용·미지원 구조가 있는 조문은 별도 원문 검토 필요')
        sources[key] = dict(id=f"RULE-{meta['law_id']}-{key}", pack_id=pack_id, title=expected_title,
                            clause=heading, quote=text[len(heading):].strip(), version=version,
                            effective_from=meta['effective_on'], effective_to=None, approval_status='APPROVED',
                            rights_status=PUBLIC_LAW_RIGHTS, source_kind='PUBLIC_LAW', page=None,
                            conflict_group=None, scope=scope)
    if set(sources) != set(articles):
        raise ValueError('요청한 조문을 모두 찾지 못했습니다')
    provenance = dict(meta, source_url=source_url, fetched_at=fetched_at,
                      raw_sha256=hashlib.sha256(raw).hexdigest(), raw_file='raw/rule.html',
                      fetch_method='law.go.kr official article-form HTML admRulLsInfoR', selected_articles=articles)
    pack = dict(id=pack_id, name=expected_title, label='공개 행정규칙 · 선별 조문 참조', synthetic=False,
                kind='public_law', workflow='규정 참조', revision=f"{meta['promulgated_on']}-{meta['promulgation_no']}",
                status='PUBLIC_LAW_REFERENCE', scope=scope, provenance=provenance)
    folder.mkdir(parents=True, exist_ok=False)
    (folder/'raw').mkdir()
    (folder/'raw/rule.html').write_bytes(raw)
    for name, value in [('pack', pack), ('sources', list(sources.values())), ('forms', [])]:
        (folder/f'{name}.json').write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    return pack

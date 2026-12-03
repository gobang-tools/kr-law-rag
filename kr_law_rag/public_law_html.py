"""Offline official HTML import. No scripts, network, executable forms or inferred rules."""
from datetime import date
from html import unescape
from html.parser import HTMLParser
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import urljoin, urlsplit, parse_qs
import xml.etree.ElementTree as ET  # nosemgrep

from kr_law_rag.public_law import PUBLIC_LAW_RIGHTS


class _Tree(HTMLParser):
    def __init__(self, raw):
        super().__init__(convert_charrefs=True)
        self.root = ET.Element('root')
        self.stack = [self.root]
        self.feed(raw.decode('utf-8'))

    def handle_starttag(self, tag, attrs):
        node = ET.SubElement(self.stack[-1], tag, dict((k, v or '') for k, v in attrs))
        if tag not in {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source', 'track', 'wbr'}:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for index in range(len(self.stack)-1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                break

    def handle_data(self, data):
        node = self.stack[-1]
        if len(node): node[-1].tail = (node[-1].tail or '') + data
        else: node.text = (node.text or '') + data


def _text(node):
    if node.tag in {'script', 'style', 'input'}: return ''
    text = node.text or ''
    for child in node:
        text += (' ' if child.tag in {'p', 'br', 'div'} else '') + _text(child) + (child.tail or '')
    return re.sub(r'\s+', ' ', text).strip()


def _class(root, name):
    return [n for n in root.iter() if name in n.get('class', '').split()]


def _date(value):
    nums = re.findall(r'\d+', value)
    return date(*map(int, nums)).isoformat()


def _check_article_history(node, promulgated_on):
    # A matching page URL/header cannot prove the selected article belongs to
    # that revision. Hold explicit editorial-history conflicts; never rewrite
    # the source or mistake ordinary deadlines in the body for revision dates.
    notes = [_text(n) for n in _class(node, 'sfon')]
    notes += re.findall(
        r'\[(?:본조신설|전문개정|제목개정|본조개정|본조이동|제목신설|제[0-9]+조(?:의[0-9]+)?에서 이동)\s+[^\]]+\]',
        _text(node))
    dates = re.compile(r'(?<![0-9])([0-9]+)\s*\.\s*([0-9]+)\s*\.\s*([0-9]+)\.?')
    for note in notes:
        for year, month, day in dates.findall(note):
            try:
                if len(year) != 4 or len(month) > 2 or len(day) > 2:
                    raise ValueError()
                changed_on = date(int(year), int(month), int(day)).isoformat()
            except ValueError as exc:
                raise ValueError('조문 연혁 날짜를 확인해야 합니다') from exc
            if changed_on > promulgated_on:
                raise ValueError('조문 연혁이 공포일보다 늦습니다. 조문 판본을 확인해야 합니다')
        remaining = re.sub(r'제[0-9]+조(?:의[0-9]+)?', '', dates.sub('', note))
        if re.search(r'[0-9]{4,}', remaining):
            raise ValueError('조문 연혁 날짜 형식을 확인해야 합니다')


def _official_url(value, path):
    if not isinstance(value, str) or any(ord(c)<32 for c in value):
        raise ValueError('공식 법령 URL만 허용합니다')
    parsed = urlsplit(value)
    if parsed.scheme != 'https' or parsed.netloc != 'www.law.go.kr' or parsed.path != path or parsed.fragment:
        raise ValueError('공식 법령 URL만 허용합니다')
    query = parse_qs(parsed.query, keep_blank_values=True)
    if path == '/LSW/lsInfoR.do':
        allowed = {'lsiSeq', 'efYd', 'chrClsCd'}
        valid = (re.fullmatch(r'[0-9]+', query.get('lsiSeq', [''])[0])
                 and re.fullmatch(r'[0-9]{8}', query.get('efYd', [''])[0])
                 and query.get('chrClsCd', ['010202']) == ['010202'])
    elif path == '/LSW/flDownload.do':
        allowed = {'flSeq', 'bylClsCd', 'gubun'}
        valid = (re.fullmatch(r'[0-9]+', query.get('flSeq', [''])[0])
                 and query.get('gubun', ['']) == ['']
                 and query.get('bylClsCd', ['110201']) in (['110201'], ['110202']))
    else:
        # Administrative-rule URL keys and values are checked against its own
        # raw revision in build_admin_html_pack, before writing any files.
        return value
    if set(query)-allowed or any(len(v)!=1 for v in query.values()) or not valid:
        raise ValueError('출처 URL에 허용하지 않은 조회 조건이 있습니다')
    return value


def short_name_from_html(raw):
    """The official short name a law.go.kr page prints in its header ("( 약칭: 국가계약법 )"), or None."""
    text = raw.decode('utf-8') if isinstance(raw, bytes) else raw
    for head in re.finditer(r'<h2>(.*?)</h2>', text, re.S):  # the title heading inside div.cont_top
        match = re.search(r'\(\s*약칭\s*:\s*([^)]+?)\s*\)', unescape(re.sub(r'<[^>]+>', ' ', head[1])))
        if match:
            break
    else:
        match = None
    return re.sub(r'\s+', ' ', match[1]).strip() if match else None


def chapter_map_from_html(raw):
    """Article key (제7조의2) -> its chapter path, from a law.go.kr law page (p.gtit headings)."""
    from kr_law_rag.public_law import _heading_line, chapter_path
    text = raw.decode('utf-8') if isinstance(raw, bytes) else raw
    current, chapters = [], {}
    pattern = re.compile(r'<p class="gtit"[^>]*>(.*?)</p>|<label for="[^"]*">\s*(제\d+조(?:의\d+)?)\(', re.S)
    for match in pattern.finditer(text):
        if match[1] is not None:
            current = chapter_path(current, _heading_line(unescape(re.sub(r'<[^>]+>', '', match[1]))))
        elif current:
            chapters.setdefault(match[2], ' > '.join(current))
    return chapters


def parse_law_html(raw, *, pack_id, expected_title, articles, annexes, scope_word='선별 조문'):
    if not raw or len(raw) > 10_000_000 or not re.fullmatch(r'[a-z][a-z0-9-]*', pack_id):
        raise ValueError('법령 원문 또는 팩 식별자 오류')
    root = _Tree(raw).root
    values = {n.get('id'): n.get('value') for n in root.iter('input')}
    if values.get('lsNm') != expected_title or not re.fullmatch(r'\d+', values.get('lsId') or ''):
        raise ValueError('법령 제목·식별자가 예상과 다릅니다')
    versions = _class(root, 'ct_sub')
    match = re.search(r'\[시행 ([\d. ]+)\]\s*\[([^\s]+) 제(\d+)호, ([\d. ]+),', _text(versions[0]) if versions else '')
    ministry_nodes = _class(root, 'cont_subtit')
    ministries = list(dict.fromkeys(_text(n) for parent in ministry_nodes for n in parent.iter('span') if _text(n)))
    if not match or not ministries: raise ValueError('법령 판본·소관부처 누락')
    meta = dict(law_id=values['lsId'], title=expected_title, law_type=match[2], promulgation_no=match[3],
                effective_on=_date(match[1]), promulgated_on=_date(match[4]), ministry=' · '.join(ministries))
    version = f"{meta['law_type']} 제{meta['promulgation_no']}호 · 공포 {meta['promulgated_on']} · 시행 {meta['effective_on']}"
    base = dict(pack_id=pack_id, title=expected_title, version=version, effective_from=meta['effective_on'], effective_to=None,
                approval_status='APPROVED', rights_status=PUBLIC_LAW_RIGHTS, source_kind='PUBLIC_LAW', page=None, conflict_group=None,
                scope=f"{expected_title} {scope_word} · {meta['ministry']} 소관 · 기관 적용 확인 필요")
    sources = {}
    def add(key, source):
        if key in sources: raise ValueError('중복 조문·서식')
        sources[key] = dict(base, id=f"LAW-{meta['law_id']}-{key.replace(' ', '')}", **source)
    for node in _class(root, 'lawcon'):
        if not any(n.get('name') == 'joNoList' for n in node.iter('input')): continue
        label = next(node.iter('label'), None)
        heading = _text(label) if label is not None else ''
        m = re.match(r'제\d+조(?:의\d+)?', heading)
        if not m or m[0] not in articles: continue
        _check_article_history(node, meta['promulgated_on'])
        quote = _text(node)
        if not quote.startswith(heading) or not quote[len(heading):].strip(): raise ValueError('조문 본문 누락')
        add(m[0], dict(clause=heading, quote=quote[len(heading):].strip()))
    for node in _class(root, 'pcf_cover'):
        labels = [n for n in node.iter('a') if 'blu' in n.get('class', '').split() and _text(n)]
        if not labels: continue
        title = _text(labels[0]); m = re.match(r'\[([^\]]+)\]', title)
        if not m or m[1] not in annexes: continue
        links = [n for n in node.iter('a') if any('PDF' in i.get('alt', '') for i in n.iter('img'))]
        if len(links) != 1: raise ValueError('공식 서식 PDF 링크 누락·중복')
        url = _official_url(urljoin('https://www.law.go.kr/LSW/', links[0].get('href', '')), '/LSW/flDownload.do')
        if not parse_qs(urlsplit(url).query).get('flSeq'): raise ValueError('서식 파일 식별자 누락')
        add(m[1], dict(clause=m[1], quote=title, attachment_url=url,
                       note='서식 내용은 법제처 첨부 파일에만 있어 본문으로 제공되지 않습니다. 담당자가 원문 파일을 확인해야 합니다.'))
    if not sources or set(sources) != set(articles) | set(annexes):
        raise ValueError('요청한 조문·서식을 모두 찾지 못했습니다')
    return meta, list(sources.values())


def list_law_html_items(raw):
    """Every citable article and annex on an official page, for a full-text pack.

    Purpose clauses and deleted articles cite nothing. An article whose editorial history
    is dated after the page's promulgation is held, as parse_law_html would refuse it;
    the caller records why instead of dropping it silently.
    """
    root = _Tree(raw).root
    versions = _class(root, 'ct_sub')
    match = re.search(r'\[시행 ([\d. ]+)\]\s*\[([^\s]+) 제(\d+)호, ([\d. ]+),', _text(versions[0]) if versions else '')
    if not match: raise ValueError('법령 판본·소관부처 누락')
    promulgated_on = _date(match[4])
    articles, skipped, held = [], {}, {}
    for node in _class(root, 'lawcon'):
        if not any(n.get('name') == 'joNoList' for n in node.iter('input')): continue
        label = next(node.iter('label'), None)
        heading = _text(label) if label is not None else ''
        m = re.match(r'제\d+조(?:의\d+)?', heading)
        if not m: continue
        body = _text(node)[len(heading):].strip() if _text(node).startswith(heading) else ''
        if m[0] in articles or m[0] in skipped or m[0] in held:
            held[m[0]] = '같은 조 번호가 두 번 나옵니다'
            if m[0] in articles: articles.remove(m[0])
            continue
        if heading.endswith('(목적)'): skipped[m[0]] = '목적'; continue
        if not body or body.startswith('삭제'): skipped[m[0]] = '삭제'; continue
        try:
            _check_article_history(node, promulgated_on)
        except ValueError as exc:
            held[m[0]] = str(exc); continue
        articles.append(m[0])
    annexes = []
    for node in _class(root, 'pcf_cover'):
        labels = [n for n in node.iter('a') if 'blu' in n.get('class', '').split() and _text(n)]
        m = re.match(r'\[([^\]]+)\]', _text(labels[0])) if labels else None
        if m and m[1] not in annexes: annexes.append(m[1])
    return {'articles': articles, 'annexes': annexes, 'skipped': skipped, 'held': held}


def build_html_pack(folder: Path, raw: bytes, *, pack_id: str, expected_title: str, source_url: str,
                    fetched_at: str, articles: list[str], annexes: list[str], full_text: bool = False,
                    held: dict[str, str] | None = None):
    """full_text: the caller passed every citable article from list_law_html_items; held names the ones kept out."""
    _official_url(source_url, '/LSW/lsInfoR.do')
    meta, sources = parse_law_html(raw, pack_id=pack_id, expected_title=expected_title, articles=articles, annexes=annexes,
                                   scope_word='전체 조문' if full_text else '선별 조문')
    values = {n.get('id'): n.get('value') for n in _Tree(raw).root.iter('input')}
    query = parse_qs(urlsplit(source_url).query)
    if any(not values.get(key) or query.get(key) != [values[key]] for key in ('lsiSeq', 'efYd')):
        raise ValueError('출처 URL과 원문 판본이 다릅니다')
    if values['efYd'] != meta['effective_on'].replace('-', ''):
        raise ValueError('원문 시행일이 판본 식별자와 다릅니다')
    provenance = dict(meta, source_url=source_url, fetched_at=fetched_at, raw_sha256=hashlib.sha256(raw).hexdigest(),
                      raw_file='raw/law.html', fetch_method='law.go.kr official HTML lsInfoR',
                      selected_articles=articles, selected_annexes=annexes)
    if full_text:
        provenance.update(selection='ALL_ARTICLES', held_articles=dict(held or {}))
    pack = dict(id=pack_id, name=meta['title'],
                label=f"{meta['title']} (법제처 공개 법령)" if full_text else '공개 법령 · 선별 원문 참조',
                synthetic=False, kind='public_law', workflow='규정 참조', revision=f"{meta['promulgated_on']}-{meta['promulgation_no']}",
                status='PUBLIC_LAW_REFERENCE',
                scope=meta['ministry']+(' 소관 공개 법령 전체 조문' if full_text else ' 소관 선별 법령')+' · 기관 적용 확인 필요',
                provenance=provenance)
    folder.mkdir(parents=True, exist_ok=False)
    (folder/'raw').mkdir(); (folder/'raw/law.html').write_bytes(raw)
    for name, value in [('pack', pack), ('sources', sources), ('forms', [])]:
        (folder/f'{name}.json').write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    return pack

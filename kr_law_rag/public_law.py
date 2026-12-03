"""Public-law reference packs built from law.go.kr DRF XML.

Korean statutes are not copyrighted works (저작권법 제7조), so the text may be
bundled. What must stay visible is provenance: which statute, which
promulgation, which effective date, and the hash of the raw response. These
packs are references for citation only; they never define a workflow form.
"""

from __future__ import annotations

import hashlib
import json
import re
import xml.etree.ElementTree as ET  # nosemgrep
from pathlib import Path
from typing import Any

PUBLIC_LAW_RIGHTS = "PUBLIC_LAW_NO_COPYRIGHT"

def secure_law_link(url: str) -> str:
    """Shown 법제처 file links use https (2026-11-01); law.go.kr serves the same path there.

    Provenance keeps the address actually fetched.
    """
    return re.sub(r"^http://(?:www\.)?law\.go\.kr/", "https://www.law.go.kr/", url)
FETCH_METHOD = "law.go.kr DRF lawService"
REQUIRED_PROVENANCE = (
    "law_id", "title", "law_type", "promulgated_on", "promulgation_no", "effective_on",
    "ministry", "source_url", "fetched_at", "raw_sha256", "fetch_method",
)


def _date(text: str | None) -> str:
    digits = re.sub(r"\D", "", text or "")
    if len(digits) != 8:
        raise ValueError("law XML date is not YYYYMMDD")
    return f"{digits[:4]}-{digits[4:6]}-{digits[6:]}"


def _text(node: ET.Element | None, tag: str) -> str:
    found = node.find(tag) if node is not None else None
    return (found.text or "").strip() if found is not None else ""


def _clean(text: str) -> str:
    return re.sub(r"[ \t]+", " ", text.replace("\r", "")).strip()


def _strip_leading_number(text: str, number: str) -> str:
    """Drop a repeated '제12조(일비)' / '①' / '1.' prefix so quotes read as sentences."""
    stripped = _clean(text)
    if number and stripped.startswith(number):
        stripped = stripped[len(number):].strip()
    return stripped


def _heading_line(text: str) -> str:
    """A chapter heading without amendment marks: "제1장 총칙 <개정 2008.12.31>" -> "제1장 총칙"."""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]*>|\[[^\]]*\]", "", text)).strip()


def chapter_path(current: list[str], heading: str) -> list[str]:
    """Keep 편 > 장 > 절 > 관: a new 장 drops the 절 under the previous one."""
    levels = ["편", "장", "절", "관"]
    level = re.match(r"제\d+(?:의\d+)?(편|장|절|관)", heading)
    if not level:
        return current
    depth = levels.index(level[1])
    kept = [h for h in current if levels.index(re.match(r"제\d+(?:의\d+)?(편|장|절|관)", h)[1]) < depth]
    return [*kept, heading]


def short_name_from_xml(raw: bytes) -> str | None:
    """The 법제처 official short name (법령명약칭) of a law.go.kr law XML, or None."""
    info = ET.fromstring(raw).find("기본정보")  # nosemgrep
    name = _clean(_text(info, "법령명약칭")) if info is not None else ""
    return name or None


def chapter_map_from_xml(raw: bytes) -> dict[str, str]:
    """Article key (제8조의2) -> its chapter path, from the 전문 units of a law.go.kr law XML."""
    root = ET.fromstring(raw)  # nosemgrep
    articles = root.find("조문")
    current: list[str] = []
    chapters: dict[str, str] = {}
    for unit in articles.findall("조문단위") if articles is not None else []:
        kind = _text(unit, "조문여부")
        if kind == "전문":
            current = chapter_path(current, _heading_line(_text(unit, "조문내용")))
        elif kind == "조문" and current:
            branch = _text(unit, "조문가지번호").lstrip("0")
            key = f"제{_text(unit, '조문번호')}조" + (f"의{branch}" if branch else "")
            chapters[key] = " > ".join(current)
    return chapters


def parse_law_xml(raw: bytes, *, pack_id: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Return (provenance metadata, sources). One source per paragraph, or per article without paragraphs."""
    try:
        root = ET.fromstring(raw)  # nosemgrep
    except ET.ParseError as exc:
        raise ValueError("law XML could not be parsed") from exc
    info = root.find("기본정보")
    if root.tag != "법령" or info is None or not _text(info, "법령ID") or not _text(info, "법령명_한글"):
        raise ValueError("law XML is missing 기본정보")
    meta = {
        "law_id": _text(info, "법령ID"),
        "title": _text(info, "법령명_한글"),
        "law_type": _text(info, "법종구분"),
        "promulgated_on": _date(_text(info, "공포일자")),
        "promulgation_no": _text(info, "공포번호"),
        "effective_on": _date(_text(info, "시행일자")),
        "ministry": _text(info, "소관부처"),
    }
    version = f"{meta['law_type']} 제{meta['promulgation_no']}호 · 공포 {meta['promulgated_on']} · 시행 {meta['effective_on']}"
    sources: list[dict[str, Any]] = []
    articles = root.find("조문")
    units = articles.findall("조문단위") if articles is not None else []
    article_titles = {
        _text(unit, "조문번호"): _text(unit, "조문제목")
        for unit in units if _text(unit, "조문여부") == "조문" and _text(unit, "조문제목")
    }
    for unit in units:
        if _text(unit, "조문여부") != "조문":
            continue  # chapter headings and 전문 carry no citable rule
        number = _text(unit, "조문번호")
        branch = _text(unit, "조문가지번호").lstrip("0")
        if branch:
            number = f"{number}조의{branch}"  # 제8조의2 is its own article, never 제8조
        else:
            number = f"{number}조"
        title = _text(unit, "조문제목")
        if title == "목적":
            continue  # purpose clauses match every question and cite nothing
        heading = f"제{number}" + (f"({title})" if title else "")
        effective = _date(_text(unit, "조문시행일자") or _text(info, "시행일자"))
        base = {
            "pack_id": pack_id, "title": meta["title"], "version": version,
            "effective_from": effective, "effective_to": None,
            "approval_status": "APPROVED", "rights_status": PUBLIC_LAW_RIGHTS,
            "source_kind": "PUBLIC_LAW", "page": None, "conflict_group": None,
            "scope": f"{meta['title']} 전체 · {meta['ministry']} 소관",
        }
        paragraphs = unit.findall("항")
        if not paragraphs:
            quote = _strip_leading_number(_text(unit, "조문내용"), heading)
            if quote:
                sources.append({**base, "id": f"LAW-{meta['law_id']}-제{number}", "clause": heading, "quote": quote})
            continue
        for index, paragraph in enumerate(paragraphs, start=1):
            marker = _text(paragraph, "항번호")
            # DRF also uses an unnumbered <항> as the container for an
            # article's list. Its governing rule remains in <조문내용>.
            lead = _strip_leading_number(_text(unit, "조문내용"), heading) if not marker else ""
            body = _strip_leading_number(_text(paragraph, "항내용"), marker)
            lines = [lead, body] if lead != body else [body]
            # Keep 호→목→세목 in source order; list-only chunks lose exceptions.
            lines.extend(_clean(item.text or "") for item in paragraph.iter()
                         if item.tag in {"호내용", "목내용", "세목내용"})
            quote = " ".join(line for line in lines if line)
            if quote:
                sources.append({**base, "id": f"LAW-{meta['law_id']}-제{number}-제{index}항",
                                "clause": f"{heading} 제{index}항" if marker else heading, "quote": quote})
    # Annex tables (별표) arrive as file links only; register a pointer so a
    # question about amounts can cite the table without inventing its numbers.
    annexes = root.find("별표")
    for annex in (annexes.findall("별표단위") if annexes is not None else []):
        # Number 0000 is the only annex of its kind, printed "[별표]" / "[별지 서식]" without a number.
        number = _text(annex, "별표번호").lstrip("0")
        branch = _text(annex, "별표가지번호").lstrip("0")
        if _text(annex, "별표구분") == "서식":
            # 서식 are numbered apart from 별표; "별표 2" and "별지 제2호서식" are different files.
            label = (f"별지 제{number}호" + (f"의{branch}" if branch else "") + "서식") if number else "별지 서식"
        else:
            label = (f"별표 {number}" + (f"의{branch}" if branch else "")) if number else "별표"
        title = _clean(_text(annex, "별표제목"))
        pdf = _text(annex, "별표서식PDF파일링크")
        if not title or title.startswith("삭제"):
            continue  # a deleted table keeps its number but carries nothing to cite
        # "제10조부터 제13조까지 및 제16조제1항 관련" → the statute's own article
        # titles (운임·일비·숙박비·식비), so a question about one of them finds the table.
        related: list[str] = []
        for start, end in re.findall(r"제(\d+)조(?:부터\s*제(\d+)조까지)?", title):
            for number in range(int(start), int(end or start) + 1):
                heading = article_titles.get(str(number))
                if heading and heading not in related:
                    related.append(heading)
        quote = title + (f" · 관련 조문: {'·'.join(related)}" if related else "")
        sources.append({
            "pack_id": pack_id, "title": meta["title"], "version": version,
            "effective_from": meta["effective_on"], "effective_to": None,
            "approval_status": "APPROVED", "rights_status": PUBLIC_LAW_RIGHTS,
            "source_kind": "PUBLIC_LAW", "page": None, "conflict_group": None,
            "scope": f"{meta['title']} {label} · {meta['ministry']} 소관",
            "id": f"LAW-{meta['law_id']}-{label.replace(' ', '')}", "clause": label,
            "quote": quote,
            "note": "표의 금액·구분은 법제처 첨부 파일에만 있어 본문으로 제공되지 않습니다. 담당자가 원문 파일을 확인해야 합니다.",
            "attachment_url": f"https://www.law.go.kr{pdf}" if pdf.startswith("/") else None,
        })
    if not sources:
        raise ValueError("law XML contains no citable articles")
    return meta, sources


def build_pack_files(folder: Path, raw: bytes, *, pack_id: str, fetched_at: str, source_url: str, label: str) -> dict[str, Any]:
    """Write raw XML plus pack/sources/forms files. forms.json is always empty for a public law."""
    meta, sources = parse_law_xml(raw, pack_id=pack_id)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "raw").mkdir(exist_ok=True)
    (folder / "raw" / "law.xml").write_bytes(raw)
    provenance = {**meta, "source_url": source_url, "fetched_at": fetched_at,
                  "raw_sha256": hashlib.sha256(raw).hexdigest(), "fetch_method": FETCH_METHOD}
    pack = {
        "id": pack_id, "name": meta["title"], "label": label, "synthetic": False, "kind": "public_law",
        "workflow": "규정 참조", "revision": f"{meta['promulgated_on']}-{meta['promulgation_no']}",
        "status": "PUBLIC_LAW_REFERENCE", "scope": provenance["ministry"] + " 소관 공개 법령 · 인용 참조 전용",
        "provenance": provenance,
    }
    (folder / "pack.json").write_text(json.dumps(pack, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (folder / "sources.json").write_text(json.dumps(sources, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (folder / "forms.json").write_text("[]\n", encoding="utf-8")
    return pack


def validate_public_law_pack(pack: dict[str, Any], folder: Path) -> None:
    """Loader guard: provenance, empty forms, raw hash and rights must all hold."""
    if pack.get("kind") != "public_law":
        raise ValueError(f"non-synthetic pack must be a public_law pack: {folder}")
    provenance = pack.get("provenance")
    if not isinstance(provenance, dict) or any(not provenance.get(key) for key in REQUIRED_PROVENANCE):
        raise ValueError(f"public law pack is missing provenance: {folder}")
    if pack.get("forms"):
        raise ValueError(f"public law pack must not define forms: {folder}")
    raw_path = folder / provenance.get("raw_file", "raw/law.xml")
    if raw_path.resolve().parent != (folder / "raw").resolve() or not raw_path.is_file() \
            or hashlib.sha256(raw_path.read_bytes()).hexdigest() != provenance["raw_sha256"]:
        raise ValueError(f"public law raw hash does not match provenance: {folder}")
    for source in pack.get("sources", []):
        if source.get("rights_status") != PUBLIC_LAW_RIGHTS or source.get("source_kind") != "PUBLIC_LAW":
            raise ValueError(f"public law source has wrong rights or kind: {source.get('id')}")
    tables_path = folder / "tables.json"
    if tables_path.is_file():
        from kr_law_rag.travel_rates import verify_rates_against_text
        tables = json.loads(tables_path.read_text(encoding="utf-8"))
        for clause, annex in tables.get("annexes", {}).items():
            pdf = folder / annex["file"]
            text_file = folder / annex["text_file"]
            if not pdf.is_file() or hashlib.sha256(pdf.read_bytes()).hexdigest() != annex["sha256"]:
                raise ValueError(f"annex file hash does not match: {clause}")
            if not text_file.is_file() or hashlib.sha256(text_file.read_bytes()).hexdigest() != annex["text_sha256"]:
                raise ValueError(f"annex text hash does not match: {clause}")
        rates = tables.get("domestic_rates")
        if rates:
            annex = tables["annexes"].get(rates["annex"])
            if not annex:
                raise ValueError("domestic rates name an annex that is not registered")
            problems = verify_rates_against_text(rates, (folder / annex["text_file"]).read_text(encoding="utf-8"))
            if problems:
                raise ValueError("domestic rates disagree with the annex text: " + "; ".join(problems))
        grade_table = tables.get("grade_table")
        if grade_table:
            from kr_law_rag.travel_rates import verify_grade_table_against_text
            annex = tables["annexes"].get(grade_table["annex"])
            if not annex:
                raise ValueError("grade table names an annex that is not registered")
            problems = verify_grade_table_against_text(grade_table, (folder / annex["text_file"]).read_text(encoding="utf-8"))
            if problems:
                raise ValueError("grade table disagrees with the annex text: " + "; ".join(problems))
        overseas = tables.get("overseas_rates")
        if overseas:
            from kr_law_rag.travel_rates import verify_overseas_against_text
            annex4 = tables["annexes"].get(overseas["annex"])
            annex3 = tables["annexes"].get(tables.get("air_fare", {}).get("annex", ""))
            if not annex4 or not annex3:
                raise ValueError("overseas tables name annexes that are not registered")
            problems = verify_overseas_against_text(
                overseas, (folder / annex4["text_file"]).read_text(encoding="utf-8"),
                tables["air_fare"], (folder / annex3["text_file"]).read_text(encoding="utf-8"))
            if problems:
                raise ValueError("overseas tables disagree with the annex text: " + "; ".join(problems))
        reference_tables = tables.get("reference_tables")
        if reference_tables is not None:
            from kr_law_rag.annex_tables import public_reference_table, verify_reference_table_against_text
            if not isinstance(reference_tables, dict):
                raise ValueError("reference_tables must be a mapping")
            sources_by_id = {src.get("id"): src for src in pack.get("sources", [])}
            verified_tables: dict[str, dict[str, Any]] = {}
            for table_id, table in reference_tables.items():
                if not isinstance(table, dict) or table.get("id") != table_id:
                    raise ValueError(f"reference table {table_id} has mismatched metadata")
                annex = tables["annexes"].get(table.get("annex", ""))
                if not annex:
                    raise ValueError(f"reference table {table_id} names an annex that is not registered")
                problems = verify_reference_table_against_text(
                    table, (folder / annex["text_file"]).read_text(encoding="utf-8"),
                )
                if problems:
                    raise ValueError(
                        f"reference table {table_id} disagrees with the annex text: " + "; ".join(problems)
                    )
                source = sources_by_id.get(table.get("source_id"))
                if source is None:
                    raise ValueError(f"reference table {table_id} names missing source: {table.get('source_id')}")
                projected = public_reference_table(table)
                source["reference_table"] = projected
                verified_tables[table_id] = projected
            tables["reference_tables"] = verified_tables
        pack["tables"] = tables


ORDINANCE_KINDS = {"C0001": "조례", "C0002": "규칙", "C0003": "훈령", "C0004": "예규", "C0005": "고시", "C0006": "의회규칙"}
_PARAGRAPH_MARK = re.compile(r"(?=[①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮])")


def parse_ordinance_xml(raw: bytes, *, pack_id: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """law.go.kr ``target=ordin``: <조문><조> rows whose 조내용 holds the whole article, ①② paragraphs inline."""
    try:
        root = ET.fromstring(raw)  # nosemgrep
    except ET.ParseError as exc:
        raise ValueError("ordinance XML could not be parsed") from exc
    info = root.find("자치법규기본정보")
    if info is None or not _text(info, "자치법규ID") or not _text(info, "자치법규명"):
        raise ValueError("ordinance XML is missing 자치법규기본정보")
    kind = ORDINANCE_KINDS.get(_text(info, "자치법규종류"), _text(info, "자치법규종류") or "자치법규")
    meta = {
        "law_id": _text(info, "자치법규ID"), "serial": _text(info, "자치법규일련번호"), "title": _text(info, "자치법규명"),
        "law_type": kind, "promulgated_on": _date(_text(info, "공포일자")), "promulgation_no": _text(info, "공포번호").lstrip("0") or "0",
        "effective_on": _date(_text(info, "시행일자")), "ministry": _text(info, "지자체기관명"),
    }
    version = f"{meta['ministry']} {kind} 제{meta['promulgation_no']}호 · 공포 {meta['promulgated_on']} · 시행 {meta['effective_on']}"
    base = {
        "pack_id": pack_id, "title": meta["title"], "version": version, "effective_from": meta["effective_on"], "effective_to": None,
        "approval_status": "APPROVED", "rights_status": PUBLIC_LAW_RIGHTS, "source_kind": "PUBLIC_LAW", "page": None,
        "conflict_group": None, "scope": f"{meta['title']} 전체 · {meta['ministry']} 자치법규",
    }
    sources: list[dict[str, Any]] = []
    articles = root.find("조문")
    for article in (articles.findall("조") if articles is not None else []):
        if _text(article, "조문여부") != "Y":
            continue
        number = int(_text(article, "조문번호")[:4] or "0")   # "000300" → 제3조; last two digits are the branch
        branch = int(_text(article, "조문번호")[4:6] or "0")
        label = f"제{number}조" + (f"의{branch}" if branch else "")
        title = _text(article, "조제목")
        if title == "목적":
            continue
        heading = label + (f"({title})" if title else "")
        body = _clean(_text(article, "조내용"))
        body = _strip_leading_number(body, heading)
        parts = [part.strip() for part in _PARAGRAPH_MARK.split(body) if part.strip()]
        if len(parts) > 1 and parts[0][0] in "①②③④⑤⑥⑦⑧⑨⑩":
            for index, part in enumerate(parts, start=1):
                quote = part[1:].strip() if part[0] in "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮" else part
                sources.append({**base, "id": f"ORD-{meta['law_id']}-{label}-제{index}항", "clause": f"{heading} 제{index}항", "quote": quote})
        elif body:
            sources.append({**base, "id": f"ORD-{meta['law_id']}-{label}", "clause": heading, "quote": body})
    annexes = root.find("별표")
    for annex in (annexes.findall("별표단위") if annexes is not None else []):
        title = _clean(_text(annex, "별표제목"))
        link = _text(annex, "별표첨부파일명")
        if not title:
            continue
        number = _text(annex, "별표번호").lstrip("0")
        label = f"별표 {number}" if number else "별표"
        sources.append({**base, "id": f"ORD-{meta['law_id']}-별표{number}", "clause": label, "quote": title,
                        "note": "표의 내용은 법제처 첨부 파일에만 있어 본문으로 제공되지 않습니다. 담당자가 원문 파일을 확인해야 합니다.",
                        "attachment_url": secure_law_link(link) if link.startswith("http") else None,
                        "scope": f"{meta['title']} {label} · {meta['ministry']} 자치법규"})
    if not sources:
        raise ValueError("ordinance XML contains no citable articles")
    return meta, sources


def build_ordinance_pack_files(folder: Path, raw: bytes, *, pack_id: str, fetched_at: str, source_url: str, label: str) -> dict[str, Any]:
    meta, sources = parse_ordinance_xml(raw, pack_id=pack_id)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "raw").mkdir(exist_ok=True)
    (folder / "raw" / "law.xml").write_bytes(raw)
    provenance = {**{key: value for key, value in meta.items() if key != "serial"}, "ordinance_serial": meta["serial"],
                  "source_url": source_url, "fetched_at": fetched_at, "raw_sha256": hashlib.sha256(raw).hexdigest(),
                  "fetch_method": "law.go.kr DRF lawService(ordin)"}
    pack = {
        "id": pack_id, "name": meta["title"], "label": label, "synthetic": False, "kind": "public_law",
        "workflow": "규정 참조", "revision": f"{meta['promulgated_on']}-{meta['promulgation_no']}",
        "status": "PUBLIC_LAW_REFERENCE", "scope": f"{meta['ministry']} 자치법규 · 인용 참조 전용", "provenance": provenance,
    }
    (folder / "pack.json").write_text(json.dumps(pack, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (folder / "sources.json").write_text(json.dumps(sources, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (folder / "forms.json").write_text("[]\n", encoding="utf-8")
    return pack


_ADMIN_ARTICLE = re.compile(r"^제(\d+)조(?:의(\d+))?\s*(?:\(([^)]*)\))?\s*(.*)$", re.DOTALL)
_PARAGRAPH_SIGNS = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮"


def parse_admin_rule_xml(raw: bytes, *, pack_id: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """law.go.kr ``target=admrul`` with 조문형식: flat <조문내용> rows, each a whole article with ①② inline.

    Chapter and section headings, purpose clauses and deleted articles cite nothing. Annex
    tables keep only their title and file link, as for statutes: their text is a drawn table
    whose amounts must be read from the original file.
    """
    try:
        root = ET.fromstring(raw)  # nosemgrep
    except ET.ParseError as exc:
        raise ValueError("admin rule XML could not be parsed") from exc
    info = root.find("행정규칙기본정보")
    if root.tag != "AdmRulService" or info is None or not _text(info, "행정규칙ID") or not _text(info, "행정규칙명"):
        raise ValueError("admin rule XML is missing 행정규칙기본정보")
    meta = {
        "law_id": _text(info, "행정규칙ID"), "admrul_serial": _text(info, "행정규칙일련번호"), "title": _text(info, "행정규칙명"),
        "law_type": _text(info, "행정규칙종류"), "promulgated_on": _date(_text(info, "발령일자")),
        "promulgation_no": _text(info, "발령번호"), "effective_on": _date(_text(info, "시행일자")),
        "ministry": _text(info, "소관부처명"), "department": _text(info, "담당부서기관명"),
    }
    version = f"{meta['ministry']} {meta['law_type']} 제{meta['promulgation_no']}호 · 발령 {meta['promulgated_on']} · 시행 {meta['effective_on']}"
    base = {
        "pack_id": pack_id, "title": meta["title"], "version": version, "effective_from": meta["effective_on"], "effective_to": None,
        "approval_status": "APPROVED", "rights_status": PUBLIC_LAW_RIGHTS, "source_kind": "PUBLIC_LAW", "page": None,
        "conflict_group": None, "scope": f"{meta['title']} 전체 · {meta['ministry']} 소관 행정규칙",
    }
    sources: list[dict[str, Any]] = []
    article_titles: dict[str, str] = {}
    for row in root.findall("조문내용"):
        match = _ADMIN_ARTICLE.match((row.text or "").strip())
        if not match:
            continue  # 제1장 / 제1절 headings
        number, branch, title, body = match.groups()
        label = f"제{number}조" + (f"의{branch}" if branch else "")
        heading = label + (f"({title})" if title else "")
        body = _clean(body)
        if title and not branch:
            article_titles.setdefault(number, heading)
        if title == "목적" or not body or body.startswith("삭제"):
            continue
        parts = [part.strip() for part in _PARAGRAPH_MARK.split(body) if part.strip()]
        if len(parts) > 1 and parts[0][0] in _PARAGRAPH_SIGNS:
            for index, part in enumerate(parts, start=1):
                quote = _clean(part[1:] if part[0] in _PARAGRAPH_SIGNS else part)
                if not quote or quote.lstrip("<").startswith("삭제"):
                    continue  # "③ <삭제 2021.12.1.>" keeps the numbering, not a rule
                sources.append({**base, "id": f"RULE-{meta['law_id']}-{label}-제{index}항", "clause": f"{heading} 제{index}항", "quote": quote})
        else:
            sources.append({**base, "id": f"RULE-{meta['law_id']}-{label}", "clause": heading, "quote": body})
    annexes = root.find("별표")
    for annex in (annexes.findall("별표단위") if annexes is not None else []):
        title = _clean(_text(annex, "별표제목"))
        if not title or title.startswith("삭제"):
            continue
        kind = _text(annex, "별표구분") or "별표"
        number = _text(annex, "별표번호").lstrip("0")
        branch = _text(annex, "별표가지번호").lstrip("0")
        label = (f"{kind} {number}" + (f"의{branch}" if branch else "")) if number else kind
        related: list[str] = []
        for start, end in re.findall(r"제(\d+)조(?:부터\s*제(\d+)조까지)?", title):
            for value in range(int(start), int(end or start) + 1):
                heading = article_titles.get(str(value))
                if heading and heading not in related:
                    related.append(heading)
        pdf = _text(annex, "별표서식PDF파일링크") or _text(annex, "별표서식파일링크")
        sources.append({
            **base, "id": f"RULE-{meta['law_id']}-{label.replace(' ', '')}", "clause": label,
            "quote": title + (f" · 관련 조문: {'·'.join(related)}" if related else ""),
            "scope": f"{meta['title']} {label} · {meta['ministry']} 소관 행정규칙",
            "note": "표의 금액·구분은 법제처 첨부 파일에만 있어 본문으로 제공되지 않습니다. 담당자가 원문 파일을 확인해야 합니다.",
            "attachment_url": f"https://www.law.go.kr{pdf}" if pdf.startswith("/") else None,
        })
    if not sources:
        raise ValueError("admin rule XML contains no citable articles")
    return meta, sources


def build_admin_rule_xml_pack_files(folder: Path, raw: bytes, *, pack_id: str, fetched_at: str, source_url: str, label: str) -> dict[str, Any]:
    meta, sources = parse_admin_rule_xml(raw, pack_id=pack_id)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "raw").mkdir(exist_ok=True)
    (folder / "raw" / "rule.xml").write_bytes(raw)
    provenance = {**meta, "source_url": source_url, "fetched_at": fetched_at, "raw_file": "raw/rule.xml",
                  "raw_sha256": hashlib.sha256(raw).hexdigest(), "fetch_method": "law.go.kr DRF lawService(admrul)"}
    pack = {
        "id": pack_id, "name": meta["title"], "label": label, "synthetic": False, "kind": "public_law",
        "workflow": "규정 참조", "revision": f"{meta['promulgated_on']}-{meta['promulgation_no']}",
        "status": "PUBLIC_LAW_REFERENCE", "scope": f"{meta['ministry']} 소관 행정규칙 · 인용 참조 전용", "provenance": provenance,
    }
    (folder / "pack.json").write_text(json.dumps(pack, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (folder / "sources.json").write_text(json.dumps(sources, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (folder / "forms.json").write_text("[]\n", encoding="utf-8")
    return pack

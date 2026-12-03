"""Administrative rules (예규·훈령·고시) from law.go.kr whose body ships only as an HWPX file.

HWPX is a zip of OWPML XML; paragraph text is read with the standard library
on the developer machine. A chapter is cut out by its heading and split on the
rule's own outline (Ⅰ. / 1. / 가.), one source per 가.-level section. Rules
are government works outside copyright (저작권법 제7조 제2호); provenance keeps
the rule id, issue number, attachment link and both file hashes.
"""

from __future__ import annotations

import hashlib
import json
import re
import zipfile
from io import BytesIO
from pathlib import Path
from typing import Any

from kr_law_rag.public_law import FETCH_METHOD, PUBLIC_LAW_RIGHTS, secure_law_link

ROMAN = re.compile(r"^[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]+\.\s*")
NUMBER = re.compile(r"^(\d+)\.\s*(?![\d)])")
HANGUL = re.compile(r"^([가-힣])\.\s*(?=\S)")  # "라.국내자동차운임" appears without a space in the body
FOOTNOTE_TAIL = re.compile(r"([)?.])\d{1,4}$")
QUOTE_LIMIT = 700
TABLE_QUOTE_LIMIT = 1000  # Keep a repeated merged value from hiding the following row.


def hwpx_paragraphs(raw: bytes) -> list[str]:
    """Read text once in document order, retaining table row/cell boundaries."""
    def tag(node):
        return node.tag.rsplit("}", 1)[-1]

    def table_blocks(table):
        rows = [row for row in table if tag(row) == "tr"]
        rendered = {}
        carried = {}
        width = int(table.get("colCnt", "0"))
        for row_index, row in enumerate(rows):
            values = {col: value for col, (end, value) in carried.items() if end > row_index}
            cursor = 0
            for cell in row:
                if tag(cell) != "tc":
                    continue
                addr = next((n for n in cell if tag(n) == "cellAddr"), None)
                span = next((n for n in cell if tag(n) == "cellSpan"), None)
                col = int(addr.get("colAddr", str(cursor))) if addr is not None else cursor
                cols = int(span.get("colSpan", "1")) if span is not None else 1
                height = int(span.get("rowSpan", "1")) if span is not None else 1
                if col < 0 or cols < 1 or height < 1 or col + cols > 1024:
                    raise ValueError("invalid HWPX table geometry")
                value = " ↵ ".join(blocks(cell))
                for offset in range(cols):
                    slot = col + offset
                    if slot in values:
                        raise ValueError("overlapping HWPX table cells")
                    values[slot] = value
                    carried[slot] = (row_index + height, value)
                cursor = col + cols
                width = max(width, cursor)
            rendered[id(row)] = values
        if not 0 <= width <= 1024:
            raise ValueError("invalid HWPX table width")
        for child in table:
            if tag(child) == "tr":
                values = rendered[id(child)]
                if width:
                    yield "│ " + " │ ".join(values.get(col, "") for col in range(width)) + " │"
            else:
                # Captions contain real text too, outside the row grid.
                yield from blocks(child)

    def blocks(node):
        pending: list[str] = []

        def flush():
            text = "".join(pending).strip()
            pending.clear()
            return [text] if text else []

        def visit(child):
            kind = tag(child)
            if kind == "t":
                pending.append("".join(child.itertext()))
            elif kind == "tbl":
                yield from flush()
                # Nested tables remain inside their containing cell.
                yield from table_blocks(child)
            elif kind == "p":
                yield from flush()
                yield from blocks(child)
            else:
                for item in child:
                    yield from visit(item)

        for child in node:
            yield from visit(child)
        yield from flush()

    with zipfile.ZipFile(BytesIO(raw)) as archive:
        sections = sorted(
            (name for name in archive.namelist() if re.fullmatch(r"Contents/section\d+\.xml", name)),
            key=lambda name: int(re.search(r"section(\d+)", name)[1]),
        )
        if not sections:
            raise ValueError("hwpx has no Contents/section*.xml")
        import xml.etree.ElementTree as ET  # nosemgrep
        out: list[str] = []
        for name in sections:
            root = ET.fromstring(archive.read(name))  # nosemgrep
            out.extend(blocks(root))
        return out


def _clean_heading(text: str) -> str:
    return FOOTNOTE_TAIL.sub(r"\1", text).strip()


def _annex_heading(text: str) -> bool:
    # An annex title may be inside a boxed/table cell. Display separators
    # must not hide its boundary and attach annex values to the prior clause.
    first = text[2:].partition(" │")[0] if text.startswith("│ ") else text
    return first.replace(" ", "").startswith(("별표및별지목록", "[별표", "[별지"))


def chapter_sections(paragraphs: list[str], chapter_prefix: str, next_chapter_prefix: str) -> list[dict[str, Any]]:
    """Sections of one chapter: outline path + heading + body. Table-of-contents rows (no body) are dropped."""
    start = next((i for i, text in enumerate(paragraphs) if text.replace(" ", "").startswith(chapter_prefix.replace(" ", ""))), None)
    if start is None:
        raise ValueError(f"chapter not found: {chapter_prefix}")
    end = next((i for i, text in enumerate(paragraphs) if i > start and text.replace(" ", "").startswith(next_chapter_prefix.replace(" ", ""))), len(paragraphs))
    # The chapter opens with a table of contents (which also lists annexes); the
    # body begins where the chapter header repeats. Annex and form listings after
    # the body restart their own numbering, so they end the chapter.
    first_roman = next((i for i, text in enumerate(paragraphs) if start < i < end and ROMAN.match(text)), None)
    body_start = start
    if first_roman is not None:
        # TOC page numbers may be appended directly to the heading. Compare
        # that TOC entry to a later body heading without deleting body digits.
        key = re.sub(r"\d+$", "", paragraphs[first_roman]).replace(" ", "")
        body_start = next((i for i, text in enumerate(paragraphs) if first_roman < i < end and text.replace(" ", "") == key), start)
    annex = next((i for i, text in enumerate(paragraphs) if body_start < i < end
                  and _annex_heading(text)), None)
    if annex is not None:
        end = annex
    chapter_header = paragraphs[start].replace(" ", "")
    roman = number = ""
    sections: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for text in paragraphs[body_start:end]:
        compact = text.replace(" ", "")
        if compact.startswith(chapter_header[:12]):
            continue  # repeated page header
        if ROMAN.match(text):
            roman, number = ROMAN.match(text).group(0).strip().rstrip("."), ""
            current = None
            continue
        if NUMBER.match(text):
            number = NUMBER.match(text).group(1)
            current = {"path": f"{roman}.{number}".strip("."), "heading": _clean_heading(text), "body": []}
            sections.append(current)
            continue
        if HANGUL.match(text):
            letter = HANGUL.match(text).group(1)
            current = {"path": f"{roman}.{number}.{letter}".strip("."), "heading": _clean_heading(text), "body": []}
            sections.append(current)
            continue
        if text.startswith("■") or _annex_heading(text):
            current = None  # annex/form listings after the last section are not rule text
            continue
        if current is not None:
            current["body"].append(_clean_heading(text))
    # The chapter opens with a table of contents whose rows repeat the body
    # headings; a path seen twice keeps its later (body) occurrence. Empty
    # sections (headings that only group 가./나. children) are dropped.
    by_path: dict[str, dict[str, Any]] = {}
    for section in sections:
        if len(" ".join(section["body"]).strip(" *·")) >= 20:  # a lone marker after trimming is not rule text
            by_path.pop(section["path"], None)
            by_path[section["path"]] = section
    return list(by_path.values())


def build_admin_rule_pack(folder: Path, raw_hwpx: bytes, *, pack_id: str, label: str, meta: dict[str, Any],
                          chapter_prefix: str, next_chapter_prefix: str, chapter_label: str, fetched_at: str) -> dict[str, Any]:
    paragraphs = hwpx_paragraphs(raw_hwpx)
    sections = chapter_sections(paragraphs, chapter_prefix, next_chapter_prefix)
    if not sections:
        raise ValueError("chapter yielded no sections")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "raw").mkdir(exist_ok=True)
    (folder / "raw" / "rule.hwpx").write_bytes(raw_hwpx)
    text_blob = "\n".join(paragraphs).encode("utf-8")
    (folder / "raw" / "rule.txt").write_bytes(text_blob)
    version = f"{meta['ministry']} {meta['rule_kind']} 제{meta['issue_no']}호 · 발령 {meta['issued_on']} · 시행 {meta['effective_on']}"
    sources = []
    for section in sections:
        has_table = any(line.startswith("│ ") for line in section["body"])
        separator = "\n" if has_table else " "
        body = separator.join(section["body"])
        quote_limit = TABLE_QUOTE_LIMIT if has_table else QUOTE_LIMIT
        quote = body if len(body) <= quote_limit else body[:quote_limit].rstrip() + "…"
        notes = []
        if len(body) > quote_limit:
            notes.append("본문이 길어 앞부분만 인용했습니다. 전문은 예규 첨부파일에서 확인해 주세요.")
        if has_table:
            notes.append("표는 병합 칸의 값을 각 행에 반복한 텍스트로 표시했습니다. ↵는 같은 칸의 다음 문단을 뜻합니다. 원래 표 배치는 첨부파일에서 확인해 주세요.")
        sources.append({
            "id": f"RULE-{meta['rule_id']}-{chapter_label}-{section['path']}",
            "pack_id": pack_id, "title": f"{meta['title']} {chapter_label}", "version": version,
            "effective_from": meta["effective_on"], "effective_to": None,
            "approval_status": "APPROVED", "rights_status": PUBLIC_LAW_RIGHTS, "source_kind": "PUBLIC_LAW",
            "page": None, "conflict_group": None,
            "scope": f"{meta['title']} {chapter_label} · {meta['ministry']} 소관 행정규칙",
            "clause": f"{chapter_label} {section['path']} {section['heading']}",
            "quote": quote,
            "note": " ".join(notes) or None,
            "attachment_url": secure_law_link(meta["attachment_url"]) if meta["attachment_url"] else None,
        })
    provenance = {
        "law_id": meta["rule_id"], "title": meta["title"], "law_type": meta["rule_kind"], "promulgated_on": meta["issued_on"],
        "promulgation_no": meta["issue_no"], "effective_on": meta["effective_on"], "ministry": meta["ministry"],
        "source_url": meta["source_url"], "attachment_url": meta["attachment_url"], "fetched_at": fetched_at,
        "raw_file": "raw/rule.hwpx", "raw_sha256": hashlib.sha256(raw_hwpx).hexdigest(),
        "text_sha256": hashlib.sha256(text_blob).hexdigest(), "fetch_method": "law.go.kr DRF lawService(admrul) + HWPX attachment",
        "chapter": chapter_label, "section_count": len(sources),
    }
    pack = {
        "id": pack_id, "name": meta["title"], "label": label, "synthetic": False, "kind": "public_law",
        "workflow": "규정 참조", "revision": f"{meta['issued_on']}-{meta['issue_no']}", "status": "PUBLIC_LAW_REFERENCE",
        "scope": f"{meta['ministry']} 소관 행정규칙 {chapter_label} · 인용 참조 전용", "provenance": provenance,
    }
    (folder / "pack.json").write_text(json.dumps(pack, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (folder / "sources.json").write_text(json.dumps(sources, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (folder / "forms.json").write_text("[]\n", encoding="utf-8")
    return pack


_ = FETCH_METHOD  # statutes keep their own method string; rules record theirs above

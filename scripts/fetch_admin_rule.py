"""Fetch one chapter of an administrative rule (예규·훈령·고시) whose body is an HWPX attachment.

Developer-machine step; the server reads the bundled pack. The API key is read
from the environment or a workspace ``.env`` and never written into the pack.

Example:
    LAW_API_KEY=... python3 scripts/fetch_admin_rule.py --query "공무원보수 등의 업무지침" \
        --ministry 인사혁신처 --chapter "제9장 공무원여비업무" --next-chapter "제10장" --chapter-label 제9장 \
        --pack-id rule-travel-expense-guideline --label "공무원 여비 업무 처리기준 (인사혁신처 예규 제9장)"
"""

from __future__ import annotations

import argparse
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET  # nosemgrep
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kr_law_rag.admin_rule import build_admin_rule_pack  # noqa: E402
from scripts.fetch_public_law import BASE, resolve_key  # noqa: E402


def _get(url: str, timeout: float = 120.0) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "kr-law-rag-fetch/1.0"})
    with urllib.request.urlopen(request, timeout=timeout) as response:  # nosemgrep
        return response.read()


def _date(text: str) -> str:
    digits = re.sub(r"\D", "", text or "")
    return f"{digits[:4]}-{digits[4:6]}-{digits[6:]}" if len(digits) == 8 else ""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--query", required=True)
    parser.add_argument("--ministry", required=True, help="소관부처명 to pick among search hits")
    parser.add_argument("--chapter", required=True, help="chapter heading prefix, e.g. '제9장 공무원여비업무'")
    parser.add_argument("--next-chapter", required=True)
    parser.add_argument("--chapter-label", required=True)
    parser.add_argument("--pack-id", required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--packs-root", type=Path, default=ROOT / "demo" / "packs")
    args = parser.parse_args()
    key = resolve_key()
    if not key:
        raise SystemExit("LAW_API_KEY is not set")
    search = ET.fromstring(_get(f"{BASE}/lawSearch.do?" + urllib.parse.urlencode(  # nosemgrep
        {"OC": key, "target": "admrul", "type": "XML", "query": args.query, "display": 20})))
    hits = [row for row in search.findall("admrul") if (row.findtext("소관부처명") or "").strip() == args.ministry]
    if not hits:
        raise SystemExit(f"no administrative rule found for {args.query!r} by {args.ministry}")
    serial = (hits[0].findtext("행정규칙일련번호") or "").strip()
    service = ET.fromstring(_get(f"{BASE}/lawService.do?" + urllib.parse.urlencode(  # nosemgrep
        {"OC": key, "target": "admrul", "type": "XML", "ID": serial})))
    info = service.find("행정규칙기본정보")
    if info is None or (info.findtext("현행여부") or "").strip() != "Y":
        raise SystemExit("rule is not current or has no basic info")
    links = [(node.text or "").strip() for node in service.iter("첨부파일링크")]
    names = [(node.text or "").strip() for node in service.iter("첨부파일명")]
    hwpx = next((link for link, name in zip(links, names) if name.lower().endswith(".hwpx")), None)
    if not hwpx:
        raise SystemExit("rule has no HWPX attachment")
    raw = _get(hwpx)
    if raw[:2] != b"PK":
        raise SystemExit("attachment is not a zip/HWPX file")
    meta = {
        "rule_id": (info.findtext("행정규칙ID") or "").strip(), "title": (info.findtext("행정규칙명") or "").strip(),
        "rule_kind": (info.findtext("행정규칙종류") or "").strip(), "issue_no": (info.findtext("발령번호") or "").strip(),
        "issued_on": _date(info.findtext("발령일자")), "effective_on": _date(info.findtext("시행일자")),
        "ministry": (info.findtext("소관부처명") or "").strip(),
        "source_url": f"{BASE}/lawService.do?target=admrul&type=XML&ID={serial}", "attachment_url": hwpx,
    }
    pack = build_admin_rule_pack(args.packs_root / args.pack_id, raw, pack_id=args.pack_id, label=args.label, meta=meta,
                                 chapter_prefix=args.chapter, next_chapter_prefix=args.next_chapter,
                                 chapter_label=args.chapter_label, fetched_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    provenance = pack["provenance"]
    print(f"registered {args.pack_id}: {provenance['title']} {provenance['chapter']} · {provenance['law_type']} 제{provenance['promulgation_no']}호 · "
          f"시행 {provenance['effective_on']} · {provenance['section_count']} sections · sha256 {provenance['raw_sha256'][:12]}")


if __name__ == "__main__":
    main()

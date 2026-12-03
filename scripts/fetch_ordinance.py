"""Fetch a local-government ordinance (자치법규) from law.go.kr as a public-law reference pack.

Developer-machine step. Picks the current ordinance whose name and 지자체기관명
match exactly, reads it by 자치법규일련번호 (MST), and bundles it with provenance.

Example:
    LAW_API_KEY=... python3 scripts/fetch_ordinance.py --name "서울특별시 공무원여비 조례" --org 서울특별시 \
        --pack-id ordin-seoul-travel-expense --label "서울특별시 공무원여비 조례 (법제처 자치법규)"
"""

from __future__ import annotations

import argparse
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET  # nosemgrep
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kr_law_rag.public_law import build_ordinance_pack_files  # noqa: E402
from scripts.fetch_public_law import BASE, _get, resolve_key  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--name", required=True, help="exact 자치법규명")
    parser.add_argument("--org", required=True, help="exact 지자체기관명")
    parser.add_argument("--pack-id", required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--packs-root", type=Path, default=ROOT / "demo" / "packs")
    args = parser.parse_args()
    key = resolve_key()
    if not key:
        raise SystemExit("LAW_API_KEY is not set")
    search = ET.fromstring(_get(f"{BASE}/lawSearch.do?" + urllib.parse.urlencode(  # nosemgrep
        {"OC": key, "target": "ordin", "type": "XML", "query": args.name, "display": 100})))
    hits = [row for row in search.findall("law")
            if (row.findtext("자치법규명") or "").strip() == args.name and (row.findtext("지자체기관명") or "").strip() == args.org]
    if not hits:
        raise SystemExit(f"no ordinance named {args.name!r} by {args.org}")
    hits.sort(key=lambda row: (row.findtext("시행일자") or ""), reverse=True)
    serial = (hits[0].findtext("자치법규일련번호") or "").strip()
    raw = _get(f"{BASE}/lawService.do?" + urllib.parse.urlencode({"OC": key, "target": "ordin", "type": "XML", "MST": serial}))
    source_url = f"{BASE}/lawService.do?target=ordin&type=XML&MST={serial}"
    pack = build_ordinance_pack_files(args.packs_root / args.pack_id, raw, pack_id=args.pack_id, label=args.label, source_url=source_url,
                                      fetched_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    provenance = pack["provenance"]
    print(f"registered {args.pack_id}: {provenance['title']} · {provenance['ministry']} {provenance['law_type']} 제{provenance['promulgation_no']}호 · "
          f"시행 {provenance['effective_on']} · sha256 {provenance['raw_sha256'][:12]}")


if __name__ == "__main__":
    main()

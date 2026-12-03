"""Fetch a Korean statute from law.go.kr and write it as a public-law reference pack.

Runs on the developer machine only. The demo server stays offline and reads
the bundled result. The API key is read from the environment or a workspace
``.env`` and never written into the pack or its provenance URL.

Example:
    LAW_API_KEY=... python3 scripts/fetch_public_law.py --query "공무원 여비 규정" \
        --pack-id law-public-travel-expense --label "공무원 여비 규정 (법제처 공개 법령)"
"""

from __future__ import annotations

import argparse
import os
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

from kr_law_rag.public_law import build_pack_files  # noqa: E402

BASE = "https://www.law.go.kr/DRF"
KEY_NAMES = ("LAW_API_KEY", "LAW_GO_KR_API_KEY")
DEFAULT_ENV_FILES = (ROOT.parent / ".env",)


def resolve_key(env_files=DEFAULT_ENV_FILES) -> str | None:
    for name in KEY_NAMES:
        value = os.getenv(name, "").strip()
        if value:
            return value
    for path in env_files:
        try:
            lines = Path(path).read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            match = re.match(r"^\s*(LAW_API_KEY|LAW_GO_KR_API_KEY)\s*=\s*(.+?)\s*$", line)
            if match:
                return match.group(2).strip("\"'")
    return None


def _get(url: str, timeout: float = 60.0) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "kr-law-rag-fetch/1.0"})
    with urllib.request.urlopen(request, timeout=timeout) as response:  # nosemgrep
        return response.read()


def search_current_serial(key: str, query: str) -> tuple[str, str]:
    """Return (법령일련번호, 법령명) of the current revision matching the query."""
    url = f"{BASE}/lawSearch.do?" + urllib.parse.urlencode({"OC": key, "target": "law", "type": "XML", "query": query})
    root = ET.fromstring(_get(url))  # nosemgrep
    if (root.findtext("resultCode") or "").strip() != "00":
        raise SystemExit(f"law.go.kr search failed: {root.findtext('resultMsg')}")
    rows = [row for row in root.findall("law") if (row.findtext("현행연혁코드") or "").strip() == "현행"]
    exact = [row for row in rows if (row.findtext("법령명한글") or "").strip() == query]
    chosen = (exact or rows)[:1]
    if not chosen:
        raise SystemExit(f"no current statute found for: {query}")
    row = chosen[0]
    return (row.findtext("법령일련번호") or "").strip(), (row.findtext("법령명한글") or "").strip()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--query", required=True)
    parser.add_argument("--pack-id", required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--packs-root", type=Path, default=ROOT / "demo" / "packs")
    args = parser.parse_args()
    key = resolve_key()
    if not key:
        raise SystemExit("LAW_API_KEY is not set; register at https://open.law.go.kr/ and export the key")
    serial, title = search_current_serial(key, args.query)
    raw = _get(f"{BASE}/lawService.do?" + urllib.parse.urlencode({"OC": key, "target": "law", "type": "XML", "MST": serial}))
    # Provenance keeps the public URL shape without the caller's key.
    source_url = f"{BASE}/lawService.do?target=law&type=XML&MST={serial}"
    pack = build_pack_files(
        args.packs_root / args.pack_id, raw, pack_id=args.pack_id, label=args.label, source_url=source_url,
        fetched_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )
    provenance = pack["provenance"]
    print(f"registered {args.pack_id}: {title} · {provenance['law_type']} 제{provenance['promulgation_no']}호 · "
          f"시행 {provenance['effective_on']} · sha256 {provenance['raw_sha256'][:12]}")


if __name__ == "__main__":
    main()

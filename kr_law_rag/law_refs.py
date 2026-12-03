"""Articles a Korean guidance text cites, resolved to bundled statute packs.

"법 제10조", "「국가공무원법」 제61조", "동법 시행령 [별표 2]" → (pack_id, "제10조" | "별표 2").
The law name must sit right before the article. A bare article right after another one in the
same list inherits its law; any other bare article is skipped as ambiguous. An act that is not
bundled resolves to UNBUNDLED. The same rule built the held-out RAG quality set (2026-11-01).
"""
from __future__ import annotations

import re

KNOWN = [  # (name pattern, act pack, decree pack)
    (r"청탁금지법|부정청탁\s*및\s*금품등\s*수수의\s*금지에\s*관한\s*법률", "law-anti-graft", "decree-anti-graft"),
    (r"(?:공직자의\s*)?이해충돌\s*방지법", "law-conflict-of-interest", "decree-conflict-of-interest"),
    (r"공무원\s*행동\s*강령", "law-code-of-conduct", None),
    (r"국가공무원법", "law-national-public-officials", None),
    (r"공직자\s*윤리법", "law-public-ethics", "decree-public-ethics"),
]
ARTICLE = re.compile(r"\[?(?P<annex>별표\s*\d+)\]?|(?P<art>제\d+조(?:의\d+)?)")
DECREE_OF = {act: decree for _, act, decree in KNOWN}


def cited_articles(text: str, main: str, decree: str | None) -> list[dict]:
    found: list[dict] = []
    last_act, prev_end, prev_pack = main, -100, None
    for m in ARTICLE.finditer(text):
        pre = text[:m.start()].rstrip()
        pack = None
        bracket = re.search(r"「([^」]{1,40})」\s*(시행령)?$", pre)
        named = next(((act, dec, bool(k[2])) for pattern, act, dec in KNOWN
                      for k in [re.search(r"(?:^|[^가-힣])(" + pattern + r")\s*(시행령)?$", pre)] if k), None)
        if bracket:
            hit = next(((act, dec) for pattern, act, dec in KNOWN if re.fullmatch(pattern, bracket[1].strip())), None)
            pack = ((hit[1] or "UNBUNDLED") if bracket[2] else hit[0]) if hit else "UNBUNDLED"
            if hit and not bracket[2]:
                last_act = hit[0]
        elif named:
            act, dec, is_decree = named
            pack = (dec or "UNBUNDLED") if is_decree else act
            last_act = act
        elif re.search(r"(?:^|[^가-힣])(?:같은\s*법|동법)\s*시행령$", pre):
            pack = DECREE_OF.get(last_act) or "UNBUNDLED"
        elif re.search(r"(?:^|[^가-힣])(?:같은\s*법|동법)$", pre):
            pack = last_act
        elif re.search(r"(?:^|[^가-힣])법$", pre):
            pack, last_act = main, main
        elif re.search(r"(?:^|[^가-힣])(?:영|시행령|같은\s*영)$", pre):
            pack = DECREE_OF.get(last_act) or decree or "UNBUNDLED"
        elif re.search(r"[가-힣]{2,}(?:법|령|규칙|조례|규정|지침|강령|기준)\s*(?:시행령|시행규칙)?$", pre):
            pack = "UNBUNDLED"
        elif m.start() - prev_end <= 6 and prev_pack:
            pack = prev_pack  # "제10조 및 제8조", "제5조, 제6조"
        if pack is None:
            prev_end, prev_pack = m.end(), None
            continue
        unit = m["art"] or re.sub(r"\s+", " ", m["annex"]).strip()
        item = {"pack_id": pack, "unit": unit}
        if item not in found:
            found.append(item)
        tail = re.match(r"(?:제\d+항|제\d+호|[가-하]목|\s|및|,|ㆍ|·)*", text[m.end():])
        prev_end, prev_pack = m.end() + (tail.end() if tail else 0), pack
    return found

"""Command-line interface for kr-law-rag."""
from __future__ import annotations

import argparse
import json
import sys

from kr_law_rag.engine import LawSearchEngine


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="kr-law-rag",
        description="대한민국 공개 법령·행정규칙·별표 근거 검증 오프라인 RAG CLI",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_search = sub.add_parser("search", help="자연어 질문으로 공개 법령·별표 근거 조문 검색")
    p_search.add_argument("query", help="검색할 법령/규정 질문")
    p_search.add_argument("--as-of", help="기준일 (YYYY-MM-DD)")
    p_search.add_argument("--top", type=int, default=5, help="최대 반환 조문 수 (기본: 5)")
    p_search.add_argument("--pack", action="append", help="특정 법령 팩 ID로 검색 범위 제한 (반복 가능)")
    p_search.add_argument("--strict-gate", action="store_true", help="낮은 확신도 시 후보 대신 보류 안내만 표시")
    p_search.add_argument("--json", action="store_true", help="JSON 형식으로 출력")

    p_list = sub.add_parser("list-packs", help="수록된 공개 법령·행정규칙·자치법규 팩 목록 출력")
    p_list.add_argument("--json", action="store_true", help="JSON 형식으로 출력")

    sub.add_parser("verify-packs", help="전체 공개 팩 SHA-256 해시 및 별표 수치 대조 검증")

    p_serve = sub.add_parser("serve", help="로컬 검색 웹 UI 서버 실행 (127.0.0.1)")
    p_serve.add_argument("--host", default="127.0.0.1", help="바인딩 호스트 (기본: 127.0.0.1)")
    p_serve.add_argument("--port", type=int, default=8080, help="포트 번호 (기본: 8080)")

    args = parser.parse_args(argv)
    engine = LawSearchEngine()

    if args.cmd == "list-packs":
        packs = engine.list_packs()
        if args.json:
            print(json.dumps(packs, ensure_ascii=False, indent=2))
        else:
            print(f"총 {len(packs)}개 공개 법령·행정규칙·자치법규 팩:")
            for p in packs:
                tbl = " [별표검증]" if p["has_reference_tables"] else ""
                print(f"- {p['id']:32s} | {p['short_name']} ({p['source_count']}조항){tbl}")
        return 0

    if args.cmd == "verify-packs":
        report = engine.verify_all_packs()
        print(
            f"PASS: {report['pack_count']}개 팩 · {report['source_count']}개 조문 · "
            f"별표 검증표 {report['reference_table_count']}건 무결성 확인 완료"
        )
        return 0

    if args.cmd == "search":
        res = engine.search(
            args.query,
            as_of=args.as_of,
            pack_ids=args.pack,
            top_k=args.top,
            follow_up=not args.strict_gate,
        )
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0
        print(f"질문: {res['query']} (기준일: {res['as_of']})")
        print(f"상태: {res['status']} | 확신도: {res['confidence']} | 최고점수: {res['top_score']} | 검색 팩: {len(res['packs_searched'])}개")
        if res.get("clarification"):
            print(f"[안내] {res['clarification'].get('question', '')}")
        for idx, item in enumerate(res["items"], 1):
            print(f"\n[{idx}] {item['title']} — {item['clause']} ({item['pack_id']}, 시행 {item.get('effective_from') or '-'})")
            print(f"    {item['quote'][:260]}")
            if item.get("reference_table"):
                rt = item["reference_table"]
                print(f"    [검증된 별표: {rt.get('title')}] ({len(rt.get('rows') or [])}행)")
        if not res["items"]:
            print("\n일치하는 조문 후보가 없습니다.")
        print(f"\n※ {res['warning']}")
        return 0

    if args.cmd == "serve":
        import uvicorn
        from kr_law_rag.web_app import create_app

        app = create_app(engine=engine)
        uvicorn.run(app, host=args.host, port=args.port, log_level="info")
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

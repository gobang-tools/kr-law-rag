from __future__ import annotations

import unittest

from fastapi.testclient import TestClient

from kr_law_rag.cli import main as cli_main
from kr_law_rag.engine import LawSearchEngine
from kr_law_rag.web_app import create_app


class KrLawRagTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.engine = LawSearchEngine()
        cls.client = TestClient(create_app(engine=cls.engine))

    def test_verify_58_public_packs(self) -> None:
        report = self.engine.verify_all_packs()
        self.assertTrue(report["ok"])
        self.assertEqual(report["pack_count"], 58)
        self.assertGreater(report["source_count"], 1000)
        self.assertGreater(report["reference_table_count"], 0)

    def test_representative_queries_and_reference_tables(self) -> None:
        cases = [
            ("청탁금지법 음식물 선물 한도는 얼마인가요?", "decree-anti-graft", True),
            ("수의계약 금액 기준이 어떻게 되나요?", "decree-national-contract", False),
            ("공무원 국내 출장 일비 숙박비는 얼마인가요?", "law-public-travel-expense", False),
            ("공공기록물 보존기간 기준을 알려주세요", "decree-records", True),
            ("정보공개 청구 처리기간은 며칠인가요?", "law-info-disclosure", False),
        ]
        for q, expected_pack, expect_ref_table in cases:
            res = self.engine.search(q, as_of="2026-12-03", top_k=5)
            pack_ids = [it["pack_id"] for it in res["items"]]
            self.assertIn(expected_pack, pack_ids, msg=f"Missing {expected_pack} in {pack_ids} for {q}")
            if expect_ref_table:
                self.assertTrue(
                    any(it.get("reference_table") for it in res["items"]),
                    msg=f"Expected verified reference_table for {q}",
                )

    def test_unrelated_query_does_not_hallucinate(self) -> None:
        res = self.engine.search("오늘 점심 메뉴 추천", as_of="2026-12-03")
        self.assertEqual(res["items"], [])
        self.assertIn(res["confidence"], ("LOW", "NONE"))

    def test_pii_input_blocked(self) -> None:
        res = self.engine.search("청탁금지법 한도 900101-1234567", as_of="2026-12-03")
        self.assertEqual(res["status"], "PRIVACY_BLOCKED")
        self.assertEqual(res["items"], [])

    def test_web_api_and_cli(self) -> None:
        r_idx = self.client.get("/")
        self.assertEqual(r_idx.status_code, 200)
        r_health = self.client.get("/api/health")
        self.assertEqual(r_health.status_code, 200)
        self.assertEqual(r_health.json()["pack_count"], 58)
        r_packs = self.client.get("/api/packs")
        self.assertEqual(len(r_packs.json()["packs"]), 58)
        r_search = self.client.post("/api/search", json={"q": "청탁금지법 식사 한도", "as_of": "2026-12-03"})
        self.assertEqual(r_search.status_code, 200)
        self.assertGreater(len(r_search.json()["items"]), 0)

        self.assertEqual(cli_main(["verify-packs"]), 0)
        self.assertEqual(cli_main(["list-packs"]), 0)
        self.assertEqual(cli_main(["search", "청탁금지법 식사 한도", "--top", "3"]), 0)


if __name__ == "__main__":
    unittest.main()

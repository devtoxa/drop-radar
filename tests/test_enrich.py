#!/usr/bin/env python3
"""enrich.py 파싱/검증 로직 테스트 (모델 없이 mock 응답으로).

실행: python3 -m unittest discover -s tests -v
"""

import json
import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import enrich  # noqa: E402

TODAY = date(2026, 12, 18)


def make(title="롯데칠성 경품 행사…이달 28일까지", **kw):
    item = {
        "guid": "google_news:x", "title": title,
        "url": "https://example.com/e", "source": "구글 뉴스",
        "source_key": "google_news", "start_date": None, "end_date": None,
        "announce_date": None, "prize": "", "prize_name": "",
        "category": "etc", "tags": [], "merged_titles": [],
        "first_seen": "2026-12-18", "last_seen": "2026-12-18",
    }
    item.update(kw)
    return item


class ParseModelJsonTest(unittest.TestCase):
    def test_plain_json(self):
        obj = enrich.parse_model_json('{"end_date": "2026-12-28"}')
        self.assertEqual(obj["end_date"], "2026-12-28")

    def test_json_with_surrounding_text(self):
        obj = enrich.parse_model_json(
            '결과입니다:\n```json\n{"prize_name": "네이버페이"}\n```')
        self.assertEqual(obj["prize_name"], "네이버페이")

    def test_invalid(self):
        self.assertIsNone(enrich.parse_model_json("날짜를 찾을 수 없습니다"))
        self.assertIsNone(enrich.parse_model_json("{깨진 json"))
        self.assertIsNone(enrich.parse_model_json(""))


class ValidateResultTest(unittest.TestCase):
    def test_explicit_date_accepted(self):
        item = make("경품 행사 12월 18일부터 12월 24일까지, 발표 12월 28일")
        accepted = enrich.validate_result(
            {"start_date": "2026-12-18", "end_date": "2026-12-24",
             "announce_date": "2026-12-28", "prize_name": None}, item, TODAY)
        self.assertEqual(accepted, {
            "start_date": "2026-12-18", "end_date": "2026-12-24",
            "announce_date": "2026-12-28"})

    def test_hallucinated_date_without_evidence_rejected(self):
        item = make("연말 경품 이벤트 진행")
        accepted = enrich.validate_result(
            {"end_date": "2026-12-31"}, item, TODAY)
        self.assertEqual(accepted, {})

    def test_relative_expressions_accepted(self):
        self.assertEqual(
            enrich.validate_result({"end_date": "2026-12-31"},
                                   make("연말까지 경품 응모"), TODAY),
            {"end_date": "2026-12-31"})
        self.assertEqual(
            enrich.validate_result({"end_date": "2026-12-25"},
                                   make("크리스마스까지 쿠폰 증정"), TODAY),
            {"end_date": "2026-12-25"})
        self.assertEqual(
            enrich.validate_result({"end_date": "2026-12-31"},
                                   make("이달 말까지 이벤트"), TODAY),
            {"end_date": "2026-12-31"})

    def test_day_only_range_accepted(self):
        item = make("영주로서 16~20일 연말 쇼핑 이벤트")
        accepted = enrich.validate_result(
            {"start_date": "2026-12-16", "end_date": "2026-12-20"},
            item, TODAY)
        self.assertEqual(len(accepted), 2)

    def test_out_of_range_and_bad_format_rejected(self):
        item = make("12월 28일까지 경품 행사")
        for bad in ("2020-12-28", "2030-12-28", "2026/12/28", "12월 28일"):
            self.assertEqual(
                enrich.validate_result({"end_date": bad}, item, TODAY), {},
                bad)

    def test_start_after_end_rejected(self):
        item = make("12월 18일부터 12월 24일까지 경품 행사")
        accepted = enrich.validate_result(
            {"start_date": "2026-12-24", "end_date": "2026-12-18"},
            item, TODAY)
        self.assertEqual(accepted, {})

    def test_existing_value_not_overwritten(self):
        item = make("12월 28일까지 경품 행사", end_date="2026-12-28")
        accepted = enrich.validate_result(
            {"end_date": "2026-12-25"}, item, TODAY)
        self.assertNotIn("end_date", accepted)

    def test_prize_must_exist_in_text(self):
        item = make("네이버페이 1만원권 경품 이벤트")
        self.assertEqual(
            enrich.validate_result({"prize_name": "네이버페이 1만원권"},
                                   item, TODAY),
            {"prize_name": "네이버페이 1만원권"})
        self.assertEqual(
            enrich.validate_result({"prize_name": "아이폰 17"}, item, TODAY),
            {})
        self.assertEqual(
            enrich.validate_result({"prize_name": "경품"}, item, TODAY), {})


class EnrichItemsTest(unittest.TestCase):
    def test_mock_inference_fills_and_marks_checked(self):
        items = [make("12월 28일까지 네이버페이 경품 행사")]
        calls = []

        def fake_infer(item, today):
            calls.append(item["guid"])
            return json.dumps({"start_date": None, "end_date": "2026-12-28",
                               "announce_date": None,
                               "prize_name": "네이버페이"},
                              ensure_ascii=False)

        checked, filled = enrich.enrich_items(items, fake_infer, TODAY)
        self.assertEqual((checked, filled), (1, 2))
        self.assertEqual(items[0]["end_date"], "2026-12-28")
        self.assertEqual(items[0]["prize"], "네이버페이")
        self.assertTrue(items[0]["semantic_hash"])
        self.assertEqual(items[0]["semantic_checked_at"], "2026-12-18")

        # 제목이 그대로면 다시 분석하지 않는다
        checked2, _ = enrich.enrich_items(items, fake_infer, TODAY)
        self.assertEqual(checked2, 0)
        self.assertEqual(len(calls), 1)

        # 제목이 바뀌면 재분석 대상이 된다
        items[0]["title"] = "12월 30일까지 네이버페이 경품 행사"
        self.assertTrue(enrich.needs_enrichment(items[0]))

    def test_full_item_skipped(self):
        item = make(start_date="2026-12-18", end_date="2026-12-24",
                    announce_date="2026-12-28", prize_name="네이버페이")
        self.assertFalse(enrich.needs_enrichment(item))


if __name__ == "__main__":
    unittest.main()

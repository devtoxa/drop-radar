#!/usr/bin/env python3
"""중복 제거, 발표일+14일 제거 규칙, 파서 단위 테스트.

실행: python3 -m unittest discover -s tests -v
"""

import sys
import unittest
import xml.etree.ElementTree as ET
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import crawler  # noqa: E402

TODAY = date(2026, 12, 18)


def make(title="테스트 경품 이벤트", guid="danawa:abc", end="2026-12-24",
         announce="2026-12-28", first_seen="2026-12-18", source="다나와"):
    return {
        "guid": guid, "title": title, "url": "https://example.com/e1",
        "source": source, "source_key": "danawa",
        "start_date": "2026-12-18", "end_date": end,
        "announce_date": announce, "prize": "네이버페이 2만원",
        "category": "pc-it", "tags": [],
        "first_seen": first_seen, "last_seen": first_seen,
    }


class RetentionTest(unittest.TestCase):
    def test_announce_plus_14_included_on_boundary(self):
        item = make(announce="2026-12-28")
        self.assertTrue(crawler.in_feed(item, date(2027, 1, 11)))   # 발표일+14
        self.assertFalse(crawler.in_feed(item, date(2027, 1, 12)))  # 발표일+15

    def test_announce_takes_priority_over_deadline(self):
        # 마감+14(2027-01-07)가 지났어도 발표일+14 전이면 남는다.
        item = make(end="2026-12-24", announce="2026-12-28")
        self.assertTrue(crawler.in_feed(item, date(2027, 1, 10)))

    def test_deadline_plus_14_without_announce(self):
        item = make(announce=None, end="2026-12-24")
        self.assertTrue(crawler.in_feed(item, date(2027, 1, 7)))
        self.assertFalse(crawler.in_feed(item, date(2027, 1, 8)))

    def test_no_dates_uses_first_seen_plus_14(self):
        item = make(announce=None, end=None, first_seen="2026-12-18")
        self.assertTrue(crawler.in_feed(item, date(2027, 1, 1)))
        self.assertFalse(crawler.in_feed(item, date(2027, 1, 2)))


class MergeTest(unittest.TestCase):
    def test_same_guid_dedupes_and_keeps_first_seen(self):
        existing = {"danawa:abc": make(first_seen="2026-12-10")}
        collected = [{k: v for k, v in make().items() if k not in ("first_seen", "last_seen")}]
        collected[0]["prize"] = "새 경품"
        merged = crawler.merge_items(existing, collected, TODAY)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged["danawa:abc"]["first_seen"], "2026-12-10")
        self.assertEqual(merged["danawa:abc"]["prize"], "새 경품")
        self.assertEqual(merged["danawa:abc"]["last_seen"], "2026-12-18")

    def test_cross_source_same_title_and_deadline_merges(self):
        existing = {"danawa:abc": make(title="마이크로닉스 응원 댓글 이벤트!")}
        dup = make(title="마이크로닉스 응원 댓글 이벤트", guid="quasarzone:123", source="퀘이사존")
        dup = {k: v for k, v in dup.items() if k not in ("first_seen", "last_seen")}
        merged = crawler.merge_items(existing, [dup], TODAY)
        self.assertEqual(len(merged), 1)

    def test_new_item_gets_first_seen_today(self):
        item = {k: v for k, v in make(guid="danawa:new").items() if k not in ("first_seen", "last_seen")}
        merged = crawler.merge_items({}, [item], TODAY)
        self.assertEqual(merged["danawa:new"]["first_seen"], "2026-12-18")

    def test_no_count_limit(self):
        collected = []
        for i in range(300):
            item = make(title=f"이벤트 {i}", guid=f"danawa:{i}")
            collected.append({k: v for k, v in item.items() if k not in ("first_seen", "last_seen")})
        merged = crawler.merge_items({}, collected, TODAY)
        self.assertEqual(len(merged), 300)


class FilterTest(unittest.TestCase):
    def test_excludes_winner_announcement_and_sale_only(self):
        self.assertTrue(crawler.is_excluded("12월 이벤트 당첨자 발표"))
        self.assertTrue(crawler.is_excluded("연말 특가 할인 기획전"))
        self.assertTrue(crawler.is_excluded("신입 채용 공고"))
        self.assertFalse(crawler.is_excluded("특가 기념 경품 추첨 이벤트"))
        self.assertFalse(crawler.is_excluded("PALIT RTX 5070 룰렛!"))


class ParserTest(unittest.TestCase):
    def test_quasarzone_detail_table(self):
        html_doc = """
        <html><head><title>마이크로닉스 응원 댓글 이벤트 &gt; 이벤트 | 퀘이사존</title></head>
        <body><table>
        <tr><td>이벤트명</td><td>마이크로닉스 응원 댓글 이벤트</td></tr>
        <tr><td>이벤트 기간</td><td>12월 16일 ~ 12월 30일 23시 59분까지</td></tr>
        <tr><td>당첨자 발표</td><td>2027년 1월 4일 이후</td></tr>
        <tr><td>경품</td><td>게이밍 기계식 키보드 1명, 모니터 스탠드 2명</td></tr>
        </table></body></html>"""
        item = crawler.parse_quasarzone_detail(
            html_doc, "13193038", "https://quasarzone.com/bbs/qe_event/views/13193038", TODAY)
        self.assertIsNotNone(item)
        self.assertEqual(item["end_date"], "2026-12-30")
        self.assertEqual(item["announce_date"], "2027-01-04")
        self.assertIn("키보드", item["prize"])
        self.assertEqual(item["guid"], "quasarzone:13193038")

    def test_danawa_prize_extraction(self):
        html_doc = "<p>이벤트 안내 ㆍ 경품 네이버페이 포인트 2만원권 5 명 ㆍ 당첨인원 5명 ㆍ 응모기간 2026-12-18 ~ 2026-12-24</p>"
        self.assertEqual(crawler.extract_danawa_prize(html_doc), "네이버페이 포인트 2만원권 5 명")

    def test_compuzone_detail_filter(self):
        promo = '<meta property="og:title" content="서피스 연말 프로모션 : 컴퓨존"><p>[사은품 행사 규정]</p>'
        # 단순 프로모션 + 사은품 규정만으로는 제외한다.
        self.assertIsNone(crawler.parse_compuzone_detail(promo, "1", "https://example.com", None, date(2026, 12, 31)))
        review = '<meta property="og:title" content="HPE Networking 12월 이벤트 : 컴퓨존"><p>[이용후기 행사 규정]</p>'
        item = crawler.parse_compuzone_detail(review, "3", "https://example.com", None, date(2026, 12, 31))
        self.assertIsNotNone(item)
        self.assertIn("구매필요", item["tags"])
        sale = '<meta property="og:title" content="연말 창고대방출 특별할인 : 컴퓨존">'
        self.assertIsNone(crawler.parse_compuzone_detail(sale, "2", "https://example.com", None, None))


class RssTest(unittest.TestCase):
    def test_rss_is_valid_xml_and_pubdate_is_first_seen(self):
        items = [make(first_seen="2026-12-10")]
        data = crawler.build_rss(items, "테스트", "https://example.com/", "설명",
                                 datetime(2026, 12, 18, 10, 0, tzinfo=crawler.KST))
        root = ET.fromstring(data)
        node = root.find("./channel/item")
        self.assertIsNotNone(node)
        self.assertIn("10 Dec 2026", node.findtext("pubDate"))
        self.assertIn("발표일: 2026-12-28", node.findtext("description"))
        self.assertEqual(node.findtext("guid"), "danawa:abc")


class DateExtractTest(unittest.TestCase):
    def test_korean_range_and_announce(self):
        start, end, announce = crawler.extract_event_dates(
            "이벤트 기간 12월 18일부터 12월 24일까지, 당첨자 발표 12월 28일", TODAY)
        self.assertEqual((str(start), str(end), str(announce)),
                         ("2026-12-18", "2026-12-24", "2026-12-28"))

    def test_full_date_deadline_and_announce(self):
        start, end, announce = crawler.extract_event_dates(
            "응모는 2026-12-31까지, 발표일: 2027-01-05", TODAY)
        self.assertIsNone(start)
        self.assertEqual((str(end), str(announce)), ("2026-12-31", "2027-01-05"))

    def test_slash_range_and_announce_after_date(self):
        start, end, announce = crawler.extract_event_dates(
            "12/20~12/27 진행, 12월 30일 발표", TODAY)
        self.assertEqual((str(start), str(end), str(announce)),
                         ("2026-12-20", "2026-12-27", "2026-12-30"))

    def test_no_context_no_dates(self):
        self.assertEqual(crawler.extract_event_dates("경품 이벤트 개최 2026-12-18", TODAY),
                         (None, None, None))

    def test_day_only_patterns(self):
        start, end, _ = crawler.extract_event_dates("영주로서 16~20일 연말 쇼핑 이벤트", TODAY)
        self.assertEqual((str(start), str(end)), ("2026-12-16", "2026-12-20"))
        _, end, _ = crawler.extract_event_dates("칠성몰서 28일까지 크리스마스 경품 행사", TODAY)
        self.assertEqual(str(end), "2026-12-28")

    def test_prize_name_extraction(self):
        self.assertEqual(
            crawler.extract_prize_name("경품: 네이버페이 1만원권 10명 응모기간 12월"),
            "네이버페이 1만원권 10명")
        self.assertEqual(crawler.extract_prize_name("경품 이벤트"), "")


class ColumnTest(unittest.TestCase):
    def test_description_columns_always_visible(self):
        item = make(announce=None, end=None)
        item["start_date"] = None
        item["prize"] = ""
        desc = crawler.item_description(item)
        lines = desc.splitlines()
        self.assertEqual(lines[0], "이벤트명: 테스트 경품 이벤트")
        self.assertEqual(lines[1], "시작일: 미정")
        self.assertEqual(lines[2], "종료일: 미정")
        self.assertEqual(lines[3], "발표일: 미정")
        self.assertEqual(lines[4], "경품명: 미정")
        self.assertTrue(lines[5].startswith("출처: "))

    def test_namespace_elements_and_name_fields(self):
        item = crawler.new_item("google_news", "구글 뉴스(X)", "", "테스트 이벤트",
                                "https://example.com/a", prize="상품권")
        self.assertEqual(item["event_name"], "테스트 이벤트")
        self.assertEqual(item["prize_name"], "상품권")
        item.update({"first_seen": "2026-12-18", "last_seen": "2026-12-18"})
        data = crawler.build_rss([item], "테스트", "https://example.com/", "설명",
                                 datetime(2026, 12, 18, 10, 0, tzinfo=crawler.KST))
        self.assertIn(b"dropradar:eventName", data)
        self.assertIn(b"dropradar:prizeName", data)
        root = ET.fromstring(data)
        ns = {"dropradar": crawler.DROPRADAR_NS}
        node = root.find("./channel/item")
        self.assertEqual(node.findtext("dropradar:eventName", namespaces=ns), "테스트 이벤트")
        self.assertEqual(node.findtext("dropradar:startDate", namespaces=ns), "미정")
        self.assertEqual(node.findtext("dropradar:prizeName", namespaces=ns), "상품권")

    def test_prune_disabled_sources(self):
        existing = {
            "compuzone:1": {**make(guid="compuzone:1"), "source_key": "compuzone"},
            "quasarzone:2": {**make(guid="quasarzone:2"), "source_key": "quasarzone"},
            "danawa:3": make(guid="danawa:3"),
        }
        config = {"sources": {"compuzone": {"enabled": False},
                              "quasarzone": {"enabled": False},
                              "danawa": {"enabled": True}}}
        kept = crawler.prune_disabled_sources(existing, config)
        self.assertEqual(list(kept), ["danawa:3"])


if __name__ == "__main__":
    unittest.main()

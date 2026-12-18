#!/usr/bin/env python3
"""중복 제거, 발표일+14일 제거 규칙, 파서 단위 테스트.

실행: python3 -m unittest discover -s tests -v
"""

import json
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
        dup["source_key"] = "quasarzone"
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

    def test_excludes_cancelled_event(self):
        self.assertTrue(crawler.is_excluded("’치이카와 이벤트’ 눈물의 중단"))

    def test_prize_potential_requires_signal_or_product(self):
        # 강한 경품 신호가 있으면 통과
        self.assertTrue(crawler.has_prize_potential("연말 경품 추첨 이벤트"))
        self.assertTrue(crawler.has_prize_potential("댓글 달면 추첨으로 드립니다"))
        # 상품 후보어가 있으면 통과
        self.assertTrue(crawler.has_prize_potential("bhc, 매일 쿠폰 증정"))
        self.assertTrue(crawler.has_prize_potential("신규 패널 모집", "온누리상품권 지급"))
        # 이미 상품명이 있으면 통과
        self.assertTrue(crawler.has_prize_potential("감사 이벤트", prize="네이버페이"))
        # 일반 행사 문구만 있으면 통과하지 못한다
        self.assertFalse(crawler.has_prize_potential("CGV, 창립 30주년 감사 이벤트"))
        self.assertFalse(crawler.has_prize_potential("롯데호텔 제주 특별 이벤트"))
        self.assertFalse(crawler.has_prize_potential("개점 19주년 기념 행사 개최"))

    def test_no_prize_hidden_after_analysis_only(self):
        item = make(title="CGV 댓글 남기면 경품 추첨 이벤트")
        item.update({"source_key": "google_news", "prize": "", "prize_name": "",
                     "description": ""})
        # 분석 전에는 피드에 남겨 의미분석 기회를 준다(앱에서는 숨긴다).
        self.assertFalse(crawler.is_hidden_no_prize_item(item))
        self.assertTrue(crawler.in_feed(item, TODAY))
        # 분석 후에도 실제 상품명이 비면 숨긴다.
        item["semantic_hash"] = "abc"
        self.assertTrue(crawler.is_hidden_no_prize_item(item))
        self.assertFalse(crawler.in_feed(item, TODAY))
        # 상품명이 채워지면 다시 보인다.
        item["prize_name"] = "영화 관람권"
        self.assertFalse(crawler.is_hidden_no_prize_item(item))
        self.assertTrue(crawler.in_feed(item, TODAY))

    def test_no_prize_filter_applies_to_danawa_and_strong_signal(self):
        # 다나와/강한 경품 신호여도 실제 상품명이 없으면 분석 후 숨긴다.
        danawa = make(title="MSI 케이스 체험단")
        danawa.update({"prize": "", "prize_name": "", "semantic_hash": "abc"})
        self.assertTrue(crawler.is_hidden_no_prize_item(danawa))
        self.assertFalse(crawler.in_feed(danawa, TODAY))
        strong = make(title="충주의료원, 지역주민 30명에 경품")
        strong.update({"source_key": "google_news", "prize": "", "prize_name": "",
                       "description": "", "semantic_checked_at": "2026-12-18"})
        self.assertTrue(crawler.is_hidden_no_prize_item(strong))
        self.assertFalse(crawler.in_feed(strong, TODAY))

    def test_placeholder_prize_name_is_not_actual_prize(self):
        for placeholder in ("추적중", "직접 확인 필요", "미정", "  "):
            item = make()
            item.update({"prize": placeholder, "prize_name": placeholder,
                         "link_checked_at": "2026-12-18"})
            self.assertFalse(crawler.has_actual_prize(item))
            self.assertTrue(crawler.is_hidden_no_prize_item(item))


    def test_judge_is_event_article_vs_entry(self):
        # 경품 키워드만 있는 단순 기사는 이벤트가 아니다
        for title in ("컬러풀, 초경량 AI 노트북 출시",
                      "사람 모으려 경품 걸었더니 봇이 몰려왔다… 기업들 비상",
                      "㈜한국파크골프, 런치쇼에 파크골프채 경품 협찬",
                      "겨울 경품 이벤트 진행 중"):
            item = make(title=title)
            item.update({"source_key": "google_news", "description": "",
                         "start_date": None, "end_date": None,
                         "announce_date": None})
            is_event, _ = crawler.judge_is_event(item, model_is_event=True)
            self.assertFalse(is_event, title)
        # 응모 방법이 있으면 실제 이벤트다
        for title in ("bhc, 크리스마스까지 매일 쿠폰 증정…앱 출석 이벤트 진행",
                      "조텍 그래픽카드 구매 후기 남기면 메신저백 선착순 증정",
                      "네이버페이 경품 응모, 당첨 발표는 1월 5일"):
            item = make(title=title)
            item.update({"source_key": "google_news", "description": ""})
            is_event, signals = crawler.judge_is_event(item)
            self.assertTrue(is_event, title)
            self.assertIn("entry_method", signals)
        # 구조화된 이벤트 게시판(다나와)은 그대로 인정한다
        # (체험단/체험형은 소스와 관계없이 제외한다)
        danawa = make(title="MSI 케이스 룰렛 이벤트")
        is_event, signals = crawler.judge_is_event(danawa, model_is_event=False)
        self.assertTrue(is_event)
        self.assertEqual(signals, ["structured_source"])

    def test_non_event_hidden_from_feed_but_archived(self):
        item = make(title="신제품 노트북 출시 경품 협찬")
        item.update({"source_key": "google_news", "prize_name": "노트북",
                     "prize": "노트북", "is_event": False})
        self.assertTrue(crawler.is_hidden_non_event_item(item))
        self.assertFalse(crawler.in_feed(item, TODAY))
        # 판정 전이라도 규칙 판정을 통과하지 못하면 숨긴다
        item["is_event"] = None
        self.assertTrue(crawler.is_hidden_non_event_item(item))
        self.assertFalse(crawler.in_feed(item, TODAY))
        # 응모 방법이 있는 판정 전 항목은 보인다
        item["title"] = "댓글 남기면 경품 추첨 이벤트"
        item["event_name"] = item["title"]
        self.assertFalse(crawler.is_hidden_non_event_item(item))
        self.assertTrue(crawler.in_feed(item, TODAY))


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

    def test_rss_channel_image(self):
        data = crawler.build_rss(
            [make()], "DropRadar", "https://devtoxa.github.io/drop_radar/", "설명",
            datetime(2026, 12, 18, 10, 0, tzinfo=crawler.KST),
            image_url="https://devtoxa.github.io/drop_radar/icon.svg",
            image_link="https://devtoxa.github.io/drop_radar/")
        image = ET.fromstring(data).find("./channel/image")
        self.assertIsNotNone(image)
        self.assertEqual(image.findtext("url"),
                         "https://devtoxa.github.io/drop_radar/icon.svg")
        self.assertEqual(image.findtext("title"), "DropRadar")
        self.assertEqual(image.findtext("link"),
                         "https://devtoxa.github.io/drop_radar/")

    def test_rss_merged_guids_element(self):
        # 앱이 동일 이벤트 즐겨찾기를 그룹으로 적용할 수 있게
        # 병합된 guid를 dropradar:mergedGuids에 쉼표로 나눠 싣는다.
        item = make()
        item["merged_guids"] = ["google_news:dup2", "google_news:dup1",
                                "google_news:dup1", item["guid"]]
        data = crawler.build_rss([item], "테스트", "https://example.com/", "설명",
                                 datetime(2026, 12, 18, 10, 0, tzinfo=crawler.KST))
        self.assertIn(b"dropradar:mergedGuids", data)
        ns = {"dropradar": crawler.DROPRADAR_NS}
        node = ET.fromstring(data).find("./channel/item")
        self.assertEqual(
            node.findtext("dropradar:mergedGuids", namespaces=ns),
            "google_news:dup1, google_news:dup2")
        # 병합 이력이 없어도 요소 자체는 빈 값으로 실린다.
        data = crawler.build_rss([make()], "테스트", "https://example.com/", "설명",
                                 datetime(2026, 12, 18, 10, 0, tzinfo=crawler.KST))
        node = ET.fromstring(data).find("./channel/item")
        element = node.find("dropradar:mergedGuids", namespaces=ns)
        self.assertIsNotNone(element)
        self.assertFalse(element.text)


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
        self.assertEqual(lines[1], "시작일: 추적중")
        self.assertEqual(lines[2], "종료일: 추적중")
        self.assertEqual(lines[3], "발표일: 추적중")
        self.assertEqual(lines[4], "경품명: 추적중")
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
        self.assertEqual(node.findtext("dropradar:startDate", namespaces=ns), "추적중")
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


def make_google(title, guid, end=None, announce=None, prize="",
                first_seen="2026-12-18"):
    return {
        "guid": guid, "title": title, "event_name": title,
        "url": f"https://example.com/{guid}", "source": "구글 뉴스(X)",
        "source_key": "google_news", "start_date": None, "end_date": end,
        "announce_date": announce, "prize": prize, "prize_name": prize,
        "category": "etc", "tags": [], "merged_guids": [],
        "first_seen": first_seen, "last_seen": first_seen, "updated_at": first_seen,
    }


LOTTE_TITLES = [
    "롯데칠성음료, 칠성몰서 28일까지 크리스마스 경품 행사",
    "롯데칠성, 직영몰서 '산타의 선물' 경품 행사…이달 28일까지",
    "롯데칠성음료, 칠성몰서 ‘산타의 선물’ 경품 이벤트 제공",
    "[뉴스워커_롯데칠성음료] 1만5000원 이상 구매하면 경품 100% 당첨…칠성몰 크리스마스 이벤트",
    "\"산타의 편지 열고 선물 받자\" 롯데칠성, 칠성몰서 연말 이벤트",
    "편지 고르면 경품…롯데칠성, 칠성몰 크리스마스 행사",
]


class DedupeTest(unittest.TestCase):
    def test_lotte_title_variants_merge_into_one(self):
        items = [make_google(t, f"google_news:{i}",
                             end="2026-12-28" if i < 2 else None,
                             first_seen=f"2026-12-{10 + i}")
                 for i, t in enumerate(LOTTE_TITLES)]
        deduped, groups = crawler.dedupe_items(items)
        self.assertEqual(len(deduped), 1)
        self.assertEqual(len(groups), 1)
        rep = deduped[0]
        self.assertEqual(rep["end_date"], "2026-12-28")       # 빈 필드 보완
        self.assertEqual(rep["first_seen"], "2026-12-10")     # 가장 이른 first_seen
        self.assertEqual(len(rep["merged_guids"]), len(LOTTE_TITLES) - 1)

    def test_different_end_dates_do_not_merge(self):
        a = make_google("롯데칠성음료, 칠성몰서 크리스마스 경품 행사", "google_news:a",
                        end="2026-12-28")
        b = make_google("롯데칠성음료, 칠성몰서 크리스마스 경품 행사", "google_news:b",
                        end="2027-01-15")
        self.assertFalse(crawler.is_duplicate(a, b))
        deduped, _ = crawler.dedupe_items([a, b])
        self.assertEqual(len(deduped), 2)

    def test_danawa_different_ids_do_not_merge(self):
        a = make(title="DEEPCOOL AG620 G2 (블랙) 제품찾기 이벤트!", guid="danawa:ag620")
        b = make(title="DEEPCOOL AG400 G2 (블랙) 제품찾기 이벤트!", guid="danawa:ag400")
        self.assertFalse(crawler.is_duplicate(a, b))

    def test_different_rounds_do_not_merge(self):
        a = make_google("[12월 2번째 주] 공공기관 경품 이벤트", "google_news:w2")
        b = make_google("[12월 3번째 주] 공공기관 경품 이벤트", "google_news:w3")
        self.assertFalse(crawler.is_duplicate(a, b))

    def test_similar_but_different_events_do_not_merge(self):
        pairs = [
            ("가평군 고향사랑 기부 이벤트…네이버페이·피자 선물로 쏜다",
             "진안군, 고향사랑기부제 연말 특별 이벤트 진행"),
            ("롯데호텔 제주 크리스마스·연말연시 특별 이벤트",
             "제주신화월드, 연말 관광객 맞이…크리스마스 공연·쇼핑·경품 행사 다채"),
            ("아에르웍스, 연말 이벤트 ‘산타페스타’...경품 7종 선물",
             "롯데칠성음료, '산타의 선물' 경품 행사"),
            ("bhc, 크리스마스까지 매일 쿠폰 증정…앱 출석 이벤트 진행",
             "bhc, ‘2026 연말 감사제’→타코벨, ‘렛 잇 드립’ 경품 행사 진행"),
        ]
        for i, (title_a, title_b) in enumerate(pairs):
            a = make_google(title_a, f"google_news:x{i}")
            b = make_google(title_b, f"google_news:y{i}")
            self.assertFalse(crawler.is_duplicate(a, b), f"{title_a} <> {title_b}")

    def test_merge_fills_fields_and_keeps_earliest_first_seen(self):
        sparse = make_google("신라면세점, 연말 고객 행사…2026명 경품 추첨·순금 증정",
                             "google_news:sparse", first_seen="2026-12-10")
        rich = make_google("신라면세점, 1월 10일까지 ‘신라는 세일’…고객 2026명에 경품 증정",
                           "google_news:rich", end="2027-01-10", prize="순금",
                           first_seen="2026-12-15")
        deduped, _ = crawler.dedupe_items([sparse, rich])
        self.assertEqual(len(deduped), 1)
        rep = deduped[0]
        self.assertEqual(rep["guid"], "google_news:rich")  # 더 채워진 항목이 대표
        self.assertEqual(rep["first_seen"], "2026-12-10")
        self.assertEqual(rep["end_date"], "2027-01-10")
        self.assertIn("google_news:sparse", rep["merged_guids"])

    def test_same_link_different_titles_merge(self):
        a = make_google("영주시, 원도심 쇼핑 행사 경품 안내", "google_news:a")
        b = make_google("쇼핑하면 선물이 쏟아진다 연말 이벤트", "google_news:b")
        a["url"] = "https://www.example.com/event/1?utm_source=news"
        b["url"] = "https://example.com/event/1/"
        self.assertTrue(crawler.is_duplicate(a, b))
        deduped, _ = crawler.dedupe_items([a, b])
        self.assertEqual(len(deduped), 1)

    def test_same_prize_end_and_brand_merge(self):
        # 의미분석으로 상품명·마감일이 채워진 뒤 드러나는 중복
        a = make_google("신라면세점, 연말 감사 세일 경품 증정", "google_news:a",
                        end="2027-01-10", prize="순금 1돈")
        b = make_google("신라免, 세일 행사 진행 상품권 등 경품", "google_news:b",
                        end="2027-01-10", prize="순금 1돈 3 명")
        self.assertTrue(crawler.is_duplicate(a, b))

    def test_same_prize_end_different_brand_do_not_merge(self):
        a = make_google("가평군 고향사랑 기부 이벤트", "google_news:a",
                        end="2026-12-31", prize="네이버페이 포인트 1만원권")
        b = make_google("진안군 지정기부 경품 이벤트", "google_news:b",
                        end="2026-12-31", prize="네이버페이 포인트 1만원권")
        self.assertFalse(crawler.is_duplicate(a, b))

    def test_write_outputs_merges_existing_duplicates(self):
        import tempfile
        from datetime import datetime
        from pathlib import Path
        a = make_google("영주시, 원도심서 쇼핑 행사…온누리상품권 환급 경품",
                        "google_news:a", end="2026-12-20")
        b = make_google("쇼핑하면 선물이 쏟아진다…영주 원도심 연말 이벤트 시작",
                        "google_news:b")
        a["is_event"] = b["is_event"] = True
        a["description"] = b["description"] = "구매 고객 대상 경품 응모"
        with tempfile.TemporaryDirectory() as tmp:
            docs = Path(tmp)
            feed = crawler.write_outputs(
                [a, b], {"base_url": "https://example.com/"},
                datetime(2026, 12, 18, tzinfo=crawler.KST), docs)
            archive = json.loads((docs / "data.json").read_text(encoding="utf-8"))
        self.assertEqual(archive["count"], 1)
        self.assertEqual(len(feed), 1)


class MergeArchivesTest(unittest.TestCase):
    """rebase 충돌 시 아카이브 병합: 병합/분석 결과가 서로 사라지지 않는다."""

    def test_absorbed_duplicate_does_not_resurrect(self):
        # 한쪽(병합 완료): rep가 dup를 흡수. 다른 쪽(의미분석): dup가
        # 아직 살아 있고 rep에 상품명·판정이 채워져 있다.
        rep = make_google("영주시, 원도심서 쇼핑 행사…온누리상품권 환급 경품",
                          "google_news:rep", end="2026-12-20")
        rep["merged_guids"] = ["google_news:dup"]
        dup = make_google("쇼핑하면 선물이 쏟아진다…영주 원도심 연말 이벤트",
                          "google_news:dup", prize="온누리상품권")
        enriched_rep = dict(rep, merged_guids=[], prize="온누리상품권",
                            prize_name="온누리상품권", is_event=True,
                            search_tags=["온누리상품권"])
        merged = crawler.merge_archive_items([rep], [enriched_rep, dup])
        self.assertEqual([i["guid"] for i in merged], ["google_news:rep"])
        item = merged[0]
        self.assertIn("google_news:dup", item["merged_guids"])
        self.assertEqual(item["prize_name"], "온누리상품권")
        self.assertIs(item["is_event"], True)
        self.assertEqual(item["search_tags"], ["온누리상품권"])

    def test_same_guid_verdict_and_fields_merge(self):
        judged = make_google("경품 키워드만 있는 기사", "google_news:x",
                             prize="상품권")
        judged.update({"is_event": False, "search_tags": ["상품권"]})
        plain = make_google("경품 키워드만 있는 기사", "google_news:x")
        merged = crawler.merge_archive_items([plain], [judged])
        self.assertEqual(len(merged), 1)
        self.assertIs(merged[0]["is_event"], False)
        # 비이벤트 판정은 피드에서 숨겨진다(앱도 isEvent=false를 숨긴다).
        self.assertFalse(crawler.in_feed(merged[0], TODAY))

    def test_union_keeps_items_from_both_sides(self):
        a = make_google("이벤트 A 경품 응모", "google_news:a")
        b = make_google("이벤트 B 경품 응모", "google_news:b")
        merged = crawler.merge_archive_items([a], [b])
        self.assertEqual({i["guid"] for i in merged},
                         {"google_news:a", "google_news:b"})


class InPlaceUpdateTest(unittest.TestCase):
    def test_duplicate_collection_updates_existing_in_place(self):
        existing = {"google_news:rep": make_google(
            "롯데칠성음료, 칠성몰서 크리스마스 경품 행사", "google_news:rep",
            first_seen="2026-12-10")}
        collected = [make_google(
            "롯데칠성음료, 칠성몰서 크리스마스 맞이 ‘산타의 선물’ 이벤트…28일까지",
            "google_news:new", end="2026-12-28")]
        for item in collected:
            item.pop("first_seen"); item.pop("last_seen"); item.pop("updated_at")
        merged = crawler.merge_items(existing, collected, TODAY)
        self.assertEqual(len(merged), 1)  # 새 항목이 쌓이지 않는다
        rep = merged["google_news:rep"]
        self.assertEqual(rep["first_seen"], "2026-12-10")   # pubDate 고정
        self.assertEqual(rep["end_date"], "2026-12-28")     # 내용 수정
        self.assertEqual(rep["last_seen"], "2026-12-18")
        self.assertEqual(rep["updated_at"], "2026-12-18")   # 내용이 바뀌어 갱신
        self.assertIn("google_news:new", rep["merged_guids"])

        # 같은 기사가 다시 수집돼도 alias로 기존 항목에 붙고, 내용 변화가
        # 없으면 updated_at은 그대로다.
        again = [dict(collected[0])]
        merged2 = crawler.merge_items(merged, again, date(2026, 12, 19))
        self.assertEqual(len(merged2), 1)
        rep2 = merged2["google_news:rep"]
        self.assertEqual(rep2["first_seen"], "2026-12-10")
        self.assertEqual(rep2["last_seen"], "2026-12-19")
        self.assertEqual(rep2["updated_at"], "2026-12-18")

    def test_same_guid_title_change_updates_in_place(self):
        existing = {"danawa:abc": make(title="옛 제목 룰렛!", first_seen="2026-12-10")}
        collected = [{k: v for k, v in make(title="새 제목 룰렛!").items()
                      if k not in ("first_seen", "last_seen")}]
        merged = crawler.merge_items(existing, collected, TODAY)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged["danawa:abc"]["title"], "새 제목 룰렛!")
        self.assertEqual(merged["danawa:abc"]["first_seen"], "2026-12-10")
        self.assertEqual(merged["danawa:abc"]["updated_at"], "2026-12-18")

    def test_atom_updated_in_rss_and_pubdate_fixed(self):
        item = make(first_seen="2026-12-10")
        item["updated_at"] = "2026-12-18"
        data = crawler.build_rss([item], "테스트", "https://example.com/", "설명",
                                 datetime(2026, 12, 18, 10, 0, tzinfo=crawler.KST))
        self.assertIn(b"atom:updated", data)
        root = ET.fromstring(data)
        node = root.find("./channel/item")
        self.assertIn("10 Dec 2026", node.findtext("pubDate"))
        updated = node.findtext("atom:updated", namespaces={"atom": crawler.ATOM_NS})
        self.assertTrue(updated.startswith("2026-12-18"))

    def test_alias_title_matches_even_if_representative_differs(self):
        rep = make_google("롯데칠성, 직영몰서 '산타의 선물' 경품 행사…이달 28일까지",
                          "google_news:rep", end="2026-12-28", first_seen="2026-12-10")
        rep["merged_titles"] = ["롯데칠성음료, 칠성몰서 크리스마스 경품 행사"]
        rep["merged_guids"] = ["google_news:old"]
        collected = [make_google("롯데칠성음료, 칠성몰서 크리스마스 경품 행사",
                                 "google_news:brand-new", end="2026-12-28")]
        for item in collected:
            item.pop("first_seen"); item.pop("last_seen"); item.pop("updated_at")
        merged = crawler.merge_items({"google_news:rep": rep}, collected, TODAY)
        self.assertEqual(len(merged), 1)
        self.assertIn("google_news:brand-new", merged["google_news:rep"]["merged_guids"])


class ContentTest(unittest.TestCase):
    """수집 내용(description/content) 저장·병합 테스트."""

    def test_new_item_stores_description_and_content_within_limit(self):
        item = crawler.new_item(
            "google_news", "구글 뉴스(X)", "", "테스트 경품 이벤트",
            "https://example.com/a", description="설" * 500,
            content="내" * 900)
        self.assertLessEqual(len(item["description"]),
                             crawler.DESCRIPTION_MAX_CHARS)
        self.assertLessEqual(len(item["description"]) + len(item["content"]),
                             crawler.CONTENT_MAX_CHARS)

    def test_content_excerpt_keeps_keyword_windows_only(self):
        filler = "관련 없는 문장입니다. " * 60
        text = (filler + "응모 기간은 2026년 12월 18일부터 12월 28일까지이며 "
                "경품은 네이버페이 1만원권입니다. 당첨자 발표는 12월 30일입니다. "
                + filler)
        excerpt = crawler.content_excerpt(text)
        self.assertIn("네이버페이 1만원권", excerpt)
        self.assertIn("12월 30일", excerpt)
        self.assertLess(len(excerpt), len(text) // 2)
        self.assertLessEqual(len(excerpt), crawler.CONTENT_MAX_CHARS)
        self.assertEqual(crawler.content_excerpt("아무 신호도 없는 글"), "")

    def test_ensure_item_fields_defaults_description_content(self):
        item = crawler.ensure_item_fields(make())
        self.assertEqual(item["description"], "")
        self.assertEqual(item["content"], "")

    def test_merge_group_unions_content(self):
        a = make_google("롯데칠성, 칠성몰서 크리스마스 경품 행사", "google_news:a",
                        end="2026-12-28")
        a["description"] = "칠성몰 크리스마스 행사 설명"
        a["content"] = "응모 기간 12월 28일까지"
        b = make_google("롯데칠성음료, 칠성몰서 크리스마스 경품 행사", "google_news:b",
                        end="2026-12-28")
        b["content"] = "경품은 네이버페이 1만원권 … 응모 기간 12월 28일까지"
        deduped, _ = crawler.dedupe_items([a, b])
        self.assertEqual(len(deduped), 1)
        rep = deduped[0]
        self.assertIn("칠성몰 크리스마스 행사 설명", rep["description"])
        self.assertIn("네이버페이 1만원권", rep["content"])
        self.assertIn("12월 28일까지", rep["content"])
        self.assertLessEqual(len(rep["description"]) + len(rep["content"]),
                             crawler.CONTENT_MAX_CHARS)

    def test_update_in_place_adds_content_without_losing_existing(self):
        existing = {"danawa:abc": {**make(first_seen="2026-12-10"),
                                   "description": "기존 설명",
                                   "content": "기존 발췌 응모 기간"}}
        collected = [{k: v for k, v in make().items()
                      if k not in ("first_seen", "last_seen")}]
        collected[0]["description"] = "새 설명"
        collected[0]["content"] = "새 발췌 경품 네이버페이"
        merged = crawler.merge_items(existing, collected, TODAY)
        item = merged["danawa:abc"]
        self.assertIn("기존 설명", item["description"])
        self.assertIn("새 설명", item["description"])
        self.assertIn("기존 발췌", item["content"])
        self.assertIn("새 발췌", item["content"])

    def test_google_news_stores_description_and_article_excerpt(self):
        rss = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
<item><title>테스트 경품 이벤트 응모 - 테스트뉴스</title>
<link>https://example.com/article</link>
<source>테스트뉴스</source>
<description>테스트 경품 이벤트 응모 안내입니다.</description></item>
</channel></rss>"""
        article = ("<html><body><p>" + "본문 앞부분입니다. " * 30 +
                   "응모 기간은 12월 18일부터 12월 28일까지, 경품은 "
                   "네이버페이 1만원권이며 당첨자 발표는 12월 30일입니다." +
                   " 뒷부분입니다." * 30 + "</p></body></html>")
        original_fetch = crawler.fetch
        crawler.fetch = lambda url, **kw: rss if "news.google.com" in url else article
        try:
            items = crawler.collect_google_news(
                {"queries": ["경품 이벤트"], "delay": 0, "fetch_original": True,
                 "max_original_fetches": 5, "original_delay": 0},
                {}, TODAY)
        finally:
            crawler.fetch = original_fetch
        self.assertEqual(len(items), 1)
        self.assertIn("응모 안내", items[0]["description"])
        self.assertIn("네이버페이 1만원권", items[0]["content"])
        self.assertLessEqual(
            len(items[0]["description"]) + len(items[0]["content"]),
            crawler.CONTENT_MAX_CHARS)

    def test_danawa_stores_detail_excerpt(self):
        list_html = """<table><tr><td>진행중</td><td>주최</td><td>이벤트</td>
<td>테스트 경품 이벤트</td><td>2026-12-18 ~ 2026-12-28</td>
<td>2026-12-30</td><td><a href="/event/123">보기</a></td></tr></table>"""
        detail_html = ("<html><body>ㆍ 경품 네이버페이 1만원권 ㆍ 응모기간 "
                       "2026-12-18 ~ 2026-12-28 당첨자발표일 2026-12-30</body></html>")
        original_fetch = crawler.fetch
        crawler.fetch = lambda url, **kw: list_html if "lists" in url else detail_html
        try:
            items = crawler.collect_danawa(
                {"max_pages": 1, "delay": 0}, {}, TODAY)
        finally:
            crawler.fetch = original_fetch
        self.assertEqual(len(items), 1)
        self.assertIn("네이버페이", items[0]["prize"])
        self.assertIn("네이버페이 1만원권", items[0]["content"])


if __name__ == "__main__":
    unittest.main()


class RobotsTest(unittest.TestCase):
    def setUp(self):
        crawler._robots_cache.clear()
        self._orig = crawler._fetch_robots_text

    def tearDown(self):
        crawler._robots_cache.clear()
        crawler._fetch_robots_text = self._orig

    def test_disallow_path_blocked_allow_path_ok(self):
        crawler._fetch_robots_text = lambda url, timeout=10: (
            200, "User-agent: *\nDisallow: /private/\nAllow: /\n")
        self.assertFalse(crawler.robots_allows("https://example.com/private/x"))
        self.assertTrue(crawler.robots_allows("https://example.com/event/x"))

    def test_our_ua_rule_takes_precedence(self):
        crawler._fetch_robots_text = lambda url, timeout=10: (
            200, "User-agent: *\nDisallow: /\n\n"
                 "User-agent: DropRadar\nAllow: /event/\nDisallow: /\n")
        self.assertTrue(crawler.robots_allows("https://example.com/event/x"))
        self.assertFalse(crawler.robots_allows("https://example.com/other"))

    def test_missing_robots_allows_and_unreadable_blocks(self):
        crawler._fetch_robots_text = lambda url, timeout=10: (404, "")
        self.assertTrue(crawler.robots_allows("https://example.com/event/x"))
        crawler._robots_cache.clear()
        def boom(url, timeout=10):
            raise OSError("network down")
        crawler._fetch_robots_text = boom
        # 못 읽으면 보수적으로 금지
        self.assertFalse(crawler.robots_allows("https://example.com/event/x"))
        crawler._robots_cache.clear()
        crawler._fetch_robots_text = lambda url, timeout=10: (403, "")
        self.assertFalse(crawler.robots_allows("https://example.com/event/x"))

    def test_fetch_raises_without_request_when_disallowed(self):
        crawler._fetch_robots_text = lambda url, timeout=10: (
            200, "User-agent: *\nDisallow: /\n")
        with self.assertRaises(crawler.RobotsDisallowedError):
            crawler.fetch("https://example.com/event/x", delay=0)

    def test_google_news_rss_feed_exempt_but_article_link_not(self):
        # news.google.com robots가 전체 Disallow여도 검색 RSS 피드
        # 경로는 읽으라고 공개된 피드라 예외로 허용한다.
        crawler._fetch_robots_text = lambda url, timeout=10: (
            200, "User-agent: *\nDisallow: /\n")
        feed = ("https://news.google.com/rss/search?q=%EA%B2%BD%ED%92%88"
                "&hl=ko&gl=KR&ceid=KR:ko")
        self.assertTrue(crawler.is_google_news_rss_feed(feed))
        self.assertTrue(crawler.robots_allows(feed))
        # 기사 원본 링크와 다른 경로는 예외가 아니라 robots를 따른다.
        article = "https://news.google.com/rss/articles/ABC123"
        self.assertFalse(crawler.is_google_news_rss_feed(article))
        self.assertFalse(crawler.robots_allows(article))
        self.assertFalse(crawler.robots_allows(
            "https://news.google.com/search?q=x"))
        self.assertFalse(crawler.is_google_news_rss_feed(
            "http://news.google.com/rss/search?q=x"))
        self.assertFalse(crawler.is_google_news_rss_feed(
            "https://example.com/rss/search?q=x"))

    def test_status_and_display_split(self):
        tracking = make(announce=None, end=None)
        tracking.update({"start_date": None, "prize": "", "prize_name": ""})
        self.assertEqual(crawler.item_status(tracking), "tracking")
        self.assertIn("경품명: 추적중", crawler.item_description(tracking))
        blocked = dict(tracking, robots_blocked=True)
        self.assertEqual(crawler.item_status(blocked), "robots_blocked")
        self.assertIn("경품명: 직접 확인 필요", crawler.item_description(blocked))
        complete = make()
        self.assertEqual(crawler.item_status(complete), "complete")
        # RSS에 robotsBlocked/status가 실린다
        blocked.update({"first_seen": "2026-12-18", "last_seen": "2026-12-18"})
        data = crawler.build_rss(
            [crawler.ensure_item_fields(blocked)], "테스트",
            "https://example.com/", "설명",
            datetime(2026, 12, 18, 10, 0, tzinfo=crawler.KST))
        root = ET.fromstring(data)
        ns = {"dropradar": crawler.DROPRADAR_NS}
        node = root.find("./channel/item")
        self.assertEqual(node.findtext("dropradar:robotsBlocked", namespaces=ns), "true")
        self.assertEqual(node.findtext("dropradar:status", namespaces=ns), "robots_blocked")
        self.assertEqual(node.findtext("dropradar:prizeName", namespaces=ns), "직접 확인 필요")

    def test_unverified_label_after_semantic_judgement(self):
        # 레이블 확정: ! = 직접 확인 필요(robots), ? = 미확인(근거 약함)
        weak = make(title="경품 증정 행사 안내", guid="google_news:x",
                    end=None, announce=None, source="구글 뉴스")
        weak.update({"source_key": "google_news", "start_date": None,
                     "prize": "", "prize_name": "", "is_event": True,
                     "event_signals": ["entry_period"],
                     "description": "경품 증정 행사를 연다고 밝혔다."})
        self.assertTrue(crawler.is_unverified_item(weak))
        self.assertEqual(crawler.item_status(weak), "unverified")
        self.assertIn("상태: ? 미확인", crawler.item_description(weak))
        # robots 차단이면 미확인보다 ! 직접 확인 필요가 우선한다.
        blocked = dict(weak, robots_blocked=True)
        self.assertEqual(crawler.item_status(blocked), "robots_blocked")
        self.assertFalse(crawler.is_unverified_item(blocked))
        # 의미분석 전(is_event 없음)이면 미확인으로 보지 않는다.
        self.assertFalse(crawler.is_unverified_item(dict(weak, is_event=None)))
        # 응모 방법·기간·경품 근거가 충분하면 미확인이 아니다.
        strong = dict(weak, end_date="2026-12-31", prize_name="치킨 쿠폰",
                      description="홈페이지에서 응모하세요. 응모 기간은 12월 31일까지.")
        self.assertFalse(crawler.is_unverified_item(strong))
        # RSS에 unverified/status가 실린다.
        data = crawler.build_rss(
            [crawler.ensure_item_fields(weak)], "테스트",
            "https://example.com/", "설명",
            datetime(2026, 12, 18, 10, 0, tzinfo=crawler.KST))
        node = ET.fromstring(data).find("./channel/item")
        ns = {"dropradar": crawler.DROPRADAR_NS}
        self.assertEqual(node.findtext("dropradar:status", namespaces=ns), "unverified")
        self.assertEqual(node.findtext("dropradar:unverified", namespaces=ns), "true")


class PrizeCategoryTest(unittest.TestCase):
    def test_danawa_giftcard_prize_stays_pc_it(self):
        # 다나와 룰렛 경품이 맘스터치/CU 상품권이어도 PC 제품 이벤트다.
        self.assertEqual(crawler.classify(
            "ASUS TUF Gaming B850M-PLUS WIFI7 STCOM 룰렛!",
            "맘스터치 상품권 2만원권 5 명", "pc-it"), "pc-it")
        self.assertEqual(crawler.classify(
            "잘만 MegaMax II 700W 룰렛!",
            "CU 모바일 상품권 1만원권 10 명", "pc-it"), "pc-it")

    def test_bad_prize_names_cleared(self):
        for bad in ("퀴즈", "새해 응원 댓글"):
            item = crawler.ensure_item_fields(
                {"guid": "x:1", "title": "t", "prize_name": bad, "prize": bad})
            self.assertEqual(item["prize_name"], "")
        item = crawler.ensure_item_fields(
            {"guid": "x:2", "title": "t", "prize_name": "맘스터치 상품권"})
        self.assertEqual(item["prize_name"], "맘스터치 상품권")


class BingNewsBotTest(unittest.TestCase):
    def test_bing_original_url_extracted(self):
        link = ("http://www.bing.com/news/apiclick.aspx?ref=FexRss"
                 "&url=https%3a%2f%2fwww.example.co.kr%2fnews%2f1&c=1")
        self.assertEqual(crawler._bing_original_url(link),
                         "https://www.example.co.kr/news/1")
        self.assertEqual(crawler._bing_original_url("https://example.com/a"),
                         "https://example.com/a")

    def test_bing_collector_registered_and_robots_checked(self):
        self.assertIn("bing_news", crawler.COLLECTORS)
        # 빙 뉴스 피드도 구글 뉴스 예외가 아니라 robots 검사를 거친다.
        self.assertFalse(crawler.is_google_news_rss_feed(
            "https://www.bing.com/news/search?q=x&format=rss"))

    def test_bot_on_off_and_admin_settings(self):
        config = {"bot": {"enabled": True},
                  "sources": {"bing_news": {"enabled": True},
                              "danawa": {"enabled": True}}}
        self.assertTrue(crawler.bot_enabled(config))
        off = crawler.apply_bot_settings(
            config, {"bot_enabled": False, "source_bing_news_enabled": False})
        self.assertFalse(crawler.bot_enabled(off))
        self.assertFalse(off["sources"]["bing_news"]["enabled"])
        self.assertTrue(off["sources"]["danawa"]["enabled"])
        self.assertTrue(config["sources"]["bing_news"]["enabled"])  # 원본 유지


class DomesticOnlyTest(unittest.TestCase):
    def test_foreign_translated_news_filtered(self):
        self.assertTrue(crawler.is_foreign_news(
            "Vietnam.vn", "냉동식품 10만 VND 이상 구매 시 경품 추첨"))
        self.assertTrue(crawler.is_foreign_news(
            "토론토 중앙일보", "항공권 경품 이벤트"))
        self.assertTrue(crawler.is_foreign_news(
            "라디오코리아", "GTA 6 무료 증정…캘리포니아 경품 이벤트"))

    def test_domestic_kept(self):
        self.assertFalse(crawler.is_foreign_news(
            "m.thepowernews.co.kr", "국내 경품 이벤트 응모"))
        self.assertFalse(crawler.is_foreign_news(
            "머니투데이", "베트남 여행 항공권 경품 이벤트 응모"))
        self.assertFalse(crawler.is_foreign_item(
            {"source_key": "danawa", "source": "다나와", "title": "룰렛"}))

    def test_blog_pages_filtered(self):
        self.assertTrue(crawler.is_blog_page("Naver Blog"))
        self.assertTrue(crawler.is_blog_page(
            "구글 뉴스(Naver Blog)", "https://news.google.com/rss/articles/x"))
        self.assertTrue(crawler.is_blog_page(
            "", "https://blog.naver.com/someone/123"))
        self.assertTrue(crawler.is_blog_page(
            "", "https://someone.tistory.com/12"))
        self.assertTrue(crawler.is_blog_page("", "https://velog.io/@a/post"))
        self.assertTrue(crawler.is_blog_item(
            {"source_key": "google_news", "source": "구글 뉴스(Naver Blog)",
             "url": "https://news.google.com/rss/articles/x"}))

    def test_trial_events_filtered(self):
        # 체험단/리뷰 체험은 추첨 문구가 함께 있어도 제외한다
        # (추첨으로 체험단을 선정하는 경우와 구분할 수 없고,
        #  체험 후 리뷰·구매 의무가 본체다).
        for title, desc in (
                ("MSI MPG 케이스 체험단", ""),
                ("신제품 체험단 모집, 추첨으로 10명 선정", ""),
                ("화장품 리뷰 체험 신청하세요", ""),
                ("체험 후기 남기면 포인트 지급", ""),
                ("리뷰어 모집 이벤트", ""),
                ("무료 체험 이벤트 진행", ""),
                ("신제품 체험 행사 개최", ""),
                ("케이스 체험", ""),
                ("연말 경품 이벤트", "체험단 모집도 함께 진행한다")):
            self.assertTrue(
                crawler.is_trial_event_text(title, desc), title)
        self.assertTrue(crawler.is_trial_item(
            {"title": "케이스 이벤트", "tags": ["체험단"]}))

    def test_trial_with_prize_draw_kept(self):
        # 체험 행사에 경품 추첨이 함께 있으면 남긴다.
        for title, desc in (
                ("팝업 체험 이벤트, 추첨으로 에어팟 증정", ""),
                ("신제품 체험 행사와 경품 추첨 진행", ""),
                ("크리스마스 빌리지 팝업 운영",
                 "전기차 기술 체험 프로그램, 경품 추첨 등이 마련됐다"),
                ("호텔 연말 경품 행사",
                 "럭키 드로우와 겨울방학 체험 프로그램을 마련했다"),
                ("체험판 게임 경품 응모 이벤트", "")):
            self.assertFalse(
                crawler.is_trial_event_text(title, desc), title)

    def test_trial_hidden_from_feed_and_judged_non_event(self):
        item = make(title="MSI 케이스 체험단")
        self.assertTrue(crawler.is_trial_item(item))
        self.assertFalse(crawler.in_feed(item, TODAY))
        is_event, _ = crawler.judge_is_event(item)
        self.assertFalse(is_event)

    def test_official_blog_and_news_kept(self):
        self.assertFalse(crawler.is_blog_page("삼성전자 공식 블로그"))
        self.assertFalse(crawler.is_blog_page(
            "머니투데이", "https://www.mt.co.kr/news/1"))
        self.assertFalse(crawler.is_blog_page(
            "기업뉴스", "https://example.co.kr/blog/event"))
        self.assertFalse(crawler.is_blog_item(
            {"source_key": "danawa", "source": "다나와",
             "url": "https://event.danawa.com/x"}))

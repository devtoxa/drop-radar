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
        "description": "", "content": "",
        "first_seen": "2026-12-18", "last_seen": "2026-12-18",
        "is_event": True, "event_signals": ["entry_period"],
    }
    item.update(kw)
    if "event_judged_hash" not in kw:
        item["event_judged_hash"] = enrich.semantic_hash(item)
    return item


def fields(accepted):
    """판정 필드를 뺀 추출 필드만 (기존 검증 테스트용)."""
    return {k: v for k, v in accepted.items()
            if k not in ("is_event", "event_signals")}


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
        self.assertEqual(fields(accepted), {
            "start_date": "2026-12-18", "end_date": "2026-12-24",
            "announce_date": "2026-12-28"})

    def test_hallucinated_date_without_evidence_rejected(self):
        item = make("연말 경품 이벤트 진행")
        accepted = enrich.validate_result(
            {"end_date": "2026-12-31"}, item, TODAY)
        self.assertEqual(fields(accepted), {})

    def test_relative_expressions_accepted(self):
        self.assertEqual(
            fields(enrich.validate_result({"end_date": "2026-12-31"}, make("연말까지 경품 응모"), TODAY)),
            {"end_date": "2026-12-31"})
        self.assertEqual(
            fields(enrich.validate_result({"end_date": "2026-12-25"}, make("크리스마스까지 쿠폰 증정"), TODAY)),
            {"end_date": "2026-12-25"})
        self.assertEqual(
            fields(enrich.validate_result({"end_date": "2026-12-31"}, make("이달 말까지 이벤트"), TODAY)),
            {"end_date": "2026-12-31"})

    def test_day_only_range_accepted(self):
        item = make("영주로서 16~20일 연말 쇼핑 이벤트")
        accepted = enrich.validate_result(
            {"start_date": "2026-12-16", "end_date": "2026-12-20"},
            item, TODAY)
        self.assertEqual(len(fields(accepted)), 2)

    def test_out_of_range_and_bad_format_rejected(self):
        item = make("12월 28일까지 경품 행사")
        for bad in ("2020-12-28", "2030-12-28", "2026/12/28", "12월 28일"):
            self.assertEqual(
                fields(enrich.validate_result({"end_date": bad}, item, TODAY)), {},
                bad)

    def test_start_after_end_rejected(self):
        item = make("12월 18일부터 12월 24일까지 경품 행사")
        accepted = enrich.validate_result(
            {"start_date": "2026-12-24", "end_date": "2026-12-18"},
            item, TODAY)
        self.assertEqual(fields(accepted), {})

    def test_existing_value_not_overwritten(self):
        item = make("12월 28일까지 경품 행사", end_date="2026-12-28")
        accepted = enrich.validate_result(
            {"end_date": "2026-12-25"}, item, TODAY)
        self.assertNotIn("end_date", accepted)

    def test_prize_must_exist_in_text(self):
        item = make("네이버페이 1만원권 경품 이벤트")
        self.assertEqual(
            fields(enrich.validate_result({"prize_name": "네이버페이 1만원권"},
                                   item, TODAY)),
            {"prize_name": "네이버페이 1만원권"})
        self.assertEqual(
            fields(enrich.validate_result({"prize_name": "아이폰 17"}, item, TODAY)),
            {})
        self.assertEqual(
            fields(enrich.validate_result({"prize_name": "경품"}, item, TODAY)), {})

    def test_multiple_main_prizes_listed(self):
        # 메인 상품 여러 개는 최대 3개까지 쉼표 나열 허용
        item = make("아이패드, 에어팟, 스타벅스 쿠폰, 볼펜 경품 응모")
        accepted = enrich.validate_result(
            {"prize_name": "아이패드, 에어팟, 스타벅스 쿠폰, 볼펜"}, item, TODAY)
        self.assertEqual(fields(accepted), {"prize_name": "아이패드, 에어팟, 스타벅스 쿠폰"})

    def test_unsupported_prize_in_list_dropped(self):
        # 나열 중 원문에 없는 상품만 빼고 나머지는 채택
        item = make("아이패드와 에어팟 경품 응모")
        accepted = enrich.validate_result(
            {"prize_name": "아이패드, 갤럭시 워치, 에어팟"}, item, TODAY)
        self.assertEqual(fields(accepted), {"prize_name": "아이패드, 에어팟"})
        self.assertIn("최대 3개", enrich.SYSTEM_PROMPT)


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
                    announce_date="2026-12-28", prize_name="네이버페이",
                    search_tags=["네이버페이", "포인트"])
        item["search_tags_hash"] = enrich.semantic_hash(item)
        self.assertFalse(enrich.needs_enrichment(item))

    def test_search_tags_extracted_and_validated(self):
        item = make("bhc, 크리스마스까지 매일 치킨 쿠폰 증정 이벤트")
        accepted = enrich.validate_result(
            {"search_tags": ["치킨", "쿠폰", "bhc", "외식", "기프티콘",
                             "경품", "이벤트", "치킨", "아주긴태그입니다아주긴태그입니다아주긴태그",
                             "닭", "배달", "음식", "추가"]},
            item, TODAY)
        self.assertEqual(accepted["search_tags"],
                         ["치킨", "쿠폰", "bhc", "외식", "기프티콘",
                          "닭", "배달", "음식"])  # 일반어/중복/긴 태그 제외, 최대 8개

    def test_missing_search_tags_makes_item_target(self):
        item = make(start_date="2026-12-18", end_date="2026-12-24",
                    announce_date="2026-12-28", prize_name="네이버페이")
        # 날짜/상품명이 다 있어도 검색 태그가 없으면 분석 대상
        self.assertTrue(enrich.needs_enrichment(item))
        def fake_infer(it, today):
            return json.dumps({"search_tags": ["네이버페이", "포인트"]},
                              ensure_ascii=False)
        checked, filled = enrich.enrich_items([item], fake_infer, TODAY)
        self.assertEqual((checked, filled), (1, 1))
        self.assertEqual(item["search_tags"], ["네이버페이", "포인트"])
        self.assertFalse(enrich.needs_enrichment(item))


class ContentInputTest(unittest.TestCase):
    """수집 내용(description/content)이 의미분석 입력에 포함되는지."""

    def test_item_text_includes_description_and_content(self):
        item = make("테스트 경품 이벤트",
                    description="RSS 설명 문장입니다.",
                    content="응모 기간은 12월 28일까지, 경품은 네이버페이입니다.")
        text = enrich.item_text(item)
        self.assertIn("테스트 경품 이벤트", text)
        self.assertIn("RSS 설명 문장입니다.", text)
        self.assertIn("네이버페이", text)

    def test_item_text_dedupes_and_limits_length(self):
        item = make("테스트 경품 이벤트",
                    description="테스트 경품 이벤트",
                    content="내" * 3000)
        text = enrich.item_text(item)
        self.assertEqual(text.count("테스트 경품 이벤트"), 1)
        self.assertLessEqual(len(text),
                             enrich.MAX_TITLES_CHARS + enrich.MAX_CONTENT_CHARS + 2)

    def test_content_change_makes_item_reanalyzable(self):
        item = make("테스트 경품 이벤트")
        item["semantic_hash"] = enrich.semantic_hash(item)
        item["search_tags_hash"] = enrich.semantic_hash(item)
        self.assertFalse(enrich.needs_enrichment(item))
        # 다음 수집에서 내용이 채워지면 해시가 바뀌어 재분석 대상이 된다
        item["content"] = "응모 기간은 12월 28일까지입니다."
        self.assertTrue(enrich.needs_enrichment(item))

    def test_evidence_can_come_from_content_only(self):
        item = make("테스트 경품 이벤트",
                    content="응모 기간은 12월 18일부터 12월 28일까지이며 "
                            "경품은 네이버페이 1만원권, 당첨자 발표는 12월 30일입니다.")
        accepted = enrich.validate_result(
            {"start_date": "2026-12-18", "end_date": "2026-12-28",
             "announce_date": "2026-12-30", "prize_name": "네이버페이 1만원권"},
            item, TODAY)
        self.assertEqual(fields(accepted), {
            "start_date": "2026-12-18", "end_date": "2026-12-28",
            "announce_date": "2026-12-30", "prize_name": "네이버페이 1만원권"})

    def test_prompt_mentions_title_and_content(self):
        item = make("테스트 경품 이벤트", content="본문 발췌 내용")
        prompt = enrich.build_prompt(item, TODAY)
        self.assertIn("제목과 내용", prompt)
        self.assertIn("본문 발췌 내용", prompt)
        self.assertIn("제목과 내용", enrich.SYSTEM_PROMPT)

    def test_prompt_specifies_rss_columns_and_null_for_empty(self):
        system = enrich.SYSTEM_PROMPT
        for token in ("start_date", "end_date", "announce_date", "prize_name", "search_tags",
                      "시작일", "종료일", "발표일", "경품명",
                      "응모 마감일", "당첨자 발표일", "YYYY-MM-DD", "null"):
            self.assertIn(token, system)
        self.assertIn("다른 키", system)
        self.assertIn("마크다운", system)
        # 빈 값 표시 문구는 모델이 내지 말고 null로 두라고 명시한다
        self.assertIn('"미정", "추적중", "직접 확인 필요" 같은 문구를 값에 넣지 말고', system)
        prompt = enrich.build_prompt(make("테스트 경품 이벤트"), TODAY)
        self.assertIn("RSS 컬럼 값", prompt)
        self.assertIn("null이다", prompt)

    def test_placeholder_values_rejected_by_validation(self):
        item = make("추적중 미정 경품 이벤트 12월 28일까지")
        for bad in ("미정", "추적중", "추적중입니다", "미정이에요"):
            self.assertEqual(
                fields(enrich.validate_result({"prize_name": bad}, item, TODAY)), {},
                bad)
        # 날짜 필드에 표시 문구가 와도 형식 검증에서 거부된다
        self.assertEqual(
            fields(enrich.validate_result(
                {"start_date": "추적중", "end_date": "미정",
                 "announce_date": "추적중", "prize_name": "추적중"},
                item, TODAY)),
            {})


class StalePlaceholderTest(unittest.TestCase):
    def test_feed_with_mijeong_detected(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            rss = Path(d) / "rss.xml"
            rss.write_text("<item>경품명: 미정</item>", encoding="utf-8")
            self.assertTrue(enrich.feed_has_stale_placeholder(rss))
            rss.write_text("<item>경품명: 추적중</item>", encoding="utf-8")
            self.assertFalse(enrich.feed_has_stale_placeholder(rss))
            self.assertFalse(
                enrich.feed_has_stale_placeholder(Path(d) / "없음.xml"))


class LinkFetchTest(unittest.TestCase):
    """원본 링크를 열어 본문으로 상품명을 채우는 흐름."""

    BODY = ("연말 경품 이벤트 안내. 응모 기간은 12월 18일부터 12월 28일까지이며 "
            "추첨을 통해 네이버페이 1만원권을 증정합니다. "
            "당첨자 발표는 12월 30일입니다.")

    def test_body_excerpt_reaches_model_and_prize_filled(self):
        item = make("연말 경품 이벤트 진행")
        # 제목만으로 이미 분석했지만 상품명이 빈 상태
        item["semantic_hash"] = enrich.semantic_hash(item)
        self.assertTrue(enrich.needs_enrichment(item, TODAY))
        seen = {}

        def fake_fetch(url):
            seen["url"] = url
            return self.BODY

        def fake_infer(it, today):
            seen["prompt"] = enrich.build_prompt(it, today)
            return json.dumps({"start_date": None, "end_date": None,
                               "announce_date": None,
                               "prize_name": "네이버페이 1만원권"},
                              ensure_ascii=False)

        checked, filled = enrich.enrich_items(
            [item], fake_infer, TODAY, fetch_link=fake_fetch)
        self.assertEqual(seen["url"], "https://example.com/e")
        self.assertIn("네이버페이 1만원권", seen["prompt"])  # 발췌가 입력에 포함
        self.assertIn("네이버페이", item["content"])
        self.assertEqual(item["prize_name"], "네이버페이 1만원권")
        self.assertEqual(item["link_checked_at"], "2026-12-18")
        self.assertGreaterEqual(filled, 1)
        # 같은 날 다시 돌려도 링크를 다시 열지 않는다
        checked2, _ = enrich.enrich_items(
            [item], fake_infer, TODAY, fetch_link=fake_fetch)
        self.assertEqual(checked2, 0)

    def test_rule_extraction_fills_prize_without_model(self):
        item = make("연말 경품 이벤트", start_date="2026-12-18",
                    end_date="2026-12-28", announce_date="2026-12-30")
        body = "경품: 스타벅스 아메리카노 기프티콘 응모 기간은 12월 28일까지"

        def fail_infer(it, today):
            raise AssertionError("규칙으로 다 채우면 모델을 돌리지 않는다")

        checked, filled = enrich.enrich_items(
            [item], fail_infer, TODAY, fetch_link=lambda url: body)
        self.assertEqual(item["prize_name"], "스타벅스 아메리카노 기프티콘")
        self.assertEqual(item["prize"], item["prize_name"])
        self.assertEqual(filled, 1)

    def test_google_news_redirect_original_url_extracted(self):
        page = ('<html><head><link rel="canonical" '
                'href="https://news.example.com/article/1"></head></html>')
        self.assertEqual(
            enrich.extract_original_url(
                page, "https://news.google.com/rss/articles/ABC"),
            "https://news.example.com/article/1")
        og = '<meta property="og:url" content="https://a.example.com/x?y=1&amp;z=2">'
        self.assertEqual(
            enrich.extract_original_url(og, "https://news.google.com/rss/articles/ABC"),
            "https://a.example.com/x?y=1&z=2")
        refresh = '<meta http-equiv="refresh" content="0; url=https://b.example.com/e">'
        self.assertEqual(
            enrich.extract_original_url(refresh, "https://news.google.com/rss/articles/ABC"),
            "https://b.example.com/e")
        # fetch_link_content가 원본 주소로 한 번 더 따라간다
        calls = []

        def fake_fetch(url, delay=0, timeout=0):
            calls.append(url)
            if "news.google.com" in url:
                return page
            return "<html><body>경품은 네이버페이입니다</body></html>"

        body = enrich.fetch_link_content(
            "https://news.google.com/rss/articles/ABC", fetch_fn=fake_fetch)
        self.assertEqual(calls, ["https://news.google.com/rss/articles/ABC",
                                 "https://news.example.com/article/1"])
        self.assertIn("네이버페이", body)

    def test_fetch_failure_keeps_analysis_going(self):
        items = [make("12월 28일까지 경품 행사"),
                 make("12월 29일까지 경품 행사", guid="google_news:y")]

        def blocked(url):
            raise OSError("HTTP Error 403: Forbidden")

        def fake_infer(it, today):
            return json.dumps({"end_date": "2026-12-28"}, ensure_ascii=False)

        checked, filled = enrich.enrich_items(
            items, fake_infer, TODAY, fetch_link=blocked)
        self.assertEqual(checked, 2)  # 실패해도 다음 항목 분석 계속
        self.assertEqual(items[0]["end_date"], "2026-12-28")
        self.assertEqual(items[0]["link_checked_at"], "2026-12-18")

    def test_only_validated_prize_from_body_accepted(self):
        item = make("연말 경품 이벤트")
        item["semantic_hash"] = enrich.semantic_hash(item)

        def fake_infer(it, today):
            # 본문에 없는 상품명은 거부돼야 한다
            return json.dumps({"prize_name": "아이폰 17 프로"},
                              ensure_ascii=False)

        enrich.enrich_items([item], fake_infer, TODAY,
                            fetch_link=lambda url: self.BODY)
        self.assertEqual(item["prize_name"], "")

    def test_link_retry_interval(self):
        item = make("연말 경품 이벤트", link_checked_at="2026-12-15")
        self.assertFalse(enrich.needs_link_fetch(item, TODAY))
        item["link_checked_at"] = "2026-12-01"
        self.assertTrue(enrich.needs_link_fetch(item, TODAY))
        # 내용이 충분하면 링크를 열지 않는다
        item["content"] = "경품 안내 " * 100
        item["event_judged_hash"] = enrich.semantic_hash(item)
        self.assertFalse(enrich.needs_link_fetch(item, TODAY))


class LinkLimitAndTimeBudgetTest(unittest.TestCase):
    """링크 상한 상향과 시간 예산 가드."""

    def test_link_limit_matches_analysis_limit(self):
        self.assertEqual(enrich.LINK_FETCH_LIMIT, 80)

    def test_more_than_40_items_all_links_fetched(self):
        items = [make(f"경품 행사 {i}", guid=f"google_news:{i}",
                      url=f"https://example.com/{i}") for i in range(55)]
        fetched = []

        def fake_fetch(url):
            fetched.append(url)
            return LinkFetchTest.BODY

        def fake_infer(it, today):
            return json.dumps({"prize_name": "네이버페이 1만원권"},
                              ensure_ascii=False)

        checked, _ = enrich.enrich_items(
            items, fake_infer, TODAY, fetch_link=fake_fetch,
            link_domain_interval=0)
        self.assertEqual(checked, 55)
        self.assertEqual(len(fetched), 55)  # 40건 상한에 걸리지 않는다

    def test_time_budget_stops_and_leaves_rest_for_next_run(self):
        items = [make(f"경품 행사 {i}", guid=f"google_news:{i}",
                      url=f"https://example.com/{i}") for i in range(5)]
        now = [0.0]

        def fake_clock():
            return now[0]

        def fake_fetch(url):
            # 링크 fetch는 병렬이라 항목 수만큼 시간이 쌓이지 않는다
            return LinkFetchTest.BODY

        def fake_infer(it, today):
            now[0] += 10
            return json.dumps({"prize_name": "네이버페이 1만원권"},
                              ensure_ascii=False)

        # 예산 25초, 추론 평균 10초/건: 둘째까지는 예산 안에 끝나고
        # 셋째는 평균 기준 20+10>25라 시작하지 않고 중단
        checked, _ = enrich.enrich_items(
            items, fake_infer, TODAY, fetch_link=fake_fetch,
            deadline=25.0, clock=fake_clock,
            link_domain_interval=0)
        self.assertEqual(checked, 2)
        for rest in items[2:]:
            # 남은 항목은 건드리지 않아 다음 실행 대상에 그대로 남는다
            self.assertNotIn("link_checked_at", rest)
            self.assertNotIn("semantic_hash", rest)
            self.assertTrue(enrich.needs_enrichment(rest, TODAY))
        # 다음 실행(예산 충분)에서는 남은 항목이 이어서 처리된다
        checked2, _ = enrich.enrich_items(
            items, fake_infer, TODAY, fetch_link=fake_fetch,
            deadline=10_000.0, clock=fake_clock,
            link_domain_interval=0)
        self.assertEqual(checked2, 3)


class DynamicProcessingTest(unittest.TestCase):
    """병렬 링크 fetch + 평균 처리 시간 기반 동적 시간 관리."""

    def test_parallel_fetch_keeps_order_and_isolates_failure(self):
        import threading
        import time as time_mod
        items = [make(f"경품 행사 {i}", guid=f"google_news:{i}",
                      url=f"https://host{i}.example.com/{i}")
                 for i in range(6)]
        # 뒤 항목이 먼저 끝나도록 지연을 역순으로 준다
        delays = {f"https://host{i}.example.com/{i}": (6 - i) * 0.02
                  for i in range(6)}
        lock = threading.Lock()
        active = [0]
        max_active = [0]

        def fake_fetch(url):
            with lock:
                active[0] += 1
                max_active[0] = max(max_active[0], active[0])
            try:
                time_mod.sleep(delays[url])
                if url.endswith("/2"):
                    raise OSError("HTTP Error 403: Forbidden")
                return f"경품은 상품{url.rsplit('/', 1)[1]}번 증정"
            finally:
                with lock:
                    active[0] -= 1

        inferred_titles = []

        def fake_infer(it, today):
            inferred_titles.append(it["title"])
            return json.dumps({"prize_name": None}, ensure_ascii=False)

        checked, _ = enrich.enrich_items(
            items, fake_infer, TODAY, fetch_link=fake_fetch, link_workers=8)
        self.assertEqual(checked, 6)  # 한 링크 실패가 전체를 막지 않는다
        self.assertGreater(max_active[0], 1)  # 실제로 병렬 실행됐다
        # 완료 순서와 무관하게 추론은 원래 항목 순서를 유지한다
        self.assertEqual(inferred_titles,
                         [f"경품 행사 {i}" for i in range(6)])
        for i, item in enumerate(items):
            if i == 2:
                self.assertNotIn("상품2번", item["content"])
            else:
                self.assertIn(f"상품{i}번", item["content"])

    def test_per_domain_concurrency_capped(self):
        import threading
        import time as time_mod
        items = [make(f"경품 행사 {i}", guid=f"google_news:{i}",
                      url=f"https://same.example.com/{i}")
                 for i in range(6)]
        lock = threading.Lock()
        active = [0]
        max_active = [0]

        def fake_fetch(url):
            with lock:
                active[0] += 1
                max_active[0] = max(max_active[0], active[0])
            try:
                time_mod.sleep(0.03)
                return LinkFetchTest.BODY
            finally:
                with lock:
                    active[0] -= 1

        enrich.enrich_items(
            items, lambda it, today: "{}", TODAY,
            fetch_link=fake_fetch, link_workers=8, link_domain_interval=0)
        self.assertLessEqual(max_active[0], enrich.LINK_PER_DOMAIN)

    def test_estimate_capacity(self):
        self.assertEqual(enrich.estimate_capacity(100, 10), 10)
        self.assertEqual(enrich.estimate_capacity(95, 10), 9)
        self.assertEqual(enrich.estimate_capacity(5, 10), 0)
        self.assertEqual(enrich.estimate_capacity(100, 0), 0)

    def test_dynamic_stop_uses_average_before_deadline(self):
        # 마감 시각에 닿지 않았어도, 평균 처리 시간상 다음 항목이
        # 예산을 넘길 것 같으면 시작하지 않는다.
        items = [make(f"경품 행사 {i}", guid=f"google_news:{i}",
                      url=f"https://example.com/{i}") for i in range(4)]
        now = [0.0]

        def slow_infer(it, today):
            now[0] += 20  # 항목당 20초
            return json.dumps({"prize_name": None}, ensure_ascii=False)

        # 예산 35초: 첫 항목 후 평균 20초, 남은 15초로는 다음 항목 불가
        checked, _ = enrich.enrich_items(
            items, slow_infer, TODAY, fetch_link=lambda url: LinkFetchTest.BODY,
            deadline=35.0, clock=lambda: now[0],
            link_domain_interval=0)
        self.assertEqual(checked, 1)
        for rest in items[1:]:
            self.assertNotIn("link_checked_at", rest)
            self.assertNotIn("semantic_hash", rest)
            self.assertTrue(enrich.needs_enrichment(rest, TODAY))
        # 다음 실행에서는 남은 항목이 이어서 처리된다
        checked2, _ = enrich.enrich_items(
            items, slow_infer, TODAY, fetch_link=lambda url: LinkFetchTest.BODY,
            deadline=10_000.0, clock=lambda: now[0],
            link_domain_interval=0)
        self.assertEqual(checked2, 3)


class PoliteFetchTest(unittest.TestCase):
    """대상 서버에 부담을 주지 않는 공손한 fetch 설정."""

    def test_polite_defaults(self):
        self.assertLessEqual(enrich.LINK_WORKERS, 4)
        self.assertLessEqual(enrich.LINK_PER_DOMAIN, 2)
        self.assertGreaterEqual(enrich.LINK_DOMAIN_INTERVAL, 1.0)
        self.assertIn("DropRadar", enrich.crawler.USER_AGENT)

    def test_domain_interval_enforced(self):
        # 같은 도메인 요청 시작 간격이 최소 간격 이상인지 가짜 시계로 확인
        items = [make(f"경품 행사 {i}", guid=f"google_news:{i}",
                      url=f"https://same.example.com/{i}") for i in range(4)]
        now = [100.0]
        starts = []

        def fake_sleep(seconds):
            now[0] += seconds

        def fake_fetch(url):
            starts.append(now[0])
            return LinkFetchTest.BODY

        bodies = enrich.prefetch_link_bodies(
            list(enumerate(items)), fake_fetch, workers=4,
            clock=lambda: now[0], domain_interval=1.0, sleep_fn=fake_sleep)
        self.assertEqual(len(bodies), 4)
        starts.sort()
        for earlier, later in zip(starts, starts[1:]):
            self.assertGreaterEqual(later - earlier, 1.0)

    def test_blocked_domain_not_requested_again(self):
        # 403/429를 받은 도메인은 이번 실행에서 다시 요청하지 않는다
        for status in (403, 429):
            items = [make(f"경품 행사 {i}", guid=f"google_news:{i}",
                          url=f"https://blocked.example.com/{i}")
                     for i in range(5)]
            items.append(make("다른 도메인 행사", guid="google_news:z",
                              url="https://ok.example.com/1"))
            calls = []

            def fake_fetch(url, status=status):
                calls.append(url)
                if "blocked" in url:
                    raise OSError(f"HTTP Error {status}: Blocked")
                return LinkFetchTest.BODY

            bodies = enrich.prefetch_link_bodies(
                list(enumerate(items)), fake_fetch, workers=4,
                domain_interval=0)
            blocked_calls = [u for u in calls if "blocked" in u]
            # 도메인당 동시 2개라 처음 두 건까지는 나갈 수 있지만,
            # 차단이 확인된 뒤 나머지 3건은 요청 자체를 하지 않는다
            self.assertLessEqual(len(blocked_calls), enrich.LINK_PER_DOMAIN)
            self.assertIn("https://ok.example.com/1", calls)
            self.assertEqual(bodies[5], LinkFetchTest.BODY)
            for i in range(5):
                self.assertEqual(bodies[i], "")


if __name__ == "__main__":
    unittest.main()


class EventJudgmentTest(unittest.TestCase):
    def test_prompt_asks_is_event(self):
        self.assertIn("is_event", enrich.SYSTEM_PROMPT)
        self.assertIn("event_signals", enrich.SYSTEM_PROMPT)
        self.assertIn("단순 기사", enrich.SYSTEM_PROMPT)

    def test_model_true_without_signals_excluded(self):
        item = make("겨울 경품 이벤트 진행 중", is_event=None)
        accepted = enrich.validate_result(
            {"is_event": True, "event_signals": ["entry_method"]}, item, TODAY)
        self.assertFalse(accepted["is_event"])  # 원문 근거 없는 신호는 버린다

    def test_entry_method_kept_even_if_model_false(self):
        item = make("댓글 남기면 치킨 쿠폰 추첨, 12월 28일까지 응모",
                    is_event=None)
        accepted = enrich.validate_result(
            {"is_event": False, "event_signals": []}, item, TODAY)
        self.assertTrue(accepted["is_event"])
        self.assertIn("entry_method", accepted["event_signals"])

    def test_unjudged_item_is_target_and_gets_judged(self):
        item = make("신제품 노트북 출시 경품 협찬", is_event=None,
                    start_date="2026-12-18", end_date="2026-12-24",
                    announce_date="2026-12-28", prize_name="노트북",
                    search_tags=["노트북"])
        item["search_tags_hash"] = enrich.semantic_hash(item)
        item.pop("event_judged_hash", None)
        self.assertTrue(enrich.needs_enrichment(item))
        def fake_infer(it, today):
            return json.dumps({"is_event": False, "event_signals": []})
        enrich.enrich_items([item], fake_infer, TODAY)
        self.assertFalse(item["is_event"])
        self.assertFalse(enrich.needs_enrichment(item))

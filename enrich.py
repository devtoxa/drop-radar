#!/usr/bin/env python3
"""DropRadar 의미분석 보강기.

docs/data.json 아카이브에서 시작일/종료일/발표일/경품명이 비어 있는 항목만
골라, 가벼운 로컬 LLM(Qwen2.5-1.5B-Instruct GGUF Q4_K_M, Apache-2.0)을
프롬프트로 돌려 RSS 구조 JSON을 뽑는다. API가 아니라 모델 파일을 한 번
다운로드해 캐시에서 재사용하므로 비용이 들지 않는다.

분석 입력은 제목만이 아니라 수집 때 저장한 RSS 설명(description)과
원본 본문 발췌(content)까지 포함한다. 저장된 내용이 부족하고 빈 칸이
남은 항목은 추론 전에 원본 링크를 직접 열어 본문 발췌를 병합한다.
구글 뉴스 링크는 canonical/og:url/meta refresh가 가리키는 원본 주소로
한 번 더 따라간다. 차단(403 등)은 우회하지 않고 실패로만 기록하며,
link_checked_at으로 같은 링크를 매 실행마다 다시 열지 않는다.
링크 fetch는 추론 전에 동시 8개(같은 도메인은 4개까지)로 병렬 실행해
본문을 미리 채우고, CPU 추론은 순차로 돈다. 시간 예산(기본 20분)은
항목별 평균 처리 시간으로 남은 처리 가능 건수를 추정해, 예산을 넘길 것
같으면 새 항목을 시작하지 않고 처리한 만큼만 저장한 뒤 정상 종료한다.
남은 항목은 다음 실행에서 이어서 처리된다.

환각 방지:
- 모델이 낸 날짜는 원문(제목과 내용)에 월/일 숫자나 상대 표현(연말/크리스마스/
  이달 말 등) 근거가 있을 때만 채택한다.
- 형식(YYYY-MM-DD)·범위(기준일 -1년 ~ +2년, 시작<=종료)를 검증한다.
- 경품명은 원문에 부분 문자열로 존재할 때만 채택한다.
- 기존 값은 덮지 않고 빈 칸만 채운다.
- semantic_hash(제목+내용 해시)가 같은 항목은 다시 분석하지 않는다.

실행: python3 enrich.py [--limit N] [--dry-run] [--today YYYY-MM-DD]
의존성: requirements-enrich.txt (llama-cpp-python, huggingface-hub)
"""

from __future__ import annotations

import argparse
import calendar
import hashlib
import html as html_lib
import json
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import crawler

ROOT = Path(__file__).resolve().parent
MODEL_REPO = "Qwen/Qwen2.5-1.5B-Instruct-GGUF"
MODEL_FILE = "qwen2.5-1.5b-instruct-q4_k_m.gguf"
MODEL_DIR = Path(os.environ.get(
    "DROPRADAR_MODEL_DIR", Path.home() / ".cache" / "drop-radar" / "models"))
FIELDS = ("start_date", "end_date", "announce_date", "prize_name")
SEARCH_TAGS_MAX = 8
# 검색 태그로 쓸모없는 일반어 (단독 태그로는 버린다)
GENERIC_SEARCH_TAGS = {"경품", "이벤트", "행사", "추첨", "응모", "증정", "당첨",
                       "선물", "혜택", "프로모션", "캠페인", "참여", "고객"}
GENERIC_PRIZES = {"경품", "선물", "이벤트", "상품", "혜택", "쿠폰", "포인트", "퀴즈", "댓글", "응원", "설문",
                  "미정", "추적중", "직접 확인 필요"}  # 빈 값 표시 문구는 경품명이 아니다
# 모델 컨텍스트(n_ctx=2048)를 넘지 않게 입력 길이를 제한한다.
MAX_TITLES_CHARS = 600
MAX_CONTENT_CHARS = 1500  # description+content 부분 상한
# 원본 링크 직접 분석: 항목당 짧은 timeout, 재시도 간격.
# fetch 상한은 분석 limit(기본 80)과 맞춰 한 실행에서 대상 전부를 연다.
# 대신 워크플로 30분 타임아웃을 넘지 않게 시간 예산 가드를 둔다.
LINK_TIMEOUT = 12
LINK_FETCH_LIMIT = 80
# 대상 서버에 부담을 주지 않게 공손하게: 전체 동시 4개, 같은 도메인은
# 동시 2개까지만, 같은 도메인 요청 시작 간격은 최소 1초를 둔다.
# 403/429를 받은 도메인은 이번 실행에서 더 이상 요청하지 않는다.
LINK_WORKERS = 4  # 링크 본문 병렬 fetch 동시 실행 상한
LINK_PER_DOMAIN = 2  # 같은 도메인 동시 요청 상한
LINK_DOMAIN_INTERVAL = 1.0  # 같은 도메인 요청 시작 사이 최소 간격(초)
LINK_RETRY_DAYS = 7
TIME_BUDGET_SECONDS = 20 * 60  # 이 시간이 지나면 새 항목을 시작하지 않는다
MIN_CONTENT_CHARS = 250  # 이보다 짧으면 본문이 부족하다고 본다
_PRIZE_SIGNAL_RE = re.compile(r"경품|증정|추첨|당첨|상품|쿠폰|기프티콘|상품권")


def log(msg: str) -> None:
    print(msg, flush=True)


# ---------------------------------------------------------------- 대상 선정

def item_text(item: dict) -> str:
    """의미분석 입력 텍스트: 제목들 + 수집된 설명/본문 발췌.

    중복 조각(제목이 설명에 그대로 들어 있는 경우 등)은 빼고,
    제목 부분과 내용 부분에 각각 길이 상한을 둔다.
    """
    parts: list[str] = []

    def add(text: str, budget: int) -> None:
        text = re.sub(r"\s+", " ", text or "").strip()
        if not text or budget <= 0:
            return
        normalized = _normalize(text)
        if any(normalized in _normalize(kept) for kept in parts):
            return
        parts.append(text[:budget].rstrip())

    titles = [item.get("title", "")] + list(item.get("merged_titles", []))
    titles_budget = MAX_TITLES_CHARS
    for title in titles:
        before = len(parts)
        add(title, titles_budget)
        if len(parts) > before:
            titles_budget -= len(parts[-1]) + 1
        if titles_budget <= 0:
            break
    content_budget = MAX_CONTENT_CHARS
    for field in ("description", "content"):
        before = len(parts)
        add(item.get(field, ""), content_budget)
        if len(parts) > before:
            content_budget -= len(parts[-1]) + 1
        if content_budget <= 0:
            break
    return "\n".join(parts)


def semantic_hash(item: dict) -> str:
    return hashlib.sha256(item_text(item).encode("utf-8")).hexdigest()[:16]


def missing_fields(item: dict) -> list[str]:
    return [f for f in FIELDS if not item.get(f)]


def _content_insufficient(item: dict) -> bool:
    """저장된 설명/본문만으로는 빈 칸을 채우기 부족한지."""
    stored = f"{item.get('description') or ''} {item.get('content') or ''}".strip()
    if len(stored) < MIN_CONTENT_CHARS:
        return True
    # 경품명이 비었는데 저장 내용에 경품 신호조차 없으면 원본을 열어 본다.
    return not item.get("prize_name") and not _PRIZE_SIGNAL_RE.search(stored)


def needs_event_judgment(item: dict) -> bool:
    """실제 응모 이벤트 판정이 아직 없거나 내용이 바뀌어 재판정할 차례인지."""
    if item.get("is_event") not in (True, False):
        return True
    return item.get("event_judged_hash") != semantic_hash(item)


def needs_link_fetch(item: dict, today: date) -> bool:
    """원본 링크를 열어 본문을 보강할 차례인지 (재시도 간격 포함)."""
    if not missing_fields(item) and not needs_event_judgment(item):
        return False
    if not _content_insufficient(item) and not (
            needs_event_judgment(item)
            and not crawler.entry_signals(item)):
        return False
    url = item.get("url") or ""
    if not url.startswith(("http://", "https://")):
        return False
    checked = crawler.parse_date(item.get("link_checked_at") or "")
    return checked is None or (today - checked).days >= LINK_RETRY_DAYS


def needs_search_tags(item: dict) -> bool:
    """검색 태그가 아직 없거나, 내용이 바뀌어 다시 뽑을 차례인지."""
    if item.get("search_tags"):
        return item.get("search_tags_hash") != semantic_hash(item)
    return item.get("search_tags_hash") != semantic_hash(item)


def needs_enrichment(item: dict, today: date | None = None) -> bool:
    """빈 칸이 있거나 검색 태그가 필요한 항목 중, 내용이 바뀌었거나
    원본 링크 확인 차례인 것만."""
    if (not missing_fields(item) and not needs_search_tags(item)
            and not needs_event_judgment(item)):
        return False
    if item.get("semantic_hash") != semantic_hash(item):
        return True
    if needs_search_tags(item) or needs_event_judgment(item):
        return True
    return today is not None and needs_link_fetch(item, today)


# ---------------------------------------------------------------- 원본 링크 분석

def extract_original_url(page_html: str, base_url: str) -> str | None:
    """리다이렉트 페이지 HTML에서 원본 기사 URL을 찾는다.

    canonical, og:url, meta refresh 순으로 보고, 구글 뉴스 페이지면
    외부로 나가는 첫 링크까지 본다. 못 찾으면 None.
    """
    text = page_html or ""
    patterns = [
        r'<link[^>]+rel=["\']canonical["\'][^>]+href=["\']([^"\']+)',
        r'<link[^>]+href=["\']([^"\']+)["\'][^>]+rel=["\']canonical["\']',
        r'<meta[^>]+property=["\']og:url["\'][^>]+content=["\']([^"\']+)',
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:url["\']',
        r'<meta[^>]+http-equiv=["\']refresh["\'][^>]+content=["\'][^"\']*?url=([^"\';]+)',
    ]
    for pattern in patterns:
        m = re.search(pattern, text, re.I)
        if m:
            return urljoin(base_url, html_lib.unescape(m.group(1).strip()))
    if urlsplit(base_url).netloc.endswith("news.google.com"):
        for m in re.finditer(r'<a[^>]+href=["\'](https?://[^"\']+)', text, re.I):
            candidate = html_lib.unescape(m.group(1))
            host = urlsplit(candidate).netloc.lower()
            if host and not host.endswith(("google.com", "gstatic.com",
                                           "googleusercontent.com")):
                return candidate
    return None


def fetch_link_content(url: str, fetch_fn=None) -> str:
    """원본 링크를 열어 본문 텍스트를 반환한다. 실패하면 예외를 던진다."""
    fetch_fn = fetch_fn or crawler.fetch
    page = fetch_fn(url, delay=0.3, timeout=LINK_TIMEOUT)
    original = extract_original_url(page, url)
    if original and original != url and (
            urlsplit(original).netloc != urlsplit(url).netloc
            or urlsplit(url).netloc.endswith("news.google.com")):
        try:
            page = fetch_fn(original, delay=0.3, timeout=LINK_TIMEOUT)
        except Exception as e:  # noqa: BLE001 - 원본 실패 시 첫 페이지라도 사용
            log(f"[enrich] 원본 링크 추출 실패 {original[:80]}: {e}")
    return crawler.clean_text(page)[:30000]


def _prize_acceptable(prize: str, body: str) -> bool:
    return (2 <= len(prize) <= 80 and prize not in GENERIC_PRIZES
            and not re.fullmatch(r"(미정|추적중|직접 확인 필요)(입니다|이에요|예요)?[.!]?", prize)
            and not re.search(r"체험단|이벤트|행사|프로모션|캠페인|댓글|퀴즈|응원|감사제|어워드", prize)
            and _normalize(prize) in _normalize(body))


def apply_rule_extraction(item: dict, body: str, today: date) -> int:
    """본문에서 규칙으로 찾을 수 있는 빈 칸을 모델 없이 채운다."""
    filled = 0
    if not item.get("prize_name"):
        prize = crawler.extract_prize_name(body).strip()
        if prize and _prize_acceptable(prize, body):
            item["prize_name"] = prize
            item["prize"] = prize
            filled += 1
            log(f"[enrich] 본문 규칙 추출 경품명: {prize[:40]}")
    start, end, announce = crawler.extract_event_dates(body, today)
    for field, value in (("start_date", start), ("end_date", end),
                         ("announce_date", announce)):
        if value and not item.get(field):
            item[field] = value.isoformat()
            filled += 1
    # 순서가 어긋난 날짜는 규칙 추출분만 되돌린다
    s_date = crawler.parse_date(item.get("start_date") or "")
    e_date = crawler.parse_date(item.get("end_date") or "")
    if s_date and e_date and s_date > e_date:
        for field, value in (("start_date", start), ("end_date", end)):
            if value and item.get(field) == value.isoformat():
                item[field] = None
                filled -= 1
    if filled:
        item["updated_at"] = today.isoformat()
    return filled


# ---------------------------------------------------------------- 프롬프트

SYSTEM_PROMPT = """너는 경품 이벤트 제목과 내용에서 RSS 피드 항목 필드를 추출하는 도구다.
출력은 RSS 항목에 그대로 들어가는 아래 JSON 객체 하나뿐이다. 다른 키, 설명, 마크다운, 코드 블록을 절대 붙이지 마라.
{"start_date": "YYYY-MM-DD" 또는 null, "end_date": "YYYY-MM-DD" 또는 null, "announce_date": "YYYY-MM-DD" 또는 null, "prize_name": "경품명" 또는 null, "search_tags": ["검색 키워드", ...], "is_event": true 또는 false, "event_signals": ["entry_method", ...]}

필드와 RSS 컬럼의 대응:
- start_date: RSS "시작일" 컬럼. 이벤트/응모가 시작되는 날.
- end_date: RSS "종료일" 컬럼. 응모 마감일. "~까지", "마감" 표현의 날짜가 여기 들어간다.
- announce_date: RSS "발표일" 컬럼. 당첨자 발표일. 마감일과 혼동하지 마라.
- prize_name: RSS "경품명" 컬럼에 그대로 표시될 짧은 경품 이름.
- search_tags: 이 이벤트를 찾을 때 쓸 한국어 검색 키워드 최대 8개. 상품 종류(예: 치킨, 노트북), 브랜드, 카테고리(예: 외식, 가전), 동의어(예: 상품권과 기프티콘)를 포함해라. 제목과 내용에 근거한 것만 넣고, "경품/이벤트/행사" 같은 일반어는 넣지 마라.
- is_event: 실제로 응모/신청/참여할 수 있는 경품 이벤트인지 판정해라. 응모 방법, 응모 기간, 당첨자 발표, 이벤트 페이지 안내가 있으면 true다. 경품 키워드만 있는 단순 기사(행사 보도, 제품 소개/출시, 기부·캠페인 소식, 협찬, 이미 끝난 행사 후기)는 false다.
- event_signals: 판정 근거 신호 목록. entry_method(응모/신청/참여 방법), entry_period(응모 기간/마감), announce(당첨자 발표/추첨 절차), event_page(이벤트 페이지 안내) 중에서 원문에 실제로 있는 것만 넣어라.

규칙:
- 제목과 내용에 근거가 있는 값만 채우고, 근거가 없으면 null로 둬라. 추측하지 마라.
- 빈 값 표시는 절대 쓰지 마라. "미정", "추적중", "직접 확인 필요" 같은 문구를 값에 넣지 말고 반드시 null로 둬라. 그런 표시는 RSS를 만들 때 따로 붙인다.
- 날짜는 반드시 YYYY-MM-DD 형식으로만 써라. "12월 28일" 같은 표기를 그대로 쓰지 마라.
- 상대 표현은 기준일 기준으로 변환해라: "연말까지"는 그 해 12월 31일, "크리스마스까지"는 12월 25일, "이달 말까지"는 기준일이 속한 달의 마지막 날, "다음 달 말까지"는 다음 달 마지막 날, "오늘/내일/모레"는 기준일/기준일+1일/기준일+2일.
- "12월 28일까지"처럼 연도가 없으면 기준일과 같은 해로 보고, 이미 지난 달이면 다음 해로 봐라. "내년 1월 5일"은 기준일 다음 해 1월 5일이다.
- 기간이 "12월 18일~28일"처럼 적혀 있으면 start_date는 12월 18일, end_date는 12월 28일이다.
- prize_name은 제목과 내용에 실제로 적힌 경품 이름만 짧게 그대로 옮겨라. 문장, 이벤트 이름, 체험단 모집 문구, 참여 방법은 경품명이 아니므로 넣지 마라. 경품이 여러 개면 메인 상품만 최대 3개까지 쉼표로 나열해라 (예: "아이패드, 에어팟, 스타벅스 쿠폰"). 사소한 경품까지 전부 넣지 마라.
- 이미 알고 있는 값은 그대로 유지해라. 이미 있는 값을 다른 값으로 바꾸지 마라.

예시:
제목과 내용: "bhc, 크리스마스까지 매일 치킨 쿠폰 증정 이벤트" (기준일 2026-12-18)
답: {"start_date": null, "end_date": "2026-12-25", "announce_date": null, "prize_name": "치킨 쿠폰", "search_tags": ["치킨", "쿠폰", "bhc", "외식", "기프티콘"], "is_event": true, "event_signals": ["entry_period"]}
제목과 내용: "연말까지 네이버페이 경품 응모, 당첨 발표는 내년 1월 5일" (기준일 2026-12-18)
답: {"start_date": null, "end_date": "2026-12-31", "announce_date": "2027-01-05", "prize_name": "네이버페이", "search_tags": ["네이버페이", "포인트", "페이", "상품권"], "is_event": true, "event_signals": ["entry_method", "entry_period", "announce"]}
제목과 내용: "겨울 경품 이벤트 진행 중" (기준일 2026-12-18)
답: {"start_date": null, "end_date": null, "announce_date": null, "prize_name": null, "search_tags": [], "is_event": false, "event_signals": []}
제목과 내용: "신제품 노트북 출시, 구매 고객 경품 협찬 소식" (기준일 2026-12-18)
답: {"start_date": null, "end_date": null, "announce_date": null, "prize_name": null, "search_tags": [], "is_event": false, "event_signals": []}"""


def build_prompt(item: dict, today: date) -> str:
    known = {f: item.get(f) or None for f in FIELDS}
    return (
        f"기준일: {today.isoformat()}\n"
        f"처음 발견한 날: {item.get('first_seen') or today.isoformat()}\n"
        f"이미 알고 있는 값: {json.dumps(known, ensure_ascii=False)}\n"
        f"이벤트 제목과 내용:\n{item_text(item)}\n\n"
        "위 제목과 내용에서 RSS 컬럼 값(시작일 start_date, 종료일/응모 마감일 end_date, "
        "발표일/당첨자 발표일 announce_date, 경품명 prize_name, 검색 태그 search_tags, "
        "실제 응모 이벤트 판정 is_event와 근거 event_signals)을 추출해 "
        "지정된 JSON 객체 하나로만 답해라. 빈 값은 \"미정\"/\"추적중\"/\"직접 확인 필요\"가 아니라 null이다."
    )


# ---------------------------------------------------------------- 응답 파싱/검증

def parse_model_json(text: str) -> dict | None:
    """모델 출력에서 첫 JSON 객체를 꺼낸다. 실패하면 None."""
    if not text:
        return None
    start = text.find("{")
    if start < 0:
        return None
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                try:
                    obj = json.loads(text[start:i + 1])
                except json.JSONDecodeError:
                    return None
                return obj if isinstance(obj, dict) else None
    return None


def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def _shift_month(d: date, months: int) -> tuple[int, int]:
    total = d.year * 12 + (d.month - 1) + months
    return total // 12, total % 12 + 1


def date_has_evidence(text: str, d: date, today: date) -> bool:
    """모델이 낸 날짜가 원문에 근거를 갖는지 확인한다."""
    t = re.sub(r"\s+", " ", text)
    m, day = d.month, d.day
    # 명시적 월/일 표기: 12월 28일, 12/28, 12.28, 12-28, 2026-12-28 등
    explicit = [
        rf"{m}\s*월\s*{day}\s*일",
        rf"(?<![0-9]){m}\s*[/.\-]\s*{day}(?![0-9])",
        rf"{d.year}\s*[.\-/년]\s*{m}\s*[.\-/월]\s*{day}",
    ]
    if any(re.search(p, t) for p in explicit):
        return True
    # 축약 범위: "18~24일", "18일부터 24일까지" (일 숫자만 있는 경우)
    if re.search(rf"(?<![0-9]){day}\s*일", t) and (
            re.search(rf"{m}\s*월", t) or m == today.month
            or re.search(r"\d{1,2}\s*[~～\-]\s*\d{1,2}\s*일", t)):
        return True
    # "16~20일"의 시작일처럼 범위 앞 숫자로만 있는 경우
    if m == today.month and re.search(
            rf"(?<![0-9]){day}\s*[~～\-]\s*\d{{1,2}}\s*일", t):
        return True
    # 상대 표현
    if d == date(d.year, 12, 31) and re.search(
            r"연말\s*(까지|말)|12월\s*말|올해\s*말\s*까지", t):
        return True
    if (m, day) == (12, 25) and re.search(r"크리스마스|성탄절", t):
        return True
    if d == _month_end(d.year, m):
        if re.search(rf"{m}\s*월\s*말", t):
            return True
        if (d.year, m) == (today.year, today.month) and re.search(
                r"이달\s*말|이번\s*달\s*말|월말", t):
            return True
        ny, nm = _shift_month(today, 1)
        if (d.year, m) == (ny, nm) and re.search(r"다음\s*달\s*말|내달\s*말", t):
            return True
    if d == today and "오늘" in t:
        return True
    if d == today + timedelta(days=1) and "내일" in t:
        return True
    if d == today + timedelta(days=2) and "모레" in t:
        return True
    # 이번 주말(일요일) / 다음 주 X요일
    sunday = today + timedelta(days=(6 - today.weekday()) % 7)
    if d == sunday and re.search(r"이번\s*주말|주말까지", t):
        return True
    weekday_names = "월화수목금토일"
    wm = re.search(r"다음\s*주\s*([월화수목금토일])요일", t)
    if wm:
        target_wd = weekday_names.index(wm.group(1))
        next_monday = today + timedelta(days=7 - today.weekday())
        if d == next_monday + timedelta(days=target_wd):
            return True
    return False


def _normalize(s: str) -> str:
    return re.sub(r"[^0-9a-z가-힣]", "", s.lower())


def validate_result(result: dict, item: dict, today: date) -> dict:
    """모델 결과를 검증해 채택할 필드만 반환한다 (빈 칸만)."""
    text = item_text(item)
    accepted: dict = {}
    parsed: dict[str, date] = {}
    for field in ("start_date", "end_date", "announce_date"):
        if item.get(field):
            existing = crawler.parse_date(item[field])
            if existing:
                parsed[field] = existing
            continue
        raw = result.get(field)
        if not isinstance(raw, str):
            continue
        m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", raw.strip())
        if not m:
            continue
        try:
            d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            continue
        if not (today - timedelta(days=365) <= d <= today + timedelta(days=730)):
            continue
        if not date_has_evidence(text, d, today):
            continue
        parsed[field] = d
        accepted[field] = d.isoformat()
    # 순서 검증: 시작 > 종료면 새로 채운 쪽을 버린다
    start, end = parsed.get("start_date"), parsed.get("end_date")
    if start and end and start > end:
        for field in ("start_date", "end_date"):
            if field in accepted and not item.get(field):
                del accepted[field]
                parsed.pop(field, None)
    announce = parsed.get("announce_date")
    if announce and end and announce < end and "announce_date" in accepted:
        del accepted["announce_date"]

    if not item.get("prize_name"):
        prize = result.get("prize_name")
        if isinstance(prize, str):
            # 메인 상품 최대 3개 나열 허용: 쉼표로 나눠 각 상품명이
            # 원문에 부분 문자열로 존재하는 것만 채택한다.
            normalized_text = _normalize(text)
            names: list[str] = []
            for part in prize.split(","):
                name = part.strip()
                if not (2 <= len(name) <= 40):
                    continue
                if name in GENERIC_PRIZES or name in names:
                    continue
                if re.fullmatch(r"(미정|추적중|직접 확인 필요)(입니다|이에요|예요)?[.!]?", name):
                    continue
                if re.search(r"체험단|이벤트|행사|프로모션|캠페인|댓글|퀴즈|응원|감사제|어워드", name):
                    continue
                if _normalize(name) not in normalized_text:
                    continue
                names.append(name)
                if len(names) >= 3:
                    break
            joined = ", ".join(names)
            if joined and len(joined) <= 120:
                accepted["prize_name"] = joined

    # 검색 태그: 상품 종류·브랜드·카테고리·동의어 최대 8개.
    # 동의어는 원문에 없을 수 있어 부분 문자열 검증을 하지 않되,
    # 길이·일반어·중복만 거른다. 나중에 임베딩 벡터를 붙일 때도
    # 이 태그를 입력으로 쓸 수 있게 search_tags 필드로 분리해 둔다.
    raw_tags = result.get("search_tags")
    if isinstance(raw_tags, list):
        tags: list[str] = []
        seen: set[str] = set()
        for raw in raw_tags:
            if not isinstance(raw, str):
                continue
            tag = re.sub(r"\s+", " ", raw).strip(" ,·#")
            if not (1 <= len(tag) <= 20):
                continue
            if tag in GENERIC_SEARCH_TAGS:
                continue
            key = _normalize(tag)
            if not key or key in seen:
                continue
            seen.add(key)
            tags.append(tag)
            if len(tags) >= SEARCH_TAGS_MAX:
                break
        if tags and tags != list(item.get("search_tags") or []):
            accepted["search_tags"] = tags

    # 실제 응모 이벤트 판정: 모델 판정과 규칙 신호를 결합한다.
    # 응모 신호가 전혀 없으면 경품 키워드만 있는 기사로 보고 제외한다.
    model_is_event = result.get("is_event")
    if not isinstance(model_is_event, bool):
        model_is_event = None
    model_signals = result.get("event_signals")
    if not isinstance(model_signals, list):
        model_signals = []
    is_event, signals = crawler.judge_is_event(
        item, model_is_event=model_is_event, model_signals=model_signals)
    accepted["is_event"] = is_event
    accepted["event_signals"] = signals
    return accepted


# ---------------------------------------------------------------- 모델 실행

def ensure_model(model_path: str | None = None) -> Path:
    """모델 파일을 캐시 경로에 한 번만 다운로드한다."""
    if model_path:
        return Path(model_path)
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    target = MODEL_DIR / MODEL_FILE
    if target.exists() and target.stat().st_size > 100_000_000:
        return target
    log(f"[enrich] 모델 다운로드: {MODEL_REPO}/{MODEL_FILE}")
    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")  # xet 전송 타임아웃 회피
    try:
        from huggingface_hub import hf_hub_download
        downloaded = hf_hub_download(
            repo_id=MODEL_REPO, filename=MODEL_FILE,
            local_dir=str(MODEL_DIR))
        return Path(downloaded)
    except ImportError:
        import urllib.request
        url = f"https://huggingface.co/{MODEL_REPO}/resolve/main/{MODEL_FILE}"
        tmp = target.with_suffix(".part")
        urllib.request.urlretrieve(url, tmp)  # noqa: S310 - 고정된 공개 모델 URL
        tmp.rename(target)
        return target


class LocalModel:
    def __init__(self, model_path: Path):
        from llama_cpp import Llama
        self.llm = Llama(
            model_path=str(model_path),
            n_ctx=2048,
            n_threads=os.cpu_count() or 4,
            verbose=False,
        )

    def __call__(self, item: dict, today: date) -> str:
        out = self.llm.create_chat_completion(
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": build_prompt(item, today)},
            ],
            temperature=0,
            max_tokens=200,
            response_format={"type": "json_object"},
        )
        return out["choices"][0]["message"]["content"] or ""


# ---------------------------------------------------------------- 보강 실행

def _is_target(item: dict, today: date, fetch_link) -> bool:
    if (not missing_fields(item) and not needs_search_tags(item)
            and not needs_event_judgment(item)):
        return False
    if item.get("semantic_hash") != semantic_hash(item):
        return True
    if needs_search_tags(item) or needs_event_judgment(item):
        return True
    return bool(fetch_link) and needs_link_fetch(item, today)


def _blocked_status(error: Exception) -> int | None:
    """403/429 차단 응답이면 상태 코드를, 아니면 None을 반환한다."""
    code = getattr(error, "code", None)
    if code in (403, 429):
        return code
    m = re.search(r"HTTP Error (403|429)\b", str(error))
    return int(m.group(1)) if m else None


def prefetch_link_bodies(targets: list[tuple[int, dict]], fetch_link,
                         workers: int = LINK_WORKERS,
                         clock=time.monotonic,
                         domain_interval: float = LINK_DOMAIN_INTERVAL,
                         sleep_fn=time.sleep) -> dict[int, str]:
    """대상 항목들의 원본 링크 본문을 병렬로 미리 가져온다.

    targets는 (원래 인덱스, 항목) 목록이며 반환 dict도 원래 인덱스 기준이라
    완료 순서와 무관하게 항목 순서가 유지된다. 한 링크의 실패는 그 항목만
    빈 본문으로 두고 전체를 막지 않는다.

    대상 서버 부담을 줄이기 위해 전체 동시 실행은 LINK_WORKERS개,
    같은 도메인은 LINK_PER_DOMAIN개까지로 제한하고, 같은 도메인 요청
    시작 사이에는 domain_interval초 이상 간격을 둔다. 403/429를 받은
    도메인은 이번 실행에서 더 이상 요청하지 않는다(우회 시도 없음).
    """
    if not targets:
        return {}
    started = clock()
    effective_workers = max(1, min(workers, LINK_WORKERS))
    semaphores: dict[str, threading.Semaphore] = {}
    last_start: dict[str, float] = {}
    blocked_domains: set[str] = set()
    state_lock = threading.Lock()

    def host_of(url: str) -> str:
        return urlsplit(url).netloc.lower() or url

    def domain_semaphore(host: str) -> threading.Semaphore:
        with state_lock:
            return semaphores.setdefault(
                host, threading.Semaphore(LINK_PER_DOMAIN))

    def fetch_one(entry: tuple[int, dict]) -> tuple[int, str, str]:
        index, item = entry
        url = item["url"]
        host = host_of(url)
        with domain_semaphore(host):
            with state_lock:
                if host in blocked_domains:
                    return index, "", f"도메인 차단으로 건너뜀 ({host})"
                prev = last_start.get(host)
                wait = (prev + domain_interval - clock()
                        if prev is not None else 0.0)
                # 간격 대기는 도메인 슬롯을 잡은 채로 해야 다음 요청과
                # 시작 간격이 보장된다. 시작 시각을 먼저 예약한다.
                start_at = clock() + max(0.0, wait)
                last_start[host] = start_at
            if wait > 0:
                sleep_fn(wait)
            try:
                body = fetch_link(url) or ""
                item["robots_blocked"] = False
                return index, body, ""
            except crawler.RobotsDisallowedError as e:
                # robots로 막힌 항목은 억지로 채우지 않고 직접 확인 필요로 남긴다.
                item["robots_blocked"] = True
                return index, "", str(e)
            except Exception as e:  # noqa: BLE001 - 차단 등은 우회 없이 기록만
                status = _blocked_status(e)
                if status:
                    with state_lock:
                        blocked_domains.add(host)
                    log(f"[enrich] {host} {status} 응답, "
                        f"이번 실행에서 이 도메인은 더 이상 요청하지 않음")
                return index, "", str(e)

    bodies: dict[int, str] = {}
    succeeded = failed = skipped = 0
    with ThreadPoolExecutor(max_workers=effective_workers) as pool:
        futures = [pool.submit(fetch_one, entry) for entry in targets]
        for future in as_completed(futures):
            index, body, error = future.result()
            bodies[index] = body
            if error.startswith("도메인 차단으로 건너뜀"):
                skipped += 1
            elif error:
                failed += 1
                url = dict(targets)[index]["url"]
                log(f"[enrich] 링크 분석 실패 {url[:80]}: {error}")
            elif body:
                succeeded += 1
            else:
                failed += 1
    log(f"[enrich] 링크 병렬 fetch {len(targets)}건: 성공 {succeeded}건, "
        f"실패 {failed}건, 도메인 차단으로 건너뜀 {skipped}건, "
        f"소요 {clock() - started:.1f}초 "
        f"(동시 {effective_workers}개, 도메인당 {LINK_PER_DOMAIN}개, "
        f"도메인 간격 {domain_interval:.0f}초)")
    return bodies


def estimate_capacity(remaining_seconds: float, avg_seconds: float) -> int:
    """평균 처리 시간 기준 남은 예산 안에 처리 가능한 건수 추정."""
    if avg_seconds <= 0:
        return 0
    return max(0, int(remaining_seconds // avg_seconds))


def enrich_items(items: list[dict], infer, today: date,
                 limit: int = 80, fetch_link=None,
                 link_limit: int = LINK_FETCH_LIMIT,
                 deadline: float | None = None,
                 clock=time.monotonic,
                 link_workers: int = LINK_WORKERS,
                 link_domain_interval: float = LINK_DOMAIN_INTERVAL,
                 sleep_fn=time.sleep) -> tuple[int, int]:
    """빈 칸 있는 항목을 분석해 채운다. (분석 건수, 채워진 필드 수) 반환.

    fetch_link(url)->본문 텍스트가 주어지면, 내용이 부족한 항목들의 원본
    링크를 추론 전에 병렬로 열어 경품/날짜 키워드 발췌를 content에 병합하고,
    규칙으로 찾을 수 있는 값은 모델 없이 먼저 채운다. 링크 확인은
    link_checked_at으로 기록해 LINK_RETRY_DAYS 안에는 같은 링크를 다시
    열지 않는다. 추론은 CPU 모델이라 순차로 돈다.

    deadline(clock 기준 시각)이 있으면 항목별 평균 처리 시간으로 남은
    처리 가능 건수를 추정해, 다음 항목이 예산을 넘길 것 같으면 새 항목을
    시작하지 않고 멈춘다. 멈춘 지점 뒤 항목은 semantic_hash/link_checked_at을
    건드리지 않으므로 다음 실행에서 그대로 이어서 처리된다.
    """
    # 1) 대상 선정: 원래 순서를 유지해 limit건까지
    selected: list[tuple[int, dict, bool, bool]] = []  # index, item, hash_changed, link_due
    overflow = 0
    for index, item in enumerate(items):
        if not _is_target(item, today, fetch_link):
            continue
        if len(selected) >= limit:
            overflow += 1
            continue
        selected.append((index, item,
                         item.get("semantic_hash") != semantic_hash(item),
                         bool(fetch_link) and needs_link_fetch(item, today)))
    if overflow:
        log(f"[enrich] 분석 상한 {limit}건 도달, "
            f"남은 대상 {overflow}건은 다음 실행에서 처리")

    # 2) 링크 본문 병렬 prefetch (추론 전에 미리 채움)
    link_targets = [(index, item) for index, item, _, link_due in selected
                    if link_due][:link_limit]
    bodies = prefetch_link_bodies(link_targets, fetch_link,
                                  workers=link_workers, clock=clock,
                                  domain_interval=link_domain_interval,
                                  sleep_fn=sleep_fn) \
        if link_targets else {}

    # 3) 순차 추론 + 동적 시간 관리
    checked = filled = 0
    durations: list[float] = []
    for pos, (index, item, hash_changed, link_due) in enumerate(selected):
        if deadline is not None:
            now = clock()
            avg = sum(durations) / len(durations) if durations else 0.0
            # 평균 처리 시간으로 다음 항목이 예산 안에 끝날지 추정한다.
            # 첫 항목은 평균이 없으므로 마감 시각 자체만 본다.
            if now >= deadline or (avg and now + avg > deadline):
                remaining = len(selected) - pos + overflow
                capacity = estimate_capacity(deadline - now, avg)
                log(f"[enrich] 시간 예산 초과 예상으로 중단, 분석 {checked}건 처리 "
                    f"(평균 {avg:.1f}초/건, 남은 예산 {max(0.0, deadline - now):.0f}초, "
                    f"예상 처리 가능 {capacity}건), "
                    f"남은 대상 {remaining}건은 다음 실행에서 처리")
                break
        item_started = clock()
        checked += 1
        content_changed = False
        if index in bodies:
            item["link_checked_at"] = today.isoformat()
            body = bodies[index]
            if body:
                excerpt = crawler.content_excerpt(body, crawler.CONTENT_MAX_CHARS)
                merged = crawler.merge_content_text(
                    item.get("content", ""), excerpt, crawler.CONTENT_MAX_CHARS)
                description, content = crawler.trim_description_content(
                    item.get("description", ""), merged)
                if content != (item.get("content") or ""):
                    content_changed = True
                item["description"], item["content"] = description, content
                filled += apply_rule_extraction(item, body, today)
        if (not missing_fields(item) and not needs_search_tags(item)
                and not needs_event_judgment(item)):
            item["semantic_hash"] = semantic_hash(item)
            item["semantic_checked_at"] = today.isoformat()
            durations.append(clock() - item_started)
            continue
        if (not hash_changed and not content_changed
                and not needs_search_tags(item)
                and not needs_event_judgment(item)):
            # 링크만 확인하러 온 항목인데 새 본문이 없으면 모델을 다시 돌리지 않는다.
            durations.append(clock() - item_started)
            continue
        try:
            raw = infer(item, today)
        except Exception as e:  # noqa: BLE001 - 한 항목 실패해도 계속
            log(f"[enrich] 추론 실패 ({item.get('guid')}): {e}")
            durations.append(clock() - item_started)
            continue
        result = parse_model_json(raw)
        accepted = validate_result(result, item, today) if result else {}
        if "is_event" not in accepted:
            is_event, signals = crawler.judge_is_event(item)
            accepted["is_event"] = is_event
            accepted["event_signals"] = signals
        for field, value in accepted.items():
            item[field] = value
            if field not in ("is_event", "event_signals"):
                filled += 1
        if accepted.get("prize_name"):
            item["prize"] = accepted["prize_name"]
        if accepted:
            item["updated_at"] = today.isoformat()
            log(f"[enrich] {item.get('title', '')[:40]} -> {accepted}")
        item["semantic_hash"] = semantic_hash(item)
        item["search_tags_hash"] = semantic_hash(item)
        item["event_judged_hash"] = semantic_hash(item)
        item["semantic_checked_at"] = today.isoformat()
        durations.append(clock() - item_started)
        if deadline is not None and pos + 1 < len(selected) and checked % 10 == 0:
            avg = sum(durations) / len(durations)
            remaining_seconds = deadline - clock()
            log(f"[enrich] 진행 {checked}/{len(selected)}건, 평균 {avg:.1f}초/건, "
                f"남은 예산 {max(0.0, remaining_seconds):.0f}초, "
                f"예상 처리 가능 {estimate_capacity(remaining_seconds, avg)}건")
    return checked, filled


def feed_has_stale_placeholder(rss_path: Path) -> bool:
    """라이브 피드에 옛 빈 값 표시("미정")가 남아 있는지."""
    try:
        return "미정" in rss_path.read_text(encoding="utf-8")
    except OSError:
        return False


def fill_stats(items: list[dict]) -> dict:
    stats = {f: sum(1 for i in items if i.get(f)) for f in FIELDS}
    stats["search_tags"] = sum(1 for i in items if i.get("search_tags"))
    stats["is_event"] = sum(1 for i in items if i.get("is_event") is True)
    stats["non_event"] = sum(1 for i in items if i.get("is_event") is False)
    return stats


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="DropRadar 의미분석 보강기")
    parser.add_argument("--limit", type=int, default=80)
    parser.add_argument("--link-limit", type=int, default=None,
                        help="실행당 원본 링크 fetch 상한 (기본: --limit과 동일)")
    parser.add_argument("--link-workers", type=int, default=LINK_WORKERS,
                        help="원본 링크 병렬 fetch 동시 실행 수")
    parser.add_argument("--time-budget-minutes", type=float,
                        default=TIME_BUDGET_SECONDS / 60,
                        help="이 시간이 지나면 새 항목 분석을 시작하지 않음")
    parser.add_argument("--today", default=None, help="기준 날짜 YYYY-MM-DD")
    parser.add_argument("--model-path", default=None)
    parser.add_argument("--dry-run", action="store_true",
                        help="분석 대상만 세고 모델을 돌리지 않음")
    args = parser.parse_args(argv)
    # 모델 다운로드/로딩 시간까지 포함해 실행 시작부터 예산을 잰다.
    deadline = time.monotonic() + args.time_budget_minutes * 60
    link_limit = args.limit if args.link_limit is None else args.link_limit

    today = crawler.parse_date(args.today) if args.today else datetime.now(crawler.KST).date()
    now = datetime.now(crawler.KST)
    config = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    data_path = ROOT / "docs" / "data.json"
    archive = json.loads(data_path.read_text(encoding="utf-8"))
    items = [crawler.ensure_item_fields(i) for i in archive.get("items", [])]

    before = fill_stats(items)
    targets = [i for i in items if needs_enrichment(i, today)]
    link_targets = [i for i in items if needs_link_fetch(i, today)]
    log(f"[enrich] 전체 {len(items)}건, 분석 대상 {len(targets)}건"
        f"(링크 분석 대상 {len(link_targets)}건), 채움 {before}")
    stale_feed = feed_has_stale_placeholder(ROOT / "docs" / "rss.xml")
    feed_before = crawler.feed_guids(items, today)
    if args.dry_run:
        return 0
    if not targets:
        if stale_feed:
            # 분석할 게 없어도 옛 "미정" 표시는 "추적중"으로 재생성한다.
            log("[enrich] 피드에 옛 빈 값 표시가 남아 있어 재생성")
            crawler.write_outputs(items, config, now)
        return 0

    model = LocalModel(ensure_model(args.model_path))
    checked, filled = enrich_items(items, model, today, limit=args.limit,
                                   fetch_link=fetch_link_content,
                                   link_limit=link_limit, deadline=deadline,
                                   link_workers=args.link_workers)
    after = fill_stats(items)
    log(f"[enrich] 분석 {checked}건, 채워진 필드 {filled}개, 채움 {before} -> {after}")

    # 채워진 필드가 없어도, 분석 후 약한 항목이 피드에서 숨겨지는 등
    # 피드 포함 집합이 바뀌었으면 재생성한다.
    if filled or stale_feed or crawler.feed_guids(items, today) != feed_before:
        crawler.write_outputs(items, config, now)
    else:
        # semantic_hash만 갱신된 경우 피드는 건드리지 않고 아카이브만 저장
        archive = {"generated_at": now.isoformat(),
                   "count": len(items), "items": crawler.sort_items(items)}
        data_path.write_text(json.dumps(archive, ensure_ascii=False, indent=2),
                             encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())

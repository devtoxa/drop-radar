#!/usr/bin/env python3
"""DropRadar 경품 이벤트 RSS 수집기.

구글 뉴스·빙 뉴스 검색 RSS를 주력으로, 정상 동작하는 다나와 이벤트를 함께 모아
docs/rss.xml, docs/feeds/<category>.xml, docs/data.json 을 생성한다.
(컴퓨존·퀘이사존 파서는 남아 있지만 config에서 비활성화돼 있다.)
Python 표준 라이브러리만 사용한다.

업데이트 규칙:
- 누적이 아니라 업데이트 방식. 이미 있는 이벤트가 다시 수집되면 새 항목을
  쌓지 않고 기존 항목을 제자리에서 수정한다(guid/first_seen 고정).
- 개수 제한 없음. guid 고정, pubDate는 처음 발견한 날짜(first_seen)로 고정.
- RSS 포함 조건: 오늘 <= (당첨 발표일 또는 마감일) + 14일.
  날짜가 전혀 없으면 처음 발견 후 14일까지만 포함.
- 전체 기록은 docs/data.json 아카이브에 계속 보관한다.
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import html
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
KST = timezone(timedelta(hours=9))
USER_AGENT = "DropRadar/1.0 (personal RSS aggregator; +https://github.com/devtoxa/drop_radar)"
RETENTION_DAYS = 14
EMPTY_DISPLAY = "추적중"  # 크롤링 가능하지만 아직 못 찾은 빈 값 표시 (? 표시)
ROBOTS_DISPLAY = "직접 확인 필요"  # robots.txt로 막힌 항목의 빈 값 표시 (! 직접 확인 필요)
ROBOTS_UA = "DropRadar"
# 의미분석 입력용으로 저장하는 수집 내용의 길이 제한.
# 공개 저장소 docs/data.json에 들어가므로 description+content 합쳐서 짧게 둔다.
DESCRIPTION_MAX_CHARS = 300
CONTENT_MAX_CHARS = 800  # description과 합친 상한
DROPRADAR_NS = "https://devtoxa.github.io/drop_radar/ns"
ATOM_NS = "http://www.w3.org/2005/Atom"
ET.register_namespace("dropradar", DROPRADAR_NS)
ET.register_namespace("atom", ATOM_NS)

CATEGORIES = {
    "pc-it": "PC/IT",
    "home-digital": "가전·디지털",
    "life-food": "생활·식품",
    "travel": "여행·숙박",
    "auto": "자동차·모빌리티",
    "culture": "문화·티켓",
    "beauty-fashion": "뷰티·패션",
    "etc": "기타",
}

CATEGORY_KEYWORDS = [
    ("auto", ["자동차", "차량", "전기차", "타이어", "주유", "모빌리티", "킥보드", "자전거"]),
    ("travel", ["항공권", "호텔", "숙박", "여행", "리조트", "펜션", "캠핑", "제주도", "해외여행"]),
    ("beauty-fashion", ["화장품", "뷰티", "향수", "립스틱", "패션", "의류", "신발", "가방", "스킨케어"]),
    ("culture", ["영화", "공연", "콘서트", "뮤지컬", "티켓", "전시", "도서", "게임기", "플레이스테이션", "닌텐도", "엑스박스"]),
    ("life-food", ["커피", "치킨", "맘스터치", "스타벅스", "배달", "식품", "음료", "맥주", "과자", "마트", "편의점"]),  # 상품권/기프티콘은 경품 형태라 카테고리 근거로 쓰지 않는다
    ("home-digital", ["TV", "냉장고", "세탁기", "에어컨", "청소기", "스마트폰", "휴대폰", "노트북", "태블릿", "워치", "이어폰", "헤드폰", "카메라", "가전"]),
    ("pc-it", ["그래픽카드", "키보드", "마우스", "모니터", "SSD", "메모리", "메인보드", "CPU", "케이스", "쿨러", "파워", "게이밍", "PC", "컴퓨터", "노트북", "공유기", "헤드셋"]),
]

EXCLUDE_PATTERNS = [
    r"당첨자\s*발표",
    r"당첨\s*(안내|명단|결과)",
    r"이벤트\s*종료",
    r"종료된\s*이벤트",
    r"이벤트.{0,10}중단",
    r"당첨자.{0,10}선정",
    r"채용",
    r"공모전",
    r"입찰",
    r"설명회",
]
PRIZE_SIGNALS = ["경품", "추첨", "응모", "증정", "당첨", "선물", "룰렛", "퀴즈", "댓글", "설문", "구매왕", "후기", "래플", "이벤트"]
SALE_ONLY = ["특가", "할인", "세일", "프로모션", "기획전", "창고대방출", "적립"]
# 상품명(또는 상품명 리스트)이 나올 가능성이 있는 강한 경품 신호.
# "이벤트/행사" 같은 일반어만으로는 피드에 올리지 않는다.
STRONG_PRIZE_SIGNALS = ["경품", "추첨", "응모", "증정", "당첨", "선물", "룰렛", "래플"]
# 제목/설명에 있으면 상품명을 뽑을 수 있을 것으로 보는 상품 후보어.
# 호텔/TV처럼 브랜드명과 겹치는 단어는 넣지 않는다.
PRODUCT_CANDIDATE_KEYWORDS = [
    "상품권", "쿠폰", "포인트", "기프티콘", "네이버페이", "페이백", "캐시백",
    "적립금", "마일리지", "항공권", "숙박권", "입장권", "관람권", "교환권",
    "이용권", "그래픽카드", "키보드", "마우스", "모니터", "SSD", "노트북",
    "태블릿", "스마트폰", "이어폰", "헤드폰", "헤드셋", "케이스", "쿨러",
    "냉장고", "세탁기", "에어컨", "청소기", "자동차", "전기차", "커피",
    "치킨", "화장품", "향수", "캐리어", "메신저백", "스팀월렛", "럭키박스",
    "온누리", "아이패드", "에어팟", "갤럭시", "아이폰", "플레이스테이션",
    "닌텐도", "엑스박스", "사은품",
]


# ---------------------------------------------------------------- 유틸

def log(msg: str) -> None:
    print(msg, flush=True)


def clean_text(raw: str) -> str:
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw or "", flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


# 본문 발췌에서 찾을 신호: 날짜 표기와 기간/경품/발표 키워드.
_EXCERPT_KEYWORD_RE = re.compile(
    r"\d{4}\s*[.\-/년]\s*\d{1,2}\s*[.\-/월]\s*\d{1,2}"
    r"|\d{1,2}\s*월\s*\d{1,2}\s*일"
    r"|응모\s*기간|참여\s*기간|이벤트\s*기간|행사\s*기간|진행\s*기간"
    r"|당첨자?\s*발표|발표일|마감|경품|증정|추첨|응모|당첨"
)


def content_excerpt(text: str, max_chars: int = CONTENT_MAX_CHARS) -> str:
    """본문에서 날짜/경품 키워드 주변만 발췌한다 (의미분석 입력용).

    전체 본문을 저장하지 않고 신호 주변 구간만 이어 붙여 max_chars 이내로
    줄인다. 키워드가 없으면 빈 문자열.
    """
    text = re.sub(r"\s+", " ", text or "").strip()
    if not text or max_chars <= 0:
        return ""
    windows: list[tuple[int, int]] = []
    for m in _EXCERPT_KEYWORD_RE.finditer(text):
        start = max(0, m.start() - 90)
        end = min(len(text), m.end() + 90)
        if windows and start <= windows[-1][1]:
            windows[-1] = (windows[-1][0], max(windows[-1][1], end))
        else:
            windows.append((start, end))
    parts: list[str] = []
    total = 0
    for start, end in windows:
        part = text[start:end].strip()
        if not part or any(part in kept for kept in parts):
            continue
        sep = 3 if parts else 0  # " … "
        if total + sep + len(part) > max_chars:
            room = max_chars - total - sep
            if room >= 40:  # 너무 짧게 잘린 조각은 버린다
                parts.append(part[:room].rstrip())
            break
        parts.append(part)
        total += sep + len(part)
    return " … ".join(parts)


def trim_description_content(description: str, content: str) -> tuple[str, str]:
    """description/content를 정리하고 합쳐서 CONTENT_MAX_CHARS 이내로 줄인다."""
    description = re.sub(r"\s+", " ", description or "").strip()[:DESCRIPTION_MAX_CHARS]
    content = re.sub(r"\s+", " ", content or "").strip()
    room = max(0, CONTENT_MAX_CHARS - len(description))
    return description, content[:room].rstrip()


def merge_content_text(existing: str, new: str, max_chars: int) -> str:
    """두 내용 텍스트를 합집합으로 병합한다 (중복 조각 제거, 길이 제한 유지)."""
    parts: list[str] = []
    for text in (existing or "", new or ""):
        for part in text.split(" … "):
            part = part.strip()
            if not part:
                continue
            if any(part in kept for kept in parts):
                continue
            parts = [kept for kept in parts if kept not in part]
            parts.append(part)
    merged = " … ".join(parts)
    return merged[:max_chars].rstrip() if max_chars > 0 else ""


class RobotsDisallowedError(Exception):
    """robots.txt가 우리 User-Agent(또는 *)에 대해 경로를 막은 경우."""


_robots_cache: dict[str, urllib.robotparser.RobotFileParser | None] = {}


def _fetch_robots_text(robots_url: str, timeout: int = 10) -> tuple[int, str]:
    """robots.txt를 가져온다. (상태 코드, 본문) 반환, 네트워크 오류는 예외."""
    req = urllib.request.Request(
        robots_url, headers={"User-Agent": USER_AGENT,
                             "Accept-Language": "ko-KR,ko;q=0.9"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, ""


def is_google_news_rss_feed(url: str) -> bool:
    """구글 뉴스 검색 RSS 피드 경로인지.

    RSS 피드는 구독해 읽으라고 공개된 경로라 robots.txt 검사에서
    예외로 둔다. 예외는 이 피드 경로에만 한정하고, 기사 원본 링크
    (news.google.com/rss/articles/... 등)와 다른 사이트 크롤링은
    계속 robots.txt를 준수한다.
    """
    parts = urllib.parse.urlsplit(url)
    return (parts.scheme == "https"
            and parts.hostname == "news.google.com"
            and parts.path.rstrip("/") == "/rss/search")


def robots_allows(url: str) -> bool:
    """대상 사이트 robots.txt가 이 경로의 크롤링을 허용하는지.

    - 우리 User-Agent(DropRadar) 규칙을 먼저 보고, 없으면 * 규칙을 따른다
      (urllib.robotparser가 처리).
    - robots.txt가 없으면(404/410) 제한 없음으로 본다.
    - 401/403이면 전체 금지로 본다.
    - 네트워크 오류/5xx 등 못 읽으면 보수적으로 금지로 본다.
    - 구글 뉴스 검색 RSS 피드 경로는 읽으라고 공개된 피드라 예외로
      허용한다(is_google_news_rss_feed). 기사 원본 링크는 예외가 아니다.
    결과는 호스트별로 캐시한다. 차단은 우회하지 않는다.
    """
    if is_google_news_rss_feed(url):
        return True
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return False
    origin = f"{parts.scheme}://{parts.netloc}"
    if origin not in _robots_cache:
        parser: urllib.robotparser.RobotFileParser | None = None
        try:
            status, text = _fetch_robots_text(origin + "/robots.txt")
        except Exception:  # noqa: BLE001 - 못 읽으면 보수적으로 금지
            status, text = 0, ""
        if status == 200:
            parser = urllib.robotparser.RobotFileParser()
            parser.parse(text.splitlines())
        elif status in (404, 410):
            parser = urllib.robotparser.RobotFileParser()
            parser.parse([])  # 제한 없음
        # 그 외(401/403/5xx/네트워크 오류)는 parser=None -> 전체 금지
        _robots_cache[origin] = parser
    parser = _robots_cache[origin]
    if parser is None:
        return False
    return parser.can_fetch(ROBOTS_UA, url)


def fetch(url: str, delay: float = 0.4, timeout: int = 20) -> str:
    """URL을 가져와 문자열로 반환. robots.txt 금지 경로와 403 등 차단은
    우회하지 않고 예외를 던진다."""
    if not robots_allows(url):
        raise RobotsDisallowedError(f"robots.txt 금지 경로: {url}")
    if delay:
        time.sleep(delay)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Language": "ko-KR,ko;q=0.9"})
    last_err = None
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                charset = resp.headers.get_content_charset()
                if not charset:
                    m = re.search(rb'charset=["\']?([\w-]+)', raw[:4096], re.I)
                    charset = m.group(1).decode() if m else "utf-8"
                return raw.decode(charset, errors="replace")
        except urllib.error.HTTPError as e:
            if e.code < 500:
                raise
            last_err = e
        except (urllib.error.URLError, TimeoutError) as e:
            last_err = e
        time.sleep(1.0)
    raise last_err  # type: ignore[misc]


DATE_RE = re.compile(r"(20\d{2})[.\-/년]\s*(\d{1,2})[.\-/월]\s*(\d{1,2})")


def parse_date(text: str | None) -> date | None:
    if not text:
        return None
    m = DATE_RE.search(text)
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def parse_period(text: str) -> tuple[date | None, date | None]:
    dates = [parse_date(m.group(0)) for m in DATE_RE.finditer(text or "")]
    dates = [d for d in dates if d]
    if len(dates) >= 2:
        return dates[0], dates[1]
    if len(dates) == 1:
        return None, dates[0]
    return None, None


def parse_korean_date(text: str, today: date) -> date | None:
    """'12월 30일', '2027년 1월 4일 이후' 같은 표기를 해석한다."""
    d = parse_date(text)
    if d:
        return d
    m = re.search(r"(\d{1,2})월\s*(\d{1,2})일", text or "")
    if not m:
        return None
    month, day = int(m.group(1)), int(m.group(2))
    try:
        candidate = date(today.year, month, day)
    except ValueError:
        return None
    # 연말에 다음 해 1월 날짜가 나오면 다음 해로 본다.
    if candidate < today - timedelta(days=180):
        candidate = date(today.year + 1, month, day)
    return candidate


# 날짜 토큰: 2026-12-24 / 2026.12.24 / 2026년 12월 24일 / 12월 24일 / 12/24
DATE_TOKEN = (
    r"(?:20\d{2}[.\-/년]\s*\d{1,2}[.\-/월]\s*\d{1,2}일?"
    r"|\d{1,2}월\s*\d{1,2}일"
    r"|\d{1,2}/\d{1,2})"
)


def parse_date_token(token: str, today: date) -> date | None:
    token = token.strip()
    d = parse_date(token)
    if d:
        return d
    d = parse_korean_date(token, today)
    if d:
        return d
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})", token)
    if m:
        return parse_korean_date(f"{m.group(1)}월 {m.group(2)}일", today)
    return None


def extract_event_dates(text: str, today: date) -> tuple[date | None, date | None, date | None]:
    """텍스트에서 (시작일, 종료일, 발표일)을 문맥 패턴으로만 추출한다.

    날짜를 추정해 만들지 않는다. 문맥(기간/마감/발표 등)이 없는 맨 날짜는
    기사 발행일일 수 있어 무시한다.
    """
    text = re.sub(r"\s+", " ", text or "")
    start = end = announce = None

    # 발표일: "당첨자 발표 12월 28일", "발표일: 2026-12-28", "12월 28일 발표"
    m = re.search(r"(?:당첨자?\s*발표|발표일|당첨\s*안내)\s*[:：]?\s*(" + DATE_TOKEN + r")", text)
    if not m:
        m = re.search(r"(" + DATE_TOKEN + r")\s*(?:에\s*)?(?:당첨자?\s*)?발표", text)
    if m:
        announce = parse_date_token(m.group(1), today)

    # 기간 범위: "12월 18일 ~ 12월 24일", "12/18부터 12/24까지", "2026-12-18 - 2026-12-24"
    m = re.search(
        r"(" + DATE_TOKEN + r")\s*(?:부터)?\s*[~～\-–]\s*(" + DATE_TOKEN + r")", text)
    if not m:
        m = re.search(r"(" + DATE_TOKEN + r")\s*부터\s*(" + DATE_TOKEN + r")\s*까지", text)
    if m:
        start = parse_date_token(m.group(1), today)
        end = parse_date_token(m.group(2), today)
        if start and end and end < start:
            try:
                end = date(end.year + 1, end.month, end.day)
            except ValueError:
                end = None

    # 종료일만: "~12월 24일까지", "마감 12월 24일", "응모기간 ... 12월 24일"
    if end is None:
        m = re.search(r"(" + DATE_TOKEN + r")\s*까지", text)
        if not m:
            m = re.search(r"(?:마감|종료|응모\s*기간|참여\s*기간|이벤트\s*기간)[^0-9]{0,12}(" + DATE_TOKEN + r")", text)
        if m:
            cand = parse_date_token(m.group(1), today)
            if cand and cand != announce:
                end = cand

    # 시작일만: "12월 18일부터", "시작 12월 18일"
    if start is None:
        m = re.search(r"(" + DATE_TOKEN + r")\s*부터", text)
        if not m:
            m = re.search(r"(?:시작일|개시일)\s*[:：]?\s*(" + DATE_TOKEN + r")", text)
        if m:
            cand = parse_date_token(m.group(1), today)
            if cand and cand != announce and cand != end:
                start = cand
    # 일 단위 표기: "16~20일", "28일까지" (월 생략 시 이번 달, 지났으면 다음 달)
    def day_only(day: int) -> date | None:
        if not 1 <= day <= 31:
            return None
        year, month = today.year, today.month
        if day < today.day:
            month += 1
            if month > 12:
                year, month = year + 1, 1
        try:
            return date(year, month, day)
        except ValueError:
            return None

    if start is None and end is None:
        m = re.search(r"(?<![0-9월])(\d{1,2})\s*[~～]\s*(\d{1,2})일", text)
        if m:
            d1, d2 = int(m.group(1)), int(m.group(2))
            try:
                cand_start = date(today.year, today.month, d1)
                cand_end = date(today.year, today.month, d2)
            except ValueError:
                cand_start = cand_end = None
            if cand_start and cand_end:
                if cand_end < today:  # 이미 끝난 범위면 다음 달 행사로 본다
                    cand_start, cand_end = day_only(d1), day_only(d2)
                start, end = cand_start, cand_end
    if end is None:
        m = re.search(r"(?<![0-9월])(\d{1,2})일까지", text)
        if m:
            cand = day_only(int(m.group(1)))
            if cand and cand != announce:
                end = cand
    return start, end, announce


def extract_prize_name(text: str) -> str:
    """본문에서 경품명을 문맥 패턴으로만 추출한다. 못 찾으면 빈 문자열."""
    text = re.sub(r"\s+", " ", text or "")
    m = re.search(r"경품\s*[:：]\s*(.+?)(?:응모\s*기간|참여\s*기간|이벤트\s*기간|당첨자|자세한|참여\s*방법|$)", text)
    if m:
        prize = m.group(1).strip(" .·ㆍ")[:200]
        if len(prize) >= 2:
            return prize
    m = re.search(r"([가-힣A-Za-z0-9][가-힣A-Za-z0-9 ,·/()\-]{1,50}?)(?:을|를)?\s*경품으로\s*(?:증정|제공|드립니다|준비)", text)
    if m:
        return m.group(1).strip()[:200]
    return ""


def normalize_url(url: str) -> str:
    parts = urllib.parse.urlsplit(url.strip())
    query = urllib.parse.parse_qsl(parts.query)
    keep = [(k, v) for k, v in query if k.lower() in ("eventno", "no", "id", "seq")]
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc.lower(), parts.path.rstrip("/") or "/", urllib.parse.urlencode(keep), ""))


def make_guid(source: str, source_id: str, url: str) -> str:
    if source_id:
        return f"{source}:{source_id}"
    digest = hashlib.sha1(normalize_url(url).encode()).hexdigest()[:16]
    return f"{source}:{digest}"


def classify(title: str, prize: str, default: str = "etc") -> str:
    # 제목이 카테고리의 주 근거다. 경품이 상품권/음식이어도 PC 제품
    # 룰렛 같은 이벤트가 생활·식품으로 새지 않게 제목 가중치를 높이고,
    # 구조화된 소스의 기본 카테고리(danawa=pc-it)에도 작은 가점을 준다.
    best, best_score = default, 1 if default != "etc" else 0
    title_l, prize_l = title.lower(), (prize or "").lower()
    for slug, keywords in CATEGORY_KEYWORDS:
        score = (2 * sum(1 for kw in keywords if kw.lower() in title_l)
                 + sum(1 for kw in keywords if kw.lower() in prize_l))
        if slug == default:
            score += 1
        if score > best_score:
            best, best_score = slug, score
    return best


# 경품명이 아니라 참여 방식·행사 이름인 값. 의미분석이 잘못 채운 경우
# 아카이브 정리 단계에서 비워 다음 분석에서 다시 채우게 한다.
BAD_PRIZE_RE = re.compile(
    r"^(퀴즈|댓글|응원|설문|추첨|응모|증정|당첨|경품|선물|이벤트|행사|상품|혜택)$"
    r"|댓글\s*이벤트|응원\s*댓글|감사제|어워드|페스타$")


def is_bad_prize_name(prize: str) -> bool:
    return bool(prize and BAD_PRIZE_RE.search(prize.strip()))


def make_tags(title: str, extra: str = "") -> list[str]:
    text = f"{title} {extra}"
    tags = []
    if re.search(r"구매왕|구매\s*후|구매후기|구매자|구매\s*인증|결제", text):
        tags.append("구매필요")
    if "체험단" in text:
        tags.append("체험단")
    if "후기" in text and "구매필요" not in tags:
        tags.append("후기")
    for kw in ["퀴즈", "댓글", "룰렛", "설문", "래플"]:
        if kw in text:
            tags.append(kw)
    return tags


def is_excluded(title: str) -> bool:
    for pat in EXCLUDE_PATTERNS:
        if re.search(pat, title):
            return True
    # 단순 특가/할인: 경품 신호가 없으면 제외
    if any(kw in title for kw in SALE_ONLY) and not any(
        kw in title for kw in ["경품", "추첨", "응모", "증정", "당첨", "선물", "구매왕", "후기"]
    ):
        return True
    return False


def has_prize_potential(title: str, description: str = "", prize: str = "") -> bool:
    """상품명(리스트)이 나올 수 있는 항목인지 판단한다.

    이미 상품명이 있거나, 강한 경품 신호(경품/추첨/응모/증정 등)나
    상품 후보어(상품권/쿠폰/노트북 등)가 제목·설명에 있으면 통과.
    "감사 이벤트", "특별 행사"처럼 일반어만 있으면 통과하지 못한다.
    """
    if (prize or "").strip():
        return True
    text = f"{title or ''} {description or ''}"
    if any(s in text for s in STRONG_PRIZE_SIGNALS):
        return True
    return any(kw in text for kw in PRODUCT_CANDIDATE_KEYWORDS)


PLACEHOLDER_PRIZE_NAMES = {"추적중", "직접 확인 필요", "확인 필요", "미정"}


def actual_prize_name(item: dict) -> str:
    """실제로 확인된 상품명만 반환한다(빈 값·표시용 자리표시자는 제외)."""
    for field in ("prize_name", "prize"):
        value = str(item.get(field) or "").strip()
        if value and value not in PLACEHOLDER_PRIZE_NAMES:
            return value
    return ""


def has_actual_prize(item: dict) -> bool:
    return bool(actual_prize_name(item))


def _semantic_analysis_attempted(item: dict) -> bool:
    return bool(
        item.get("semantic_hash")
        or item.get("semantic_checked_at")
        or item.get("search_tags_hash")
        or item.get("link_checked_at")
    )


def is_hidden_no_prize_item(item: dict) -> bool:
    """피드에서 숨길 상품명 없는 항목인지 판단한다.

    소스(다나와 포함)와 경품 신호 강약에 관계없이, 의미분석을 시도한
    뒤에도 실제 상품명이 비어 있으면 숨긴다. 아직 분석 전인 항목은
    다음 의미분석에서 상품명을 채울 기회를 주기 위해 피드에 남긴다.
    아카이브(data.json)에서는 지우지 않으므로 guid 참조는 깨지지 않고,
    나중에 상품명이 채워지면 다시 피드에 나타난다.
    """
    if has_actual_prize(item):
        return False
    return _semantic_analysis_attempted(item)


# 기존 호출부·테스트와의 호환용 이름. 기준은 위의 실제 상품명 유무다.
def is_weak_prize_item(item: dict) -> bool:
    return is_hidden_no_prize_item(item)


# ------------------------------------------------ 실제 응모 이벤트 판정
# 경품 키워드만 있는 단순 기사(행사 보도·제품 소개·기부 소식 등)를
# 실제 응모 가능한 이벤트와 구분한다. 의미분석(Qwen)의 is_event 판정과
# 아래 규칙 기반 신호를 결합하고, 응모 신호가 전혀 없으면 보수적으로
# 이벤트가 아닌 것으로 본다.

STRUCTURED_EVENT_SOURCES = {"danawa", "quasarzone", "compuzone"}

# 실제 응모/참여 방법이 적혀 있다는 신호
ENTRY_METHOD_PATTERNS = [
    r"응모\s*(방법|하기|하면|하세요|기간|페이지|링크)",
    r"신청\s*(방법|하면|하세요|기간|페이지)",
    r"참여\s*(방법|하면|하세요|기간|페이지|링크)",
    r"댓글\s*(을|를)?\s*(남기|달|작성)",
    r"퀴즈\s*(풀|정답|맞히|맞추)",
    r"설문\s*(조사)?\s*(참여|응답|하면)",
    r"출석\s*(체크|이벤트|하면)",
    r"투표\s*(하면|참여|이벤트)",
    r"후기\s*(를)?\s*(남기|작성|올리)",
    r"구매\s*후기",
    r"룰렛\s*(을|를)?\s*(돌리|돌려|참여)",
    r"즉석\s*복권|스크래치\s*(쿠폰|카드)",
    r"선착순\s*(증정|지급|제공)",
    r"이벤트\s*페이지|응모\s*페이지|참여\s*링크|신청\s*링크",
    r"홈페이지\s*(에서|를\s*통해)\s*(응모|신청|참여)",
    r"앱\s*(에서|을\s*통해)\s*(응모|신청|참여|출석)",
    r"(응모|신청|참여)해\s*(주세요|보세요)",
    r"남기면\s*.{0,20}(추첨|증정|지급|드립니다)",
    r"하면\s*.{0,20}(추첨|증정|지급|드립니다|받을\s*수)",
    r"(댓글|퀴즈|설문|출석|투표)\s*이벤트",
    r"구매\s*(고객|시|하면).{0,30}(증정|추첨|경품|쿠폰)",
    r"(회원|투숙객|방문객|이용객)\s*대상.{0,20}(이벤트|추첨|증정|경품)",
    r"기부\s*(하면|시).{0,30}(선물|경품|상품권|네이버페이)",
    r"응모|신청하세요|참여하세요",
]
# 응모 기간/마감이 적혀 있다는 신호
ENTRY_PERIOD_PATTERNS = [
    r"응모\s*기간|참여\s*기간|신청\s*기간|이벤트\s*기간",
    r"\d{1,2}\s*월\s*\d{1,2}\s*일\s*(까지|마감)",
    r"\d{1,2}\s*일\s*까지",
    r"(연말|이달\s*말|이번\s*달\s*말|크리스마스)까지",
    r"마감\s*(일|은|까지)",
]
# 당첨자 발표/추첨 절차 신호
ANNOUNCE_PATTERNS = [
    r"당첨자\s*발표|당첨\s*발표|발표일",
    r"추첨\s*(을\s*통해|으로|해|하여)",
    r"당첨\s*(시|자에게|되면)",
]
# 단순 기사로 보이는 신호 (행사 보도·제품 소개·기부/정책 소식 등)
ARTICLE_ONLY_PATTERNS = [
    r"협찬",
    r"마무리|성료|성황리",
    r"\[르포\]|\(종합\)",
    r"출시|공개했다|선보였다",
    r"선정(했다|됐다|되어)",
    r"비상|초비상|쓸어담|싹쓸이|놓쳤다",
    r"매입|현금화|되찾는\s*법",
    r"봇이\s*몰려|AI가\s*대신|딸깍\s*재테크|돈\s*버는\s*게",
    r"답례품에\s*.{0,20}추가|혜택\s*확대|지역화폐로\s*지급|입장료.{0,10}올려",
    r"마케팅\s*뜬다|판로\s*확대",
    r"특전\s*공개|증정\s*일정은",
    r"모인다|찾은\s*득템",
    r"기부(이벤트|제).{0,30}(답례품|상품권\s*추가)",
    r"무성의\s*응답|골머리|비교해보니|\[현장\]|가보니|팝업\s*운영",
    r"수상|강화|전략|일상|핫뉴스|벤처|브랜드력|경쟁력\s*강화",
]
EVENT_SIGNAL_GROUPS = (
    ("entry_method", ENTRY_METHOD_PATTERNS),
    ("entry_period", ENTRY_PERIOD_PATTERNS),
    ("announce", ANNOUNCE_PATTERNS),
)
KNOWN_EVENT_SIGNALS = {name for name, _ in EVENT_SIGNAL_GROUPS} | {"event_page"}


def event_signal_text(item: dict) -> str:
    parts = [item.get("title", "")] + list(item.get("merged_titles", []))
    parts += [item.get("description", ""), item.get("content", "")]
    return re.sub(r"\s+", " ", " ".join(p for p in parts if p)).strip()


def entry_signals(item: dict) -> list[str]:
    """규칙 기반으로 찾은 실제 응모 신호 목록."""
    text = event_signal_text(item)
    signals = []
    for name, patterns in EVENT_SIGNAL_GROUPS:
        if any(re.search(p, text) for p in patterns):
            signals.append(name)
    url = (item.get("url") or "").lower()
    if re.search(r"/event[s]?[/_-]|event\.", url) and "news.google" not in url:
        signals.append("event_page")
    # 구조화된 날짜(시작+마감 또는 발표일)가 있으면 기간 신호로 본다.
    if (item.get("start_date") and item.get("end_date")) or item.get("announce_date"):
        if "entry_period" not in signals:
            signals.append("entry_period")
    return signals


def article_only_signals(item: dict) -> list[str]:
    text = event_signal_text(item)
    return [p for p in ARTICLE_ONLY_PATTERNS if re.search(p, text)]


def judge_is_event(item: dict, model_is_event=None,
                   model_signals=None) -> tuple[bool, list[str]]:
    """실제 응모 가능한 이벤트인지 판정한다. (판정, 근거 신호) 반환.

    - 다나와 등 구조화된 이벤트 게시판 소스는 이벤트로 인정한다.
    - 응모 방법 신호가 있으면 모델 판정과 무관하게 이벤트로 본다
      (실제 이벤트를 과하게 거르지 않기 위함).
    - 단순 기사 신호가 있고 응모 방법이 없으면 모델이 이벤트라고 해도
      제외한다.
    - 응모 신호가 전혀 없으면(경품 키워드만 있는 기사) 보수적으로
      이벤트가 아닌 것으로 본다. 모델 신호는 원문 근거가 확인된 것만
      규칙 신호와 합친다.
    """
    if is_trial_item(item):
        return False, []
    source_key = item.get("source_key") or str(item.get("guid", "")).split(":", 1)[0]
    if source_key in STRUCTURED_EVENT_SOURCES:
        return True, ["structured_source"]
    signals = entry_signals(item)
    for signal in model_signals or []:
        if signal in KNOWN_EVENT_SIGNALS and signal in signals:
            continue  # 원문 근거 없는 모델 신호는 채택하지 않는다
    article_only = article_only_signals(item)
    # 제목 자체가 기사형(무성의 응답·비교해보니 등)이면 본문에 응모
    # 단어가 섞여 있어도 단순 기사로 본다.
    title = item.get("title", "")
    if any(re.search(p, title) for p in ARTICLE_ONLY_PATTERNS):
        return False, signals
    if "entry_method" in signals:
        return True, signals
    if article_only:
        return False, signals
    if model_is_event is True and signals:
        return True, signals
    if model_is_event is False:
        return False, signals
    # 모델 판정이 없을 때: 기간+발표처럼 신호가 2개 이상 겹치면 인정,
    # 그 외(신호 없음/하나뿐)는 경품 키워드만 있는 기사로 보고 제외한다.
    return len(signals) >= 2, signals


def unverified_reasons(item: dict) -> list[str]:
    """의미분석 후에도 근거가 약한 항목의 미확인 사유 목록.

    실제 응모 이벤트로 판정(is_event=True)됐지만 응모 방법·기간·
    경품 근거가 부족하거나 단순 기사 신호가 섞인 경우다. robots
    차단(! 직접 확인 필요)과 추적중(?)과는 별개 상태로, 앱에서는
    "? 미확인"으로 표시한다. 구조화된 이벤트 게시판(다나와 등)과
    robots 차단 항목, 의미분석 전 항목은 미확인으로 보지 않는다.
    """
    if item.get("robots_blocked") or item.get("is_event") is not True:
        return []
    source_key = item.get("source_key") or str(item.get("guid", "")).split(":", 1)[0]
    if source_key in STRUCTURED_EVENT_SOURCES:
        return []
    signals = set(entry_signals(item)) | set(item.get("event_signals") or [])
    reasons = []
    if article_only_signals(item):
        reasons.append("article_only")
    if "entry_method" not in signals:
        reasons.append("no_entry_method")
    if "entry_period" not in signals and not item.get("end_date"):
        reasons.append("no_period")
    if not has_actual_prize(item):
        reasons.append("no_prize")
    if not signals:
        reasons.append("weak_signals")
    # 단순 기사 신호가 있거나, 응모 방법이 없으면서 기간/경품까지
    # 비어 있으면 미확인으로 본다. 근거가 충분하면 표시하지 않는다.
    if "article_only" in reasons:
        return reasons
    if "no_entry_method" in reasons and (
            "no_period" in reasons or "no_prize" in reasons
            or "weak_signals" in reasons):
        return reasons
    return []


def is_unverified_item(item: dict) -> bool:
    return bool(unverified_reasons(item))


def is_hidden_non_event_item(item: dict) -> bool:
    """실제 응모 이벤트가 아닌 항목은 피드/앱에서 숨긴다.

    아카이브에는 남겨 guid를 유지하고, 내용이 바뀌어 재판정되면
    다시 나타날 수 있다. 뉴스 소스는 의미분석 판정 전이라도 규칙
    판정(judge_is_event)을 통과하지 못하면 숨긴다. 판정 전이라는
    이유로 경품 키워드만 있는 단순 기사가 피드에 그대로 노출되는
    것을 막기 위함이다. 구조화된 이벤트 게시판(다나와 등)은 인정한다.
    """
    if item.get("is_event") is False or is_trial_item(item):
        return True
    source_key = item.get("source_key") or str(item.get("guid", "")).split(":", 1)[0]
    if source_key in STRUCTURED_EVENT_SOURCES:
        return False
    is_event, _ = judge_is_event(item, model_is_event=item.get("is_event"))
    return not is_event


def new_item(source, source_name, source_id, title, url, start=None, end=None,
             announce=None, prize="", default_category="etc", extra_tags_text="",
             description="", content=""):
    title = re.sub(r"\s*\(새 창\)\s*$", "", title).strip()
    prize = (prize or "").strip()
    description, content = trim_description_content(description, content)
    return {
        "guid": make_guid(source, source_id, url),
        "title": title,
        "event_name": title,
        "url": normalize_url(url),
        "source": source_name,
        "source_key": source,
        "start_date": start.isoformat() if start else None,
        "end_date": end.isoformat() if end else None,
        "announce_date": announce.isoformat() if announce else None,
        "prize": prize,
        "prize_name": prize,
        "category": classify(title, prize, default_category),
        "tags": make_tags(title, extra_tags_text),
        "description": description,
        "content": content,
        "merged_guids": [],
        "merged_titles": [],
        "search_tags": [],  # 의미분석이 채우는 검색용 태그 (최대 8개)
        "is_event": None,  # 실제 응모 이벤트 판정 (의미분석 전에는 None)
        "event_signals": [],
        "unverified": False,  # 의미분석 후 근거 약함 (? 미확인)
        "unverified_reasons": [],
        "robots_blocked": False,
        "updated_at": None,
    }


# ---------------------------------------------------------------- 다나와

def collect_danawa(cfg: dict, existing: dict, today: date) -> list[dict]:
    items = []
    max_pages = cfg.get("max_pages", 10)
    delay = cfg.get("delay", 0.4)
    seen_ids = set()
    for page in range(1, max_pages + 1):
        url = f"https://event.danawa.com/event/lists?pageNum={page}&status=1"
        page_html = fetch(url, delay=delay)
        rows = re.findall(r"<tr[^>]*>(.*?)</tr>", re.sub(r"<script.*?</script>", "", page_html, flags=re.S), flags=re.S)
        page_items = []
        for row in rows:
            cells = [clean_text(c) for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, flags=re.S)]
            hrefs = re.findall(r'href="(/[^"]+)"', row)
            if len(cells) < 6 or not hrefs or cells[0] == "상태":
                continue
            status, _organizer, ev_type, title, period, announce = cells[:6]
            if "진행" not in status:
                continue
            detail_url = urllib.parse.urljoin("https://event.danawa.com", hrefs[0])
            source_id = hrefs[0].strip("/")
            if source_id in seen_ids:
                continue
            seen_ids.add(source_id)
            # 체험단/체험형은 상세 페이지를 열기 전에 제외한다.
            if ev_type == "체험단" or is_trial_event_text(title):
                continue
            start, end = parse_period(period)
            item = new_item("danawa", "다나와", source_id, title, detail_url,
                            start, end, parse_date(announce),
                            default_category="pc-it", extra_tags_text=ev_type)
            page_items.append(item)
        if not page_items:
            break
        items.extend(page_items)
        log(f"[danawa] page {page}: {len(page_items)}건")
    # 상세 페이지에서 경품과 내용 발췌를 추출한다.
    # 이미 아카이브에 경품과 내용이 모두 있으면 상세 fetch를 건너뛴다.
    for item in items:
        old = existing.get(item["guid"])
        if old:
            item["description"], item["content"] = trim_description_content(
                old.get("description", ""), old.get("content", ""))
            if old.get("prize"):
                item["prize"] = old["prize"]
                item["prize_name"] = old.get("prize_name") or old["prize"]
                item["category"] = classify(item["title"], item["prize"], "pc-it")
        if item["prize"] and item["content"]:
            continue
        try:
            detail = fetch(item["url"], delay=delay)
            if not item["prize"]:
                prize = extract_danawa_prize(detail)
                if prize:
                    item["prize"] = prize
                    item["prize_name"] = prize
                    item["category"] = classify(item["title"], prize, "pc-it")
            if not item["content"]:
                item["description"], item["content"] = trim_description_content(
                    item["description"], content_excerpt(clean_text(detail)))
        except Exception as e:  # noqa: BLE001 - 한 건 실패해도 계속
            log(f"[danawa] 상세 실패 {item['url']}: {e}")
    return [i for i in items if not is_excluded(i["title"]) and not is_trial_item(i)]


def extract_danawa_prize(detail_html: str) -> str:
    text = clean_text(detail_html)
    m = re.search(r"ㆍ\s*경품\s+(.+?)\s*ㆍ\s*(당첨인원|응모기간|당첨자발표일)", text)
    if m:
        return m.group(1).strip()[:200]
    m = re.search(r"경품\s*[:：]\s*(.+?)(응모기간|당첨자|참여기간|이벤트 기간)", text)
    if m:
        return m.group(1).strip()[:200]
    return ""


# ---------------------------------------------------------------- 퀘이사존

def collect_quasarzone(cfg: dict, existing: dict, today: date) -> list[dict]:
    delay = cfg.get("delay", 0.4)
    list_url = cfg.get("list_url", "https://quasarzone.com/bbs/qe_event")
    list_html = fetch(list_url, delay=delay)  # 차단(403)이면 예외 -> 상위에서 로그
    ids = []
    for m in re.finditer(r"/bbs/qe_event/views/(\d+)", list_html):
        if m.group(1) not in ids:
            ids.append(m.group(1))
    items = []
    for post_id in ids[: cfg.get("max_posts", 30)]:
        url = f"https://quasarzone.com/bbs/qe_event/views/{post_id}"
        try:
            detail = fetch(url, delay=delay)
        except Exception as e:  # noqa: BLE001
            log(f"[quasarzone] 상세 실패 {url}: {e}")
            continue
        item = parse_quasarzone_detail(detail, post_id, url, today)
        if item and not is_excluded(item["title"]) and not is_trial_item(item):
            items.append(item)
    return items


def parse_quasarzone_detail(detail_html: str, post_id: str, url: str, today: date) -> dict | None:
    title_m = re.search(r"<title>(.*?)</title>", detail_html, flags=re.S | re.I)
    title = clean_text(title_m.group(1)) if title_m else ""
    title = re.sub(r"\s*[>|].*$", "", title).strip()
    # 표 행: <th/td>이벤트 기간</th><td>...</td> 형태와 일반 텍스트 모두 대응
    fields = {}
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", detail_html, flags=re.S):
        cells = [clean_text(c) for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, flags=re.S)]
        if len(cells) >= 2:
            fields[cells[0].replace(" ", "")] = cells[1]
    text = clean_text(detail_html)
    if not fields:
        for label in ["이벤트명", "이벤트기간", "당첨자발표", "경품"]:
            m = re.search(label + r"\s+(.+?)(이벤트명|이벤트기간|당첨자발표|참여방법|경품|경품발송|$)", text.replace(" ", ""))
            if m:
                fields[label] = m.group(1)
    if fields.get("이벤트명"):
        title = fields["이벤트명"]
    if not title:
        return None
    period_text = fields.get("이벤트기간", "")
    start = end = None
    parts = re.split(r"[~～]", period_text)
    if len(parts) >= 2:
        start = parse_korean_date(parts[0], today)
        end = parse_korean_date(parts[1], today)
        if start and end and end < start:
            end = date(end.year + 1, end.month, end.day)
    announce = parse_korean_date(fields.get("당첨자발표", ""), today)
    prize = fields.get("경품", "")[:300]
    return new_item("quasarzone", "퀘이사존", post_id, title, url, start, end, announce,
                    prize=prize, default_category="pc-it",
                    content=content_excerpt(text))


# ---------------------------------------------------------------- 컴퓨존

def collect_compuzone(cfg: dict, existing: dict, today: date) -> list[dict]:
    delay = cfg.get("delay", 0.4)
    main_url = cfg.get("list_url", "https://www.compuzone.co.kr/event_zone/eventzone_main.htm")
    main_html = fetch(main_url, delay=delay)
    # 이벤트존 배너 목록: EventTopBanner 링크 + eventperiod 기간
    entries = {}
    for m in re.finditer(
        r'href="[^"]*eventzone_view\.htm\?[^"]*EventNo=(\d+)[^"]*bannerid=EventTopBanner"[^>]*>(.*?)</a>',
        main_html, flags=re.S,
    ):
        event_no, inner = m.group(1), m.group(2)
        period_m = re.search(r'class="eventperiod"[^>]*>(.*?)</p>', inner, flags=re.S)
        start, end = parse_period(clean_text(period_m.group(1))) if period_m else (None, None)
        entries[event_no] = (start, end)
    log(f"[compuzone] 배너 목록 {len(entries)}건")
    items = []
    for event_no, (start, end) in list(entries.items())[: cfg.get("max_posts", 90)]:
        if end and end < today:
            continue
        url = f"https://www.compuzone.co.kr/event_zone/eventzone_view.htm?EventNo={event_no}"
        guid = make_guid("compuzone", event_no, url)
        old = existing.get(guid)
        if old and old.get("title") and not is_trial_event_text(old["title"]):
            item = new_item("compuzone", "컴퓨존", event_no, old["title"], url, start, end,
                            parse_date(old.get("announce_date") or ""), prize=old.get("prize", ""),
                            default_category="pc-it", extra_tags_text=" ".join(old.get("tags", [])),
                            description=old.get("description", ""),
                            content=old.get("content", ""))
            item["tags"] = old.get("tags", item["tags"])
            items.append(item)
            continue
        try:
            detail = fetch(url, delay=delay)
        except Exception as e:  # noqa: BLE001
            log(f"[compuzone] 상세 실패 {url}: {e}")
            continue
        item = parse_compuzone_detail(detail, event_no, url, start, end)
        if item:
            items.append(item)
    return items


def parse_compuzone_detail(detail_html: str, event_no: str, url: str, start, end) -> dict | None:
    title_m = re.search(r'property="og:title"\s+content="([^"]*)"', detail_html)
    if not title_m:
        title_m = re.search(r"<title>(.*?)</title>", detail_html, flags=re.S | re.I)
    title = clean_text(title_m.group(1)) if title_m else ""
    title = re.sub(r"\s*:\s*컴퓨존\s*$", "", title).strip()
    if not title or any(re.search(p, title) for p in EXCLUDE_PATTERNS):
        return None
    if is_trial_event_text(title):
        return None
    # 행사규정 종류로 경품성 이벤트인지 판단: [이용후기 행사 규정], [구매왕 행사 규정] 등
    rule_m = re.search(r"\[([^\]]{2,30}?)\s*행사\s*규정\]", detail_html)
    rule = rule_m.group(1) if rule_m else ""
    if is_excluded(title) and not any(s in rule for s in ["후기", "구매왕", "경품", "추첨", "응모"]):
        return None
    signals = ["경품", "추첨", "응모", "증정", "당첨", "선물", "구매왕", "후기", "래플", "퀴즈", "댓글"]
    if not any(s in title for s in signals) and not any(
        s in rule for s in ["후기", "구매왕", "경품", "추첨", "응모", "사은품"]
    ):
        return None  # 단순 프로모션/기획전으로 보고 제외
    announce = None
    text = clean_text(detail_html)
    m = re.search(r"당첨자\s*발표\s*[:：]?\s*(20\d{2}[.\-/]\d{1,2}[.\-/]\d{1,2})", text)
    if m:
        announce = parse_date(m.group(1))
    item = new_item("compuzone", "컴퓨존", event_no, title, url, start, end, announce,
                    default_category="pc-it", extra_tags_text=rule,
                    content=content_excerpt(text))
    if rule and "후기" in rule and "구매필요" not in item["tags"]:
        item["tags"].append("구매필요")
    if rule and "구매왕" in rule and "구매필요" not in item["tags"]:
        item["tags"].append("구매필요")
    return item


# ---------------------------------------------------------------- 구글 뉴스

def _bing_original_url(link: str) -> str:
    """빙 뉴스 apiclick 리다이렉트에서 원본 기사 URL을 꺼낸다."""
    parts = urllib.parse.urlsplit(link)
    if parts.hostname and parts.hostname.endswith("bing.com"):
        url = urllib.parse.parse_qs(parts.query).get("url", [""])[0]
        if url.startswith(("http://", "https://")):
            return url
    return link


def _news_source_name(node) -> str:
    name = (node.findtext("source") or "").strip()
    if name:
        return name
    for child in node:  # 빙 뉴스는 네임스페이스 Source 요소
        if child.tag.rsplit("}", 1)[-1] == "Source" and (child.text or "").strip():
            return child.text.strip()
    return ""


# 국내만 수집: 구글 뉴스는 해외 기사를 한국어로 번역해 제목에 한글이
# 있어도 섞어 준다(Vietnam.vn 등). 출처 도메인·해외 한인 매체·외국
# 통화 같은 강한 신호로 거른다. 해외여행 경품처럼 국내 이벤트가 외국을
# 언급하는 경우는 지명만으로 거르지 않는다.
_FOREIGN_TLDS = {
    "vn", "cn", "jp", "tw", "hk", "th", "id", "my", "sg", "ph", "in",
    "us", "ca", "au", "nz", "uk", "de", "fr", "es", "it", "ru", "br",
    "mx", "ae", "sa", "tr", "pl", "nl", "se", "no", "dk", "fi",
}
_FOREIGN_SOURCE_HINTS = (
    "vietnam", "토론토", "라디오코리아", "미주", "뉴욕일보", "la중앙",
    "캐나다", "호주일보", "재외", "교포신문",
)
_FOREIGN_CURRENCY_RE = re.compile(
    r"\bVND\b|베트남\s*동|위안화|홍콩\s*달러|싱가포르\s*달러|"
    r"태국\s*바트|인도네시아\s*루피아|필리핀\s*페소", re.I)


def is_foreign_news(source_name: str, title: str, description: str = "",
                    link: str = "") -> bool:
    """해외 매체/해외 현지 이벤트로 보이면 True (국내 수집 범위 밖)."""
    source = (source_name or "").lower()
    if any(hint in source for hint in _FOREIGN_SOURCE_HINTS):
        return True
    # 출처명이 도메인 형태면 국가 코드로 판단한다. .kr/.co.kr은 국내,
    # .com 등 범용 도메인은 국내 매체도 많아 판단하지 않는다.
    for token in re.findall(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+", source):
        tld = token.rsplit(".", 1)[-1]
        if tld in _FOREIGN_TLDS:
            return True
    host = (urllib.parse.urlsplit(link).hostname or "").lower()
    if host and not host.endswith((".kr", "google.com", "bing.com",
                                   "msn.com", "naver.com")):
        if host.rsplit(".", 1)[-1] in _FOREIGN_TLDS:
            return True
    if _FOREIGN_CURRENCY_RE.search(f"{title} {description}"):
        return True
    return False


def is_foreign_item(item: dict) -> bool:
    if item.get("source_key") not in ("google_news", "bing_news"):
        return False
    return is_foreign_news(item.get("source", ""), item.get("title", ""),
                           item.get("description", ""), item.get("url", ""))


# 실제 기사가 블로그 페이지면 제외한다. 개인 블로그 후기·체험단 모집
# 글은 공식 응모 페이지가 아니고 경품 정보도 부정확한 경우가 많다.
# 단, 기업 공식 블로그(공식/공식블로그 표기)는 이벤트 안내 창구일 수
# 있어 남긴다.
_BLOG_HOSTS = (
    "blog.naver.com", "m.blog.naver.com", "velog.io", "brunch.co.kr",
    "blog.daum.net", "blog.me", "post.naver.com",
)
_BLOG_HOST_SUFFIXES = (".tistory.com", ".blogspot.com", ".wordpress.com",
                       ".medium.com")
_BLOG_SOURCE_HINTS = ("naver blog", "네이버 블로그", "티스토리", "tistory",
                      "velog", "브런치", "blogspot")


def is_blog_page(source_name: str = "", link: str = "") -> bool:
    """블로그 플랫폼/경로로 보이면 True (공식 블로그 표기는 예외)."""
    source = (source_name or "").lower()
    if "공식" in source:
        return False
    if any(hint in source for hint in _BLOG_SOURCE_HINTS):
        return True
    parsed = urllib.parse.urlsplit(link or "")
    host = (parsed.hostname or "").lower()
    if host in _BLOG_HOSTS or host.endswith(_BLOG_HOST_SUFFIXES):
        return True
    if host.startswith("blog."):
        return True
    # 기업 사이트의 /blog/ 경로는 공식 안내일 수 있어, 출처명에
    # blog가 함께 있을 때만 블로그로 본다.
    if "/blog/" in (parsed.path or "").lower() and "blog" in source:
        return True
    return False


def is_blog_item(item: dict) -> bool:
    if item.get("source_key") not in ("google_news", "bing_news"):
        return False
    return is_blog_page(item.get("source", ""), item.get("url", ""))


# 체험단/체험형 이벤트는 제외한다. 체험 후 리뷰 의무가 있거나 나중에
# 구매해야 하는 경우가 있어, 순수 경품 응모와 성격이 다르다.
# - 강한 신호(체험단·리뷰 체험·리뷰어 모집 등)는 "추첨으로 체험단
#   선정"처럼 추첨 문구가 함께 있어도 체험 의무가 본체라 제외한다.
# - 약한 신호(체험 이벤트/행사·무료 체험)는 경품 추첨이 함께 적혀
#   있으면(팝업 체험 + 경품 추첨 등) 응모 가치가 있어 남기고,
#   체험만 내세우면 제외한다. 체험 프로그램/체험존 같은 현장 체험
#   표현만으로는 제외하지 않는다.
TRIAL_STRONG_PATTERNS = [
    r"체험단",
    r"체험\s*(리뷰|후기)",
    r"(리뷰|후기)\s*체험",
    r"리뷰어\s*(모집|신청|선정)",
    r"체험\s*(모집|신청|선정|단원)",
    r"무료\s*체험\s*(신청|모집)",
    r"체험\s*후\s*(구매|결제)",
    r"체험하고\s*(구매|결제)",
]
TRIAL_WEAK_PATTERNS = [
    r"체험\s*(이벤트|행사|프로모션|캠페인)",
    r"무료\s*체험",
    r"체험\s*$",
]
PRIZE_DRAW_PATTERNS = [
    r"경품\s*추첨",
    r"추첨.{0,20}(경품|증정|지급|드립니다)",
    r"(경품|선물).{0,20}추첨",
    r"럭키\s*드로우|래플|룰렛",
]


def is_trial_event_text(title: str = "", description: str = "",
                        tags=None) -> bool:
    """체험단/체험형 이벤트로 보이면 True."""
    if tags and "체험단" in tags:
        return True
    text = f"{title or ''} {description or ''}"
    if any(re.search(p, text) for p in TRIAL_STRONG_PATTERNS):
        return True
    if any(re.search(p, text) or re.search(p, title or "")
           for p in TRIAL_WEAK_PATTERNS):
        # 경품 추첨이 함께 있으면 체험 행사라도 남긴다.
        return not any(re.search(p, text) for p in PRIZE_DRAW_PATTERNS)
    return False


def is_trial_item(item: dict) -> bool:
    titles = [item.get("title", ""), item.get("event_name", "")]
    titles += list(item.get("merged_titles", []))
    return is_trial_event_text(" ".join(t for t in titles if t),
                               item.get("description", ""),
                               item.get("tags"))


def collect_news_rss(cfg: dict, existing: dict, today: date, source_key: str,
                     label: str, feed_url) -> list[dict]:
    """뉴스 검색 RSS(구글/빙) 공통 수집기. robots·간격·필터 규칙 동일."""
    delay = cfg.get("delay", 1.5)
    fetch_original = cfg.get("fetch_original", True)
    original_budget = cfg.get("max_original_fetches", 80)
    original_delay = cfg.get("original_delay", 0.3)
    items = []
    seen_guids = set()
    for query in cfg.get("queries", []):
        url = feed_url(query)
        try:
            xml_text = fetch(url, delay=delay)
        except Exception as e:  # noqa: BLE001
            log(f"[{source_key}] 검색 실패 '{query}': {e}")
            if "429" in str(e):
                delay = min(delay * 2, 10.0)
                log(f"[{source_key}] 429 감지, 검색 간격을 {delay}초로 늘림")
                time.sleep(delay)
            continue
        try:
            root = ET.fromstring(xml_text)
        except ET.ParseError:
            # 빙 뉴스는 xmlns URL에 &를 그대로 넣어 XML이 깨질 때가 있다.
            try:
                root = ET.fromstring(re.sub(
                    r"&(?!amp;|lt;|gt;|quot;|apos;|#)", "&amp;", xml_text))
            except ET.ParseError as e:
                log(f"[{source_key}] XML 파싱 실패 '{query}': {e}")
                continue
        count = 0
        for node in root.findall("./channel/item"):
            title = (node.findtext("title") or "").strip()
            link = _bing_original_url((node.findtext("link") or "").strip())
            source_name = _news_source_name(node) or label
            description = clean_text(node.findtext("description") or "")
            if not title or not link:
                continue
            # 제목 끝의 " - 언론사" 제거
            title = re.sub(r"\s+-\s+[^-]{1,30}$", "", title).strip()
            if is_excluded(title):
                continue
            # 수집 범위는 국내만: 한글 제목이 아닌 해외 기사는 받지 않는다.
            if not re.search(r"[가-힣]", title):
                continue
            # 번역돼 한글이 있어도 해외 매체/현지 이벤트면 받지 않는다.
            if is_foreign_news(source_name, title, description, link):
                continue
            # 실제 기사가 블로그 페이지면 제외한다.
            if is_blog_page(source_name, link):
                continue
            # 체험단/체험형 이벤트는 제외한다(원본을 열기 전에 거른다).
            if is_trial_event_text(title, description):
                continue
            # 상품명(리스트)이 나올 수 있는 항목만 받는다.
            # 강한 경품 신호나 상품 후보어가 없는 일반 행사 기사는 거른다.
            # 이미 아카이브에 있는 항목은 갱신을 위해 통과시킨다.
            if make_guid(source_key, "", link) not in existing and not has_prize_potential(
                    title, description):
                continue
            guid = make_guid(source_key, "", link)
            if guid in seen_guids:
                continue
            seen_guids.add(guid)
            start, end, announce = extract_event_dates(f"{title} {description}", today)
            prize = extract_prize_name(f"{title} {description}")
            old = existing.get(guid)
            content = ""
            robots_blocked = bool(old.get("robots_blocked")) if old else False
            if old:
                start = start or parse_date(old.get("start_date") or "")
                end = end or parse_date(old.get("end_date") or "")
                announce = announce or parse_date(old.get("announce_date") or "")
                prize = prize or old.get("prize", "")
                content = old.get("content", "")
                if not description:
                    description = old.get("description", "")
            # 날짜/경품이 비어 있으면 원본 기사를 열어 본문에서 추출하고,
            # 키워드 주변 발췌를 의미분석 입력용 content로 저장한다.
            if fetch_original and original_budget > 0 and (end is None or announce is None or not prize):
                original_budget -= 1
                try:
                    article = clean_text(fetch(link, delay=original_delay, timeout=12))[:30000]
                    a_start, a_end, a_announce = extract_event_dates(article, today)
                    start = start or a_start
                    end = end or a_end
                    announce = announce or a_announce
                    prize = prize or extract_prize_name(article)
                    content = merge_content_text(
                        content, content_excerpt(article), CONTENT_MAX_CHARS)
                except RobotsDisallowedError:
                    # robots로 막힌 항목은 억지로 채우지 않고 직접 확인 필요로 남긴다.
                    robots_blocked = True
                    log(f"[{source_key}] robots.txt 금지로 원본을 열지 않음 {link[:80]}")
                except Exception as e:  # noqa: BLE001 - 원본 실패는 무시
                    log(f"[{source_key}] 원본 추출 실패 {link[:80]}: {e}")
            item = new_item(source_key, f"{label}({source_name})", "", title, link,
                            start, end, announce, prize=prize, default_category="etc",
                            description=description, content=content)
            item["robots_blocked"] = robots_blocked
            # 신규 뉴스 항목은 규칙 판정을 통과한 실제 응모 이벤트만 받는다.
            # 빙/구글 검색이 OR 조건을 무시하고 치킨·브랜드 기사 등을
            # 섞어 줘도 경품 키워드만 있는 기사는 아카이브에 넣지 않는다.
            if guid not in existing and not judge_is_event(item)[0]:
                continue
            items.append(item)
            count += 1
        log(f"[{source_key}] '{query}': {count}건")
    return items


def collect_google_news(cfg: dict, existing: dict, today: date) -> list[dict]:
    return collect_news_rss(
        cfg, existing, today, "google_news", "구글 뉴스",
        lambda q: ("https://news.google.com/rss/search?q="
                   + urllib.parse.quote(q) + "&hl=ko&gl=KR&ceid=KR:ko"))


def collect_bing_news(cfg: dict, existing: dict, today: date) -> list[dict]:
    # 빙 뉴스 검색 RSS. robots.txt가 /news/search 를 막지 않는 것을
    # 확인했고 fetch()가 매번 robots를 검사한다. qft interval="7"은
    # 최근 1주 기사만 받는 빙 뉴스 기간 필터다.
    return collect_news_rss(
        cfg, existing, today, "bing_news", "빙 뉴스",
        lambda q: ("https://www.bing.com/news/search?q="
                   + urllib.parse.quote(q)
                   + "&format=rss&setlang=ko&cc=KR&qft=interval%3D%227%22"))


COLLECTORS = {
    "danawa": collect_danawa,
    "quasarzone": collect_quasarzone,
    "compuzone": collect_compuzone,
    "google_news": collect_google_news,
    "bing_news": collect_bing_news,
}


# ---------------------------------------------------------------- 병합/출력

# 제목 정규화용 불용어: 거의 모든 경품 기사에 나오는 일반어라 변별력이 없다.
TITLE_STOPWORDS = {
    "이벤트", "행사", "진행", "실시", "제공", "경품", "응모", "개최", "마련",
    "참여", "고객", "대상", "기념", "맞이", "연말", "연말연시", "증정", "혜택",
    "전원", "모두", "함께", "통해", "위한", "추첨", "당첨", "기자", "뉴스",
    "올해", "내년", "이달", "이번", "다음", "특별", "풍성", "다채", "수요",
    "공략", "선보인다", "선보여", "열린다", "펼친다", "진행한다", "실시한다",
    "제공한다", "개최한다", "마련했다", "진행중", "진행하고", "실시하고",
}
# 조사/어미 접미사: 칠성몰서->칠성몰, 쇼핑하면->쇼핑
TOKEN_SUFFIXES = [
    "에서는", "에서", "으로", "에게", "한테", "까지", "부터", "처럼", "보다",
    "하면", "하고", "하며", "은", "는", "을", "를", "의", "에", "와", "과",
]
# 한 글자 접미사는 남은 토큰이 3자 이상일 때만 떼어낸다(칠성몰서->칠성몰).
# 이/가/랑은 네이버페이/고향사랑 같은 명사를 훼손해 제외한다.
SHORT_SUFFIXES = ["서", "로", "도", "만", "면", "께"]
# 회사/지명 접미사: 롯데칠성음료->롯데칠성, 영주시->영주, 경기도->경기
NAME_SUFFIXES = ["음료", "홀딩스", "코리아", "전자", "그룹", "시", "군", "구", "도"]
KOREAN_ORDINALS = {
    "첫번째": "1번째", "두번째": "2번째", "세번째": "3번째", "네번째": "4번째",
    "다섯번째": "5번째", "여섯번째": "6번째", "일곱번째": "7번째",
    "여덟번째": "8번째", "아홉번째": "9번째", "열번째": "10번째",
}


def _strip_token(token: str) -> str:
    changed = True
    while changed:
        changed = False
        for suffix in TOKEN_SUFFIXES:
            if token.endswith(suffix) and len(token) - len(suffix) >= 2:
                token = token[: -len(suffix)]
                changed = True
                break
        if not changed:
            for suffix in SHORT_SUFFIXES:
                if token.endswith(suffix) and len(token) - len(suffix) >= 3:
                    token = token[: -len(suffix)]
                    changed = True
                    break
    for suffix in NAME_SUFFIXES:
        if token.endswith(suffix) and len(token) - len(suffix) >= 2:
            # 지명 접미사는 3글자 이상 토큰에만 적용한다(도시/행사 오인 방지).
            if suffix in ("시", "군", "구", "도") and len(token) < 3:
                continue
            token = token[: -len(suffix)]
            break
    return token


def _clean_title_for_tokens(title: str) -> str:
    text = (title or "").replace("﻿", " ").lower()
    # 언론사 기자 표기 제거: [신아일보 강동완 기자]
    text = re.sub(r"\[[^\]]*기자[^\]]*\]", " ", text)
    # 대괄호 태그: [뉴스워커_롯데칠성음료] -> 롯데칠성음료, 그 외는 내용 유지
    def bracket(m: re.Match) -> str:
        inner = m.group(1)
        if "_" in inner:
            inner = inner.rsplit("_", 1)[1]
        return f" {inner} "
    text = re.sub(r"\[([^\]]+)\]", bracket, text)
    # 날짜 표현 제거 (2026명/30주년 같은 수량 토큰은 남긴다)
    text = re.sub(r"20\d{2}\s*년\s*\d{1,2}\s*월\s*\d{1,2}\s*일", " ", text)
    text = re.sub(r"20\d{2}[.\-/]\d{1,2}[.\-/]\d{1,2}", " ", text)
    text = re.sub(r"\d{1,2}\s*월\s*\d{1,2}\s*일", " ", text)
    text = re.sub(r"\d{1,2}/\d{1,2}", " ", text)
    text = re.sub(r"\d{1,2}\s*[~～]\s*\d{1,2}\s*일", " ", text)
    text = re.sub(r"\d{1,2}\s*일\s*(까지|부터|간)", " ", text)
    text = re.sub(r"\d{1,2}\s*(월|일|주간|일간)", " ", text)
    text = re.sub(r"20\d{2}(?![0-9명주년원%])", " ", text)  # 순수 연도만 제거
    return text


def core_tokens(title: str) -> set[str]:
    """제목에서 핵심 토큰 집합을 만든다(불용어·날짜·조사 제거)."""
    text = _clean_title_for_tokens(title)
    tokens = set()
    for raw in re.split(r"[^0-9a-z가-힣%]+", text):
        if not raw or raw in TITLE_STOPWORDS:
            continue
        # 이벤트가/행사를처럼 불용어+조사 형태도 버린다.
        if len(raw) >= 3 and raw[:-1] in TITLE_STOPWORDS and raw[-1] in "이가은는을를의에와과도만":
            continue
        token = _strip_token(raw)
        if token in KOREAN_ORDINALS:
            token = KOREAN_ORDINALS[token]
        if len(token) < 2:
            continue
        if token in TITLE_STOPWORDS:
            continue
        # 경품행사/경품형 같은 일반어 복합어는 버린다.
        if re.fullmatch(r"(경품|이벤트|행사|추첨|응모|증정)+", token):
            continue
        if token.startswith("경품") and len(token) <= 4:
            continue
        tokens.add(token)
    return tokens


def head_tokens(title: str) -> set[str]:
    """제목의 주최/브랜드 토큰.

    "롯데칠성음료, 칠성몰서 ..."처럼 쉼표 앞이 짧으면 그 부분이 주최다.
    쉼표가 없으면 첫 토큰만, 쉼표 앞이 길면(슬로건) 쉼표 뒤 앞부분을 쓴다.
    """
    parts = re.split(r"[,，]", title or "", maxsplit=1)
    head = parts[0]
    head_core = core_tokens(head)
    if len(parts) == 1:
        segment, limit = head, 1
    elif len(head_core) <= 3:
        segment, limit = head, 3
    else:
        segment, limit = parts[1], 2
    segment_core = core_tokens(segment)
    ordered = []
    for raw in re.split(r"[^0-9a-z가-힣%]+", _clean_title_for_tokens(segment)):
        if not raw:
            continue
        token = _strip_token(raw)
        if token in KOREAN_ORDINALS:
            token = KOREAN_ORDINALS[token]
        if token in segment_core and token not in ordered:
            ordered.append(token)
    return set(ordered[:limit])


def round_markers(title: str) -> set[str]:
    """'2번째 주', '919회차', '두번째' 같은 회차 표기. 다르면 다른 이벤트다."""
    text = (title or "").replace(" ", "")
    markers = set()
    for m in re.finditer(r"(\d+)(번째|회차|주차)", text):
        markers.add(f"{m.group(1)}{m.group(2)}")
    for word, normalized in KOREAN_ORDINALS.items():
        if word in text:
            markers.add(normalized + "번째" if not normalized.endswith("번째") else normalized)
    return markers


def _tokens_match(a: str, b: str, head_a: set[str], head_b: set[str]) -> bool:
    if a == b:
        return True
    if a.isdigit() or b.isdigit():
        return False
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    # 2026명 vs 2026개: 같은 숫자로 시작하는 수량 토큰
    ma = re.match(r"^(\d{3,})(.*)$", a)
    mb = re.match(r"^(\d{3,})(.*)$", b)
    if ma and mb and ma.group(1) == mb.group(1):
        return True
    if short in long_:
        # 상품권~온누리상품권(3자 이상) 또는 신라~신라면세점(주최 토큰)만 허용.
        # 산타~로로산타 같은 우연한 부분일치는 막는다.
        if len(short) >= 3 and len(short) / len(long_) >= 0.4:
            return True
        if short in head_a or short in head_b:
            return True
    return False


def _matched_count(tokens_a: set[str], tokens_b: set[str],
                   head_a: set[str], head_b: set[str]) -> int:
    """두 토큰 집합 사이에서 짝지어지는 토큰 수(정확 일치 우선)."""
    remaining_b = set(tokens_b)
    matched = 0
    for token in sorted(tokens_a):
        if token in remaining_b:
            remaining_b.discard(token)
            matched += 1
    for token in sorted(tokens_a):
        if token in tokens_b:
            continue
        partner = next((t for t in sorted(remaining_b)
                        if _tokens_match(token, t, head_a, head_b)), None)
        if partner:
            remaining_b.discard(partner)
            matched += 1
    return matched


def _title_pair_score(title_a: str, title_b: str) -> tuple[bool, float, dict]:
    """제목 한 쌍의 유사도 판정(가드는 duplicate_score에서 먼저 적용)."""
    info = {"shared": 0, "containment": 0.0, "jaccard": 0.0, "seq": 0.0, "brand": False}
    markers_a, markers_b = round_markers(title_a), round_markers(title_b)
    if markers_a and markers_b and markers_a != markers_b:
        return False, 0.0, info
    tokens_a, tokens_b = core_tokens(title_a), core_tokens(title_b)
    if not tokens_a or not tokens_b:
        return False, 0.0, info
    head_a, head_b = head_tokens(title_a), head_tokens(title_b)
    shared = _matched_count(tokens_a, tokens_b, head_a, head_b)
    containment = shared / min(len(tokens_a), len(tokens_b))
    jaccard = shared / (len(tokens_a) + len(tokens_b) - shared)
    seq = difflib.SequenceMatcher(
        None, " ".join(sorted(tokens_a)), " ".join(sorted(tokens_b))).ratio()
    brand = bool(
        _matched_count(head_a, tokens_b, head_a, head_b)
        or _matched_count(head_b, tokens_a, head_a, head_b)
    )
    info.update(shared=shared, containment=round(containment, 3),
                jaccard=round(jaccard, 3), seq=round(seq, 3), brand=brand)
    score = containment + jaccard + seq
    if tokens_a == tokens_b and len(tokens_a) >= 2:
        return True, score, info
    if shared >= 2 and containment >= 0.5:
        return True, score, info
    if shared >= 3 and containment >= 0.34 and brand:
        return True, score, info
    if shared >= 3 and jaccard >= 0.3:
        return True, score, info
    if shared >= 2 and seq >= 0.65 and brand:
        return True, score, info
    if shared >= 2 and containment >= 0.4 and brand and seq >= 0.45:
        return True, score, info
    return False, score, info


_TRACKING_PARAMS = {"utm_source", "utm_medium", "utm_campaign", "utm_term",
                    "utm_content", "fbclid", "gclid", "ref", "source"}


def canonical_url(url: str) -> str:
    """추적 파라미터·www·끝 슬래시를 제거한 비교용 URL."""
    try:
        parts = urllib.parse.urlsplit((url or "").strip())
    except ValueError:
        return ""
    if not parts.netloc:
        return ""
    host = parts.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    query = urllib.parse.urlencode(sorted(
        (k, v) for k, v in urllib.parse.parse_qsl(parts.query)
        if k.lower() not in _TRACKING_PARAMS))
    path = parts.path.rstrip("/") or "/"
    return urllib.parse.urlunsplit(("", host, path, query, ""))


def _norm_compact(text: str) -> str:
    return re.sub(r"[^0-9a-z가-힣]", "", (text or "").lower())


def _prize_key(item: dict) -> str:
    """비교용 상품명 키. 인원수 표기(10 명)는 빼고 상품 자체만 남긴다."""
    prize = item.get("prize_name") or item.get("prize") or ""
    prize = re.sub(r"\d+\s*명", "", prize)
    return _norm_compact(prize)


def duplicate_score(a: dict, b: dict) -> tuple[bool, float, dict]:
    """두 항목이 같은 이벤트인지 판정한다. (중복 여부, 정렬용 점수, 세부 지표)

    대표 제목과 직접 닮지 않아도, 과거에 병합된 alias 제목 중 하나와
    닮으면 같은 이벤트로 본다(언론사별 제목 변형이 전이적으로 연결됨).
    제목이 달라도 같은 링크이거나, 상품명+마감일이 같고 주최 토큰이
    겹치면 같은 이벤트로 본다(의미분석으로 상품명·날짜가 채워진 뒤
    드러나는 중복을 잡기 위함).
    """
    info = {"shared": 0, "containment": 0.0, "jaccard": 0.0, "seq": 0.0, "brand": False}
    # 가드: 다나와끼리는 원본 ID가 다르면 다른 이벤트다.
    if a.get("source_key") == "danawa" and b.get("source_key") == "danawa" \
            and a.get("guid") != b.get("guid"):
        return False, 0.0, info
    # 가드: 종료일/발표일이 둘 다 있고 서로 다르면 다른 이벤트다.
    for field in ("end_date", "announce_date"):
        if a.get(field) and b.get(field) and a[field] != b[field]:
            return False, 0.0, info
    # 같은 원본 링크면 제목 표기가 달라도 같은 이벤트다.
    url_a, url_b = canonical_url(a.get("url", "")), canonical_url(b.get("url", ""))
    if url_a and url_a == url_b:
        return True, 3.0, {**info, "brand": True}
    titles_a = [a.get("title", "")] + list(a.get("merged_titles", []))
    titles_b = [b.get("title", "")] + list(b.get("merged_titles", []))
    best = (False, 0.0, info)
    for title_a in titles_a:
        for title_b in titles_b:
            dup, score, pair_info = _title_pair_score(title_a, title_b)
            if score > best[1]:
                best = (dup, score, pair_info)
            if dup and score >= 1.5:
                return best
    if best[0]:
        return best
    # 상품명+마감일이 같고 주최/핵심 토큰이 겹치면 같은 이벤트다.
    # 상품명만 같은 별개 이벤트(다나와 룰렛 등)는 위 가드와 토큰 조건으로 막는다.
    prize_a, prize_b = _prize_key(a), _prize_key(b)
    if prize_a and prize_a == prize_b and len(prize_a) >= 4 \
            and a.get("end_date") and a["end_date"] == b.get("end_date"):
        tokens_a, tokens_b = core_tokens(a.get("title", "")), core_tokens(b.get("title", ""))
        head_a, head_b = head_tokens(a.get("title", "")), head_tokens(b.get("title", ""))
        shared = _matched_count(tokens_a, tokens_b, head_a, head_b)
        brand = bool(_matched_count(head_a, tokens_b, head_a, head_b)
                     or _matched_count(head_b, tokens_a, head_a, head_b))
        if brand and shared >= 2:
            return True, 2.0, {**info, "shared": shared, "brand": True}
    # 설명/본문 발췌가 강하게 겹치고 주최 토큰이 같으면 같은 이벤트다.
    body_a = core_tokens(f"{a.get('description', '')} {a.get('content', '')}")
    body_b = core_tokens(f"{b.get('description', '')} {b.get('content', '')}")
    if len(body_a) >= 5 and len(body_b) >= 5:
        head_a, head_b = head_tokens(a.get("title", "")), head_tokens(b.get("title", ""))
        shared = _matched_count(body_a, body_b, head_a, head_b)
        containment = shared / min(len(body_a), len(body_b))
        brand = bool(_matched_count(head_a, core_tokens(b.get("title", "")), head_a, head_b)
                     or _matched_count(head_b, core_tokens(a.get("title", "")), head_a, head_b))
        if brand and shared >= 5 and containment >= 0.6:
            return True, 1.8, {**info, "shared": shared,
                               "containment": round(containment, 3), "brand": True}
    return best


def is_duplicate(a: dict, b: dict) -> bool:
    return duplicate_score(a, b)[0]


def _filled_count(item: dict) -> int:
    return sum(1 for f in ("start_date", "end_date", "announce_date", "prize", "prize_name")
               if item.get(f))


def _title_score(title: str) -> float:
    score = min(len(title or ""), 40) / 20.0
    if re.search(r"\d{1,2}\s*(월|일|/)\s*\d{0,2}", title or ""):
        score += 3.0  # 날짜가 들어간 제목이 정보가 많다
    if re.search(r"['‘’\"“”].+['‘’\"“”]", title or ""):
        score += 1.0
    if (title or "").startswith("["):
        score -= 3.0
    if "기자" in (title or "") or len(title or "") > 70:
        score -= 2.0
    return score


def _representative_key(item: dict) -> tuple:
    source_priority = 2 if item.get("source_key") == "danawa" else 1
    content_len = len(item.get("description") or "") + len(item.get("content") or "")
    return (_filled_count(item), source_priority,
            min(content_len, CONTENT_MAX_CHARS) / CONTENT_MAX_CHARS,
            _title_score(item.get("title", "")))


CONTENT_FIELDS = ("title", "event_name", "url", "source", "start_date", "end_date",
                  "announce_date", "prize", "prize_name", "category", "tags",
                  "search_tags", "description", "content")


def merge_group(items: list[dict]) -> dict:
    """중복 묶음을 대표 항목 하나로 합친다.

    guid는 대표 항목 것, first_seen은 가장 이른 것, 빈 필드는 다른 항목에서
    채우고, 흡수된 guid는 merged_guids에 기록해 되살아나지 않게 한다.
    """
    ranked = sorted(items, key=_representative_key, reverse=True)
    rep = dict(ranked[0])
    for field in ("start_date", "end_date", "announce_date", "prize", "prize_name"):
        if not rep.get(field):
            for other in ranked[1:]:
                if other.get(field):
                    rep[field] = other[field]
                    break
    # 제목은 가장 정보가 많은 것으로. 다나와 항목이 있으면 그 제목을 우선한다.
    danawa_items = [i for i in items if i.get("source_key") == "danawa"]
    title_pool = danawa_items or items
    rep["title"] = max(title_pool, key=lambda i: _title_score(i.get("title", "")))["title"]
    rep["event_name"] = rep["title"]
    # 수집 내용은 묶음 전체에서 합집합으로 모아 유실 없이 유지한다.
    description = ""
    content = ""
    for item in ranked:
        description = merge_content_text(
            description, item.get("description", ""), DESCRIPTION_MAX_CHARS)
        content = merge_content_text(content, item.get("content", ""), CONTENT_MAX_CHARS)
    rep["description"], rep["content"] = trim_description_content(description, content)
    rep["prize_name"] = rep.get("prize_name") or rep.get("prize", "")
    rep["prize"] = rep.get("prize") or rep["prize_name"]
    if rep.get("category") in (None, "", "etc"):
        for other in ranked:
            if other.get("category") not in (None, "", "etc"):
                rep["category"] = other["category"]
                break
    tags: list[str] = []
    for item in items:
        for tag in item.get("tags", []):
            if tag not in tags:
                tags.append(tag)
    rep["tags"] = tags
    search_tags: list[str] = []
    for item in ranked:
        for tag in item.get("search_tags", []):
            if tag not in search_tags:
                search_tags.append(tag)
    rep["search_tags"] = search_tags[:8]
    rep["robots_blocked"] = any(i.get("robots_blocked") for i in items)
    # 묶음 중 하나라도 이벤트로 판정됐으면 이벤트로, 전부 아니라고
    # 판정됐을 때만 비이벤트로 둔다. 판정 전이면 None으로 재판정한다.
    verdicts = [i.get("is_event") for i in items]
    rep["is_event"] = True if any(v is True for v in verdicts) else (
        False if verdicts and all(v is False for v in verdicts) else None)
    signals: list[str] = []
    for item in items:
        for signal in item.get("event_signals") or []:
            if signal not in signals:
                signals.append(signal)
    rep["event_signals"] = signals
    first_seen = [i["first_seen"] for i in items if i.get("first_seen")]
    if first_seen:
        rep["first_seen"] = min(first_seen)
    last_seen = [i["last_seen"] for i in items if i.get("last_seen")]
    if last_seen:
        rep["last_seen"] = max(last_seen)
    updated = [i.get("updated_at") or i.get("last_seen") or i.get("first_seen")
               for i in items]
    updated = [u for u in updated if u]
    if updated:
        rep["updated_at"] = max(updated)
    merged_guids = set()
    for item in items:
        merged_guids.update(item.get("merged_guids", []))
        if item["guid"] != rep["guid"]:
            merged_guids.add(item["guid"])
    merged_guids.discard(rep["guid"])
    rep["merged_guids"] = sorted(merged_guids)
    merged_titles = []
    for item in items:
        for title in [item.get("title", "")] + list(item.get("merged_titles", [])):
            if title and title != rep["title"] and title not in merged_titles:
                merged_titles.append(title)
    rep["merged_titles"] = merged_titles[:30]
    return ensure_item_fields(rep)


def dedupe_items(items: list[dict]) -> tuple[list[dict], list[list[dict]]]:
    """유사 제목 중복을 묶어 대표 항목 목록과 중복 묶음을 반환한다."""
    n = len(items)
    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    # 토큰 앞 2글자 블록으로 비교 쌍을 줄인다. 제목이 달라도 같은
    # 링크/상품명+마감일인 쌍은 별도 블록으로 반드시 비교한다.
    blocks: dict[str, list[int]] = {}
    for idx, item in enumerate(items):
        keys = set()
        for token in core_tokens(item.get("title", "")):
            keys.add(token[:2])
        url = canonical_url(item.get("url", ""))
        if url:
            keys.add(f"url:{url}")
        prize = _prize_key(item)
        if prize and item.get("end_date"):
            keys.add(f"prize:{prize}|{item['end_date']}")
        for key in keys:
            blocks.setdefault(key, []).append(idx)
    pairs = set()
    for members in blocks.values():
        for i in range(len(members)):
            for j in range(i + 1, len(members)):
                pairs.add((members[i], members[j]))

    scored = []
    for i, j in pairs:
        dup, score, _info = duplicate_score(items[i], items[j])
        if dup:
            scored.append((score, i, j))
    scored.sort(reverse=True)

    def cluster_values(root: int, field: str) -> set:
        return {items[k][field] for k in range(n)
                if find(k) == root and items[k].get(field)}

    for _score, i, j in scored:
        root_i, root_j = find(i), find(j)
        if root_i == root_j:
            continue
        # 묶음끼리 종료일/발표일이 충돌하면 합치지 않는다(전이 병합 오병합 방지).
        conflict = False
        for field in ("end_date", "announce_date"):
            values = cluster_values(root_i, field) | cluster_values(root_j, field)
            if len(values) > 1:
                conflict = True
                break
        if conflict:
            continue
        # 다나와 항목이 둘 이상인 묶음은 만들지 않는다.
        danawa_guids = {items[k]["guid"] for k in range(n)
                        if find(k) in (root_i, root_j)
                        and items[k].get("source_key") == "danawa"}
        if len(danawa_guids) > 1:
            continue
        parent[root_j] = root_i

    groups: dict[int, list[dict]] = {}
    for idx, item in enumerate(items):
        groups.setdefault(find(idx), []).append(item)
    deduped = []
    dup_groups = []
    for group in groups.values():
        if len(group) == 1:
            deduped.append(ensure_item_fields(group[0]))
        else:
            deduped.append(merge_group(group))
            dup_groups.append(group)
    return deduped, dup_groups


def merge_archive_items(*item_lists: list[dict]) -> list[dict]:
    """여러 아카이브(data.json) 항목 목록을 하나로 합친다.

    워크플로 rebase 충돌 때 데이터 파일을 한쪽으로 통째로 덮으면
    다른 쪽에서 한 중복 병합·의미분석 결과가 사라지고, 흡수됐던
    중복 항목이 되살아난다. 그래서 guid 합집합으로 합치되:
    - 같은 guid는 필드 단위로 병합한다(빈 칸 채움, 태그·신호 합집합,
      is_event는 한쪽이라도 True면 True, 둘 다 False면 False).
    - 어느 항목의 merged_guids에 흡수된 guid는 대표 항목에 필드를
      접어 넣고 제거해, 병합 전 중복이 되살아나지 않게 한다.
    최종 중복 제거는 write_outputs의 dedupe_items가 한 번 더 한다.
    """
    def verdict_of(items: list[dict]):
        # 판정 전(None) 사본이 이미 내려진 판정을 지우지 않게 한다.
        verdicts = [i.get("is_event") for i in items
                    if i.get("is_event") in (True, False)]
        if not verdicts:
            return None
        return True if any(verdicts) else False

    by_guid: dict[str, dict] = {}
    for items in item_lists:
        for raw in items:
            item = ensure_item_fields(raw)
            guid = item.get("guid")
            if not guid:
                continue
            if guid in by_guid:
                merged = merge_group([by_guid[guid], item])
                merged["is_event"] = verdict_of([by_guid[guid], item])
                merged["guid"] = guid
                merged["merged_guids"] = sorted(
                    set(merged.get("merged_guids", [])) - {guid})
                by_guid[guid] = ensure_item_fields(merged)
            else:
                by_guid[guid] = item
    # 흡수된 guid는 대표 항목에 접어 넣고 제거한다.
    absorbed_into: dict[str, str] = {}
    for guid, item in by_guid.items():
        for absorbed in item.get("merged_guids", []):
            if absorbed in by_guid and absorbed != guid:
                absorbed_into.setdefault(absorbed, guid)
    for absorbed, rep_guid in absorbed_into.items():
        if absorbed not in by_guid or rep_guid not in by_guid:
            continue
        absorbed_item = by_guid.pop(absorbed)
        merged = merge_group([by_guid[rep_guid], absorbed_item])
        merged["is_event"] = verdict_of([by_guid[rep_guid], absorbed_item])
        merged["guid"] = rep_guid
        merged["merged_guids"] = sorted(
            (set(merged.get("merged_guids", [])) | {absorbed}) - {rep_guid})
        by_guid[rep_guid] = ensure_item_fields(merged)
    return list(by_guid.values())


def item_status(item: dict) -> str:
    """앱 표시용 상태.

    robots_blocked(! 직접 확인 필요) > unverified(? 미확인) >
    tracking(? 추적중) > complete 순으로 겹치지 않게 하나만 고른다.
    """
    if item.get("robots_blocked"):
        return "robots_blocked"
    if is_unverified_item(item):
        return "unverified"
    if not (item.get("start_date") and item.get("end_date")
            and item.get("announce_date")
            and (item.get("prize_name") or item.get("prize"))):
        return "tracking"
    return "complete"


def empty_display(item: dict) -> str:
    """빈 날짜/상품명 표시 문구. robots 차단이면 직접 확인 필요, 아니면 추적중."""
    return ROBOTS_DISPLAY if item.get("robots_blocked") else EMPTY_DISPLAY


def ensure_item_fields(item: dict) -> dict:
    """기존 아카이브 항목에 event_name/prize_name/merged_guids/updated_at을 채운다."""
    item = dict(item)
    item["event_name"] = item.get("event_name") or item.get("title", "")
    item["prize_name"] = item.get("prize_name") or item.get("prize", "")
    item["prize"] = item.get("prize") or item["prize_name"]
    if is_bad_prize_name(item["prize_name"]):
        item["prize_name"] = ""
        item["prize"] = ""
    if item.get("source_key") == "danawa":
        item["category"] = classify(item.get("title", ""), item["prize_name"], "pc-it")
    item["description"], item["content"] = trim_description_content(
        item.get("description") or "", item.get("content") or "")
    item["merged_guids"] = sorted(set(item.get("merged_guids", [])) - {item.get("guid")})
    item["merged_titles"] = [t for t in item.get("merged_titles", [])
                             if t and t != item.get("title")][:30]
    # 검색용 태그는 의미분석이 채운다. 나중에 search_embedding(벡터)을
    # 같은 항목에 붙일 수 있게 필드만 분리해 둔다.
    seen_tags: list[str] = []
    for tag in item.get("search_tags") or []:
        tag = str(tag).strip()
        if tag and tag not in seen_tags:
            seen_tags.append(tag)
    item["search_tags"] = seen_tags[:8]
    item["robots_blocked"] = bool(item.get("robots_blocked"))
    if item.get("is_event") not in (True, False):
        item["is_event"] = None
    item["event_signals"] = [str(s) for s in item.get("event_signals") or []]
    item["unverified_reasons"] = unverified_reasons(item)
    item["unverified"] = bool(item["unverified_reasons"])
    item["status"] = item_status(item)
    item["updated_at"] = (item.get("updated_at") or item.get("last_seen")
                          or item.get("first_seen"))
    return item


def prune_disabled_sources(existing: dict, config: dict) -> dict:
    """config에서 꺼진 소스의 아카이브 항목을 제거한다(되살아나지 않게)."""
    disabled = {name for name, cfg in config.get("sources", {}).items()
                if not cfg.get("enabled", True)}
    if not disabled:
        return existing
    kept = {}
    removed = 0
    for guid, item in existing.items():
        source_key = item.get("source_key") or guid.split(":", 1)[0]
        if source_key in disabled:
            removed += 1
            continue
        kept[guid] = item
    if removed:
        log(f"[prune] 비활성 소스 {sorted(disabled)} 항목 {removed}건 제거")
    return kept


def _update_in_place(old: dict, new: dict, today: date, same_guid: bool) -> dict:
    """기존 항목을 제자리에서 갱신한다. guid/first_seen은 고정한다.

    내용이 실제로 바뀐 경우에만 updated_at을 올린다(last_seen은 항상 갱신).
    """
    updated = dict(old)
    before = {f: updated.get(f) for f in CONTENT_FIELDS}
    for field in ("start_date", "end_date", "announce_date", "prize", "prize_name"):
        if new.get(field) and new[field] != updated.get(field):
            # 빈 값 채우기 + 최신 값으로 수정
            updated[field] = new[field]
    updated["prize_name"] = updated.get("prize_name") or updated.get("prize", "")
    updated["prize"] = updated.get("prize") or updated["prize_name"]
    if same_guid:
        # 같은 원본의 재수집: 제목/주소/출처/카테고리/태그도 최신으로 수정
        for field in ("title", "url", "source", "category", "tags"):
            if new.get(field):
                updated[field] = new[field]
    else:
        # 다른 언론사의 중복 기사: 제목은 더 정보가 많을 때만 교체
        if _title_score(new.get("title", "")) > _title_score(updated.get("title", "")):
            updated["title"] = new["title"]
        if updated.get("category") in (None, "", "etc") and new.get("category"):
            updated["category"] = new["category"]
        tags = list(updated.get("tags", []))
        for tag in new.get("tags", []):
            if tag not in tags:
                tags.append(tag)
        updated["tags"] = tags
    # 수집 내용은 새 수집분과 합집합으로 병합해 유실 없이 누적한다.
    description = merge_content_text(
        updated.get("description", ""), new.get("description", ""),
        DESCRIPTION_MAX_CHARS)
    content = merge_content_text(
        updated.get("content", ""), new.get("content", ""), CONTENT_MAX_CHARS)
    updated["description"], updated["content"] = trim_description_content(
        description, content)
    updated["event_name"] = updated.get("title", "")
    search_tags = list(updated.get("search_tags", []))
    for tag in new.get("search_tags", []):
        if tag not in search_tags:
            search_tags.append(tag)
    updated["search_tags"] = search_tags[:8]
    merged_guids = set(updated.get("merged_guids", [])) | set(new.get("merged_guids", []))
    if new.get("guid") and new["guid"] != updated["guid"]:
        merged_guids.add(new["guid"])
    merged_guids.discard(updated["guid"])
    updated["merged_guids"] = sorted(merged_guids)
    merged_titles = list(updated.get("merged_titles", []))
    for title in [new.get("title", "")] + list(new.get("merged_titles", [])):
        if title and title != updated["title"] and title not in merged_titles:
            merged_titles.append(title)
    updated["merged_titles"] = merged_titles[:30]
    updated["last_seen"] = today.isoformat()
    if any(updated.get(f) != before[f] for f in CONTENT_FIELDS):
        updated["updated_at"] = today.isoformat()
    return ensure_item_fields(updated)


def merge_items(existing: dict, collected: list[dict], today: date) -> dict:
    """기존 아카이브와 수집 결과를 병합한다.

    - 기존 아카이브 내부 중복부터 정리한다.
    - 이미 있는 이벤트(guid 일치, 병합된 alias guid, 유사 제목 중복)는
      새 항목을 만들지 않고 기존 항목을 제자리에서 갱신한다.
      guid와 first_seen(pubDate)은 고정해 새 알림이 다시 가지 않게 한다.
    """
    deduped, dup_groups = dedupe_items([ensure_item_fields(i) for i in existing.values()])
    if dup_groups:
        removed = sum(len(g) - 1 for g in dup_groups)
        log(f"[dedupe] 기존 아카이브 중복 {removed}건 병합 ({len(dup_groups)}묶음)")
        for group in dup_groups:
            titles = " / ".join(i["title"][:40] for i in group[:3])
            log(f"[dedupe]  - {len(group)}건: {titles}")
    merged = {item["guid"]: item for item in deduped}
    alias = {}
    for item in merged.values():
        for guid in item.get("merged_guids", []):
            alias[guid] = item["guid"]

    for item in collected:
        item = ensure_item_fields(item)
        target_guid = None
        same_guid = False
        if item["guid"] in merged:
            target_guid, same_guid = item["guid"], True
        elif item["guid"] in alias:
            target_guid = alias[item["guid"]]
        else:
            best = None
            for guid, candidate in merged.items():
                dup, score, _info = duplicate_score(candidate, item)
                if dup and (best is None or score > best[0]):
                    best = (score, guid)
            if best:
                target_guid = best[1]
        if target_guid:
            merged[target_guid] = _update_in_place(
                merged[target_guid], item, today, same_guid=same_guid)
            if item["guid"] != target_guid:
                alias[item["guid"]] = target_guid
        else:
            item = {**item, "first_seen": today.isoformat(),
                    "last_seen": today.isoformat(), "updated_at": today.isoformat(),
                    "merged_guids": sorted(set(item.get("merged_guids", [])) - {item["guid"]})}
            merged[item["guid"]] = ensure_item_fields(item)
    return merged


def in_feed(item: dict, today: date) -> bool:
    """오늘 <= (발표일 또는 마감일)+14일. 날짜 없으면 first_seen+14일.

    의미분석 후에도 실제 상품명이 없는 항목은 소스와 관계없이
    아카이브에는 남기되 피드에서는 숨긴다(is_hidden_no_prize_item).
    """
    if (is_trial_item(item) or is_hidden_no_prize_item(item)
            or is_hidden_non_event_item(item)):
        return False
    base = parse_date(item.get("announce_date") or "") or parse_date(item.get("end_date") or "")
    if base is None:
        base = parse_date(item.get("first_seen") or "") or today
    return today <= base + timedelta(days=RETENTION_DAYS)


def feed_guids(items: list[dict], today: date) -> set[str]:
    """현재 기준으로 피드에 포함되는 guid 집합 (변경 감지용)."""
    return {i["guid"] for i in items if in_feed(i, today)}


def item_description(item: dict) -> str:
    lines = [
        f"이벤트명: {item.get('event_name') or item.get('title') or empty_display(item)}",
        f"시작일: {item.get('start_date') or empty_display(item)}",
        f"종료일: {item.get('end_date') or empty_display(item)}",
        f"발표일: {item.get('announce_date') or empty_display(item)}",
        f"경품명: {item.get('prize_name') or item.get('prize') or empty_display(item)}",
        f"출처: {item.get('source', '')}",
    ]
    if is_unverified_item(item):
        lines.append("상태: ? 미확인 (응모 방법·기간·경품 근거 부족)")
    if item.get("tags"):
        lines.append("태그: " + ", ".join(item["tags"]))
    if item.get("search_tags"):
        lines.append("검색태그: " + ", ".join(item["search_tags"]))
    lines.append(item["url"])
    return "\n".join(lines)


def build_rss(items: list[dict], title: str, link: str, description: str, now: datetime,
              image_url: str | None = None, image_link: str | None = None) -> bytes:
    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = title
    ET.SubElement(channel, "link").text = link
    ET.SubElement(channel, "description").text = description
    ET.SubElement(channel, "language").text = "ko-KR"
    ET.SubElement(channel, "lastBuildDate").text = format_datetime(now)
    if image_url:
        image = ET.SubElement(channel, "image")
        ET.SubElement(image, "url").text = image_url
        ET.SubElement(image, "title").text = "DropRadar"
        ET.SubElement(image, "link").text = image_link or link
        ET.SubElement(image, "width").text = "144"
        ET.SubElement(image, "height").text = "144"
    for item in items:
        node = ET.SubElement(channel, "item")
        ET.SubElement(node, "title").text = item["title"]
        ET.SubElement(node, "link").text = item["url"]
        guid = ET.SubElement(node, "guid", {"isPermaLink": "false"})
        guid.text = item["guid"]
        first_seen = parse_date(item.get("first_seen") or "") or now.date()
        pub = datetime(first_seen.year, first_seen.month, first_seen.day, 9, 0, tzinfo=KST)
        ET.SubElement(node, "pubDate").text = format_datetime(pub)
        updated = parse_date(item.get("updated_at") or "") or first_seen
        upd = datetime(updated.year, updated.month, updated.day, 9, 0, tzinfo=KST)
        ET.SubElement(node, f"{{{ATOM_NS}}}updated").text = upd.isoformat()
        ET.SubElement(node, "description").text = item_description(item)
        ET.SubElement(node, "category").text = CATEGORIES.get(item.get("category", "etc"), "기타")
        ET.SubElement(node, f"{{{DROPRADAR_NS}}}eventName").text = (
            item.get("event_name") or item.get("title") or empty_display(item))
        ET.SubElement(node, f"{{{DROPRADAR_NS}}}startDate").text = item.get("start_date") or empty_display(item)
        ET.SubElement(node, f"{{{DROPRADAR_NS}}}endDate").text = item.get("end_date") or empty_display(item)
        ET.SubElement(node, f"{{{DROPRADAR_NS}}}announceDate").text = item.get("announce_date") or empty_display(item)
        ET.SubElement(node, f"{{{DROPRADAR_NS}}}prizeName").text = (
            item.get("prize_name") or item.get("prize") or empty_display(item))
        ET.SubElement(node, f"{{{DROPRADAR_NS}}}searchTags").text = (
            ", ".join(item.get("search_tags") or []))
        ET.SubElement(node, f"{{{DROPRADAR_NS}}}robotsBlocked").text = (
            "true" if item.get("robots_blocked") else "false")
        ET.SubElement(node, f"{{{DROPRADAR_NS}}}status").text = item_status(item)
        ET.SubElement(node, f"{{{DROPRADAR_NS}}}isEvent").text = (
            "true" if item.get("is_event") is True else
            "false" if item.get("is_event") is False else "")
        ET.SubElement(node, f"{{{DROPRADAR_NS}}}eventSignals").text = (
            ", ".join(item.get("event_signals") or []))
        ET.SubElement(node, f"{{{DROPRADAR_NS}}}unverified").text = (
            "true" if is_unverified_item(item) else "false")
        ET.SubElement(node, f"{{{DROPRADAR_NS}}}unverifiedReasons").text = (
            ", ".join(unverified_reasons(item)))
        # 병합으로 흡수된 guid 목록. 앱이 동일 이벤트 즐겨찾기를
        # 그룹으로 함께 적용할 수 있게 쉼표로 나눠 싣는다(자기 guid 제외).
        ET.SubElement(node, f"{{{DROPRADAR_NS}}}mergedGuids").text = ", ".join(
            sorted({g for g in (item.get("merged_guids") or [])
                    if g and g != item.get("guid")}))
    ET.indent(rss, space="  ")
    return ET.tostring(rss, encoding="utf-8", xml_declaration=True)


def sort_items(items: list[dict]) -> list[dict]:
    """처음 발견한 날짜 최신순, 같은 날이면 마감 임박순."""
    by_deadline = sorted(items, key=lambda i: i.get("end_date") or "9999-12-31")
    return sorted(by_deadline, key=lambda i: i.get("first_seen") or "", reverse=True)


def bot_enabled(config: dict) -> bool:
    """봇 전체 on/off. config의 bot.enabled가 false면 수집하지 않는다."""
    return bool(config.get("bot", {}).get("enabled", True))


def fetch_remote_bot_settings(config: dict) -> dict:
    """관리자 페이지가 Supabase bot_settings에 저장한 on/off를 읽는다.

    publishable key(공개 키)로 읽기만 한다. 테이블이 없거나 네트워크가
    안 되면 빈 dict를 돌려 config 설정을 그대로 쓴다.
    반환: {"bot_enabled": bool, "source_<이름>_enabled": bool, ...}
    """
    bot_cfg = config.get("bot", {})
    url = bot_cfg.get("settings_url", "")
    key = bot_cfg.get("settings_publishable_key", "")
    if not url or not key:
        return {}
    try:
        req = urllib.request.Request(
            url.rstrip("/") + "/rest/v1/bot_settings?select=key,value",
            headers={"apikey": key, "Authorization": f"Bearer {key}"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            rows = json.loads(resp.read().decode("utf-8"))
        settings = {r["key"]: r["value"] for r in rows
                    if isinstance(r, dict) and "key" in r}
        if settings:
            log(f"[bot] 관리자 설정 적용: {settings}")
        return settings
    except Exception as e:  # noqa: BLE001 - 설정 못 읽으면 config대로
        log(f"[bot] 관리자 설정 읽기 실패(무시): {e}")
        return {}


def apply_bot_settings(config: dict, settings: dict) -> dict:
    """관리자 on/off 설정을 config에 반영한 복사본을 돌려준다."""
    if not settings:
        return config
    config = json.loads(json.dumps(config))
    if "bot_enabled" in settings:
        config.setdefault("bot", {})["enabled"] = bool(settings["bot_enabled"])
    for name, cfg in config.get("sources", {}).items():
        key = f"source_{name}_enabled"
        if key in settings:
            cfg["enabled"] = bool(settings[key])
    return config


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="DropRadar 경품 이벤트 RSS 수집기")
    parser.add_argument("--config", default=str(ROOT / "config.json"))
    parser.add_argument("--today", default=None, help="기준 날짜 YYYY-MM-DD (테스트용)")
    parser.add_argument("--merge-archives", nargs="+", default=None,
                        metavar="DATA_JSON",
                        help="여러 data.json을 병합해 docs/ 출력물을 재생성한다"
                             " (워크플로 rebase 충돌 해결용)")
    args = parser.parse_args(argv)

    config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    config = apply_bot_settings(config, fetch_remote_bot_settings(config))

    if args.merge_archives:
        item_lists = []
        for path in args.merge_archives:
            archive = json.loads(Path(path).read_text(encoding="utf-8"))
            item_lists.append(archive.get("items", []))
        merged = merge_archive_items(*item_lists)
        feed_items = write_outputs(merged, config, datetime.now(KST),
                                   ROOT / "docs")
        final = json.loads((ROOT / "docs" / "data.json").read_text(
            encoding="utf-8"))["count"]
        log(f"[merge-archives] 입력 {[len(i) for i in item_lists]}건 → "
            f"병합·중복제거 후 아카이브 {final}건, RSS 포함 {len(feed_items)}건")
        return 0
    today = parse_date(args.today) if args.today else datetime.now(KST).date()
    now = datetime.now(KST)
    docs = ROOT / "docs"
    (docs / "feeds").mkdir(parents=True, exist_ok=True)

    data_path = docs / "data.json"
    existing = {}
    if data_path.exists():
        try:
            archive = json.loads(data_path.read_text(encoding="utf-8"))
            existing = {i["guid"]: i for i in archive.get("items", [])}
        except (json.JSONDecodeError, KeyError) as e:
            log(f"[warn] 기존 data.json 읽기 실패, 새로 시작: {e}")

    existing = {g: ensure_item_fields(i) for g, i in prune_disabled_sources(existing, config).items()}

    collected: list[dict] = []
    stats = {}
    if not bot_enabled(config):
        log("[bot] 봇이 꺼져 있어 수집을 건너뜁니다 (config bot.enabled / 관리자 설정)")
        merged = merge_items(existing, [], today)
        all_items = sort_items([ensure_item_fields(i) for i in merged.values()])
        feed_items = write_outputs(all_items, config, now, docs)
        log(f"아카이브 전체 {len(all_items)}건, RSS 포함 {len(feed_items)}건")
        return 0
    for name, cfg in config.get("sources", {}).items():
        if not cfg.get("enabled", True):
            continue
        collector = COLLECTORS.get(name)
        if not collector:
            log(f"[warn] 알 수 없는 소스: {name}")
            continue
        try:
            found = collector(cfg, existing, today)
            stats[name] = len(found)
            collected.extend(found)
            log(f"[{name}] 수집 {len(found)}건")
        except Exception as e:  # noqa: BLE001 - 한 소스 실패해도 나머지는 계속
            stats[name] = f"실패: {e}"
            log(f"[{name}] 수집 실패: {e}")

    merged = merge_items(existing, collected, today)
    all_items = sort_items([ensure_item_fields(i) for i in merged.values()])
    feed_items = write_outputs(all_items, config, now, docs)

    log(f"소스별: {stats}")
    log(f"아카이브 전체 {len(all_items)}건, RSS 포함 {len(feed_items)}건")
    by_cat = {}
    for i in feed_items:
        by_cat[i.get("category", "etc")] = by_cat.get(i.get("category", "etc"), 0) + 1
    log(f"카테고리별(RSS): {by_cat}")
    return 0


def write_outputs(all_items: list[dict], config: dict, now: datetime,
                  docs: Path | None = None) -> list[dict]:
    """아카이브(data.json)와 RSS/카테고리 피드를 다시 쓴다.

    enrich.py(의미분석)도 같은 경로로 재생성할 수 있게 분리했다.
    반환값은 RSS에 포함된 항목 목록.
    """
    docs = docs or (ROOT / "docs")
    (docs / "feeds").mkdir(parents=True, exist_ok=True)
    today = now.date()
    # 출력 직전에도 중복을 병합한다. 의미분석(enrich)으로 상품명·날짜가
    # 채워진 뒤에야 드러나는 중복까지 아카이브·피드에서 하나로 만든다.
    # 국내만: 기존 아카이브에 섞인 해외 항목도 출력 때 정리한다.
    domestic = [i for i in all_items if not is_foreign_item(i)]
    if len(domestic) != len(all_items):
        log(f"[filter] 해외 항목 {len(all_items) - len(domestic)}건 제거 (국내만 수집)")
    non_blog = [i for i in domestic if not is_blog_item(i)]
    if len(non_blog) != len(domestic):
        log(f"[filter] 블로그 페이지 항목 {len(domestic) - len(non_blog)}건 제거")
    domestic = non_blog
    non_trial = [i for i in domestic if not is_trial_item(i)]
    if len(non_trial) != len(domestic):
        log(f"[filter] 체험단/체험형 항목 {len(domestic) - len(non_trial)}건 제거")
    domestic = non_trial
    deduped, dup_groups = dedupe_items(
        [ensure_item_fields(i) for i in domestic])
    if dup_groups:
        removed = sum(len(g) - 1 for g in dup_groups)
        log(f"[dedupe] 출력 전 중복 {removed}건 병합 ({len(dup_groups)}묶음)")
        for group in dup_groups:
            titles = " / ".join(i["title"][:40] for i in group[:3])
            log(f"[dedupe]  - {len(group)}건: {titles}")
    all_items = sort_items(deduped)
    feed_items = [i for i in all_items if in_feed(i, today)]
    hidden = [i for i in all_items if is_hidden_no_prize_item(i)]
    if hidden:
        log(f"[filter] 의미분석 후에도 실제 상품명 없어 피드에서 숨김 {len(hidden)}건 "
            f"(아카이브에는 보관)")
    non_events = [i for i in all_items if is_hidden_non_event_item(i)]
    if non_events:
        log(f"[filter] 실제 응모 이벤트가 아니라고 판정돼 피드에서 숨김 "
            f"{len(non_events)}건 (아카이브에는 보관)")

    base_url = config.get("base_url", "").rstrip("/") + "/"
    site_title = config.get("title", "DropRadar")
    image_url = f"{base_url}icon.svg"
    (docs / "rss.xml").write_bytes(build_rss(
        feed_items, site_title, base_url,
        "사람들이 좋아할 만한 경품 응모 이벤트 모음 (구글 뉴스·다나와)", now,
        image_url=image_url, image_link=base_url))
    for slug, label in CATEGORIES.items():
        cat_items = [i for i in feed_items if i.get("category") == slug]
        (docs / "feeds" / f"{slug}.xml").write_bytes(build_rss(
            cat_items, f"{site_title} - {label}", f"{base_url}feeds/{slug}.xml",
            f"{label} 경품 응모 이벤트", now,
            image_url=image_url, image_link=base_url))

    archive = {
        "generated_at": now.isoformat(),
        "count": len(all_items),
        "items": all_items,
    }
    (docs / "data.json").write_text(
        json.dumps(archive, ensure_ascii=False, indent=2), encoding="utf-8")
    return feed_items


if __name__ == "__main__":
    sys.exit(main())

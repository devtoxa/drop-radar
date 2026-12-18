#!/usr/bin/env python3
"""DropRadar 경품 이벤트 RSS 수집기.

다나와·퀘이사존·컴퓨존 이벤트와 구글 뉴스 검색 RSS에서 경품 응모 이벤트를
모아 docs/rss.xml, docs/feeds/<category>.xml, docs/data.json 을 생성한다.
Python 표준 라이브러리만 사용한다.

누적 규칙:
- 개수 제한 없음. guid 고정, pubDate는 처음 발견한 날짜(first_seen)로 고정.
- RSS 포함 조건: 오늘 <= (당첨 발표일 또는 마감일) + 14일.
  날짜가 전혀 없으면 처음 발견 후 14일까지만 포함.
- 전체 기록은 docs/data.json 아카이브에 계속 보관한다.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
KST = timezone(timedelta(hours=9))
USER_AGENT = "DropRadar/1.0 (personal RSS aggregator; +https://github.com/devtoxa/drop-radar)"
RETENTION_DAYS = 14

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
    ("life-food", ["상품권", "기프티콘", "커피", "치킨", "배달", "식품", "음료", "맥주", "과자", "마트", "편의점"]),
    ("home-digital", ["TV", "냉장고", "세탁기", "에어컨", "청소기", "스마트폰", "휴대폰", "노트북", "태블릿", "워치", "이어폰", "헤드폰", "카메라", "가전"]),
    ("pc-it", ["그래픽카드", "키보드", "마우스", "모니터", "SSD", "메모리", "메인보드", "CPU", "케이스", "쿨러", "파워", "게이밍", "PC", "컴퓨터", "노트북", "공유기", "헤드셋"]),
]

EXCLUDE_PATTERNS = [
    r"당첨자\s*발표",
    r"당첨\s*(안내|명단|결과)",
    r"이벤트\s*종료",
    r"종료된\s*이벤트",
    r"채용",
    r"공모전",
    r"입찰",
    r"설명회",
]
PRIZE_SIGNALS = ["경품", "추첨", "응모", "증정", "당첨", "선물", "룰렛", "퀴즈", "댓글", "설문", "체험단", "구매왕", "후기", "래플", "이벤트"]
SALE_ONLY = ["특가", "할인", "세일", "프로모션", "기획전", "창고대방출", "적립"]


# ---------------------------------------------------------------- 유틸

def log(msg: str) -> None:
    print(msg, flush=True)


def clean_text(raw: str) -> str:
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def fetch(url: str, delay: float = 0.4, timeout: int = 20) -> str:
    """URL을 가져와 문자열로 반환. 403 등 차단은 우회하지 않고 예외를 던진다."""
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
    haystack = f"{title} {prize}"
    best, best_score = default, 0
    for slug, keywords in CATEGORY_KEYWORDS:
        score = sum(1 for kw in keywords if kw.lower() in haystack.lower())
        if score > best_score:
            best, best_score = slug, score
    return best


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


def new_item(source, source_name, source_id, title, url, start=None, end=None,
             announce=None, prize="", default_category="etc", extra_tags_text=""):
    title = re.sub(r"\s*\(새 창\)\s*$", "", title).strip()
    return {
        "guid": make_guid(source, source_id, url),
        "title": title,
        "url": normalize_url(url),
        "source": source_name,
        "source_key": source,
        "start_date": start.isoformat() if start else None,
        "end_date": end.isoformat() if end else None,
        "announce_date": announce.isoformat() if announce else None,
        "prize": (prize or "").strip(),
        "category": classify(title, prize, default_category),
        "tags": make_tags(title, extra_tags_text),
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
            start, end = parse_period(period)
            item = new_item("danawa", "다나와", source_id, title, detail_url,
                            start, end, parse_date(announce),
                            default_category="pc-it", extra_tags_text=ev_type)
            if ev_type == "체험단" and "체험단" not in item["tags"]:
                item["tags"].append("체험단")
            page_items.append(item)
        if not page_items:
            break
        items.extend(page_items)
        log(f"[danawa] page {page}: {len(page_items)}건")
    # 상세 페이지에서 경품 추출 (이미 아카이브에 경품이 있으면 건너뜀)
    for item in items:
        old = existing.get(item["guid"])
        if old and old.get("prize"):
            item["prize"] = old["prize"]
            item["category"] = classify(item["title"], item["prize"], "pc-it")
            continue
        try:
            detail = fetch(item["url"], delay=delay)
            prize = extract_danawa_prize(detail)
            if prize:
                item["prize"] = prize
                item["category"] = classify(item["title"], prize, "pc-it")
        except Exception as e:  # noqa: BLE001 - 한 건 실패해도 계속
            log(f"[danawa] 상세 실패 {item['url']}: {e}")
    return [i for i in items if not is_excluded(i["title"])]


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
        if item and not is_excluded(item["title"]):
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
                    prize=prize, default_category="pc-it")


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
        if old and old.get("title"):
            item = new_item("compuzone", "컴퓨존", event_no, old["title"], url, start, end,
                            parse_date(old.get("announce_date") or ""), prize=old.get("prize", ""),
                            default_category="pc-it", extra_tags_text=" ".join(old.get("tags", [])))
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
                    default_category="pc-it", extra_tags_text=rule)
    if rule and "후기" in rule and "구매필요" not in item["tags"]:
        item["tags"].append("구매필요")
    if rule and "구매왕" in rule and "구매필요" not in item["tags"]:
        item["tags"].append("구매필요")
    return item


# ---------------------------------------------------------------- 구글 뉴스

def collect_google_news(cfg: dict, existing: dict, today: date) -> list[dict]:
    delay = cfg.get("delay", 0.4)
    items = []
    for query in cfg.get("queries", []):
        url = ("https://news.google.com/rss/search?q=" + urllib.parse.quote(query)
               + "&hl=ko&gl=KR&ceid=KR:ko")
        try:
            xml_text = fetch(url, delay=delay)
        except Exception as e:  # noqa: BLE001
            log(f"[google_news] 검색 실패 '{query}': {e}")
            continue
        try:
            root = ET.fromstring(xml_text)
        except ET.ParseError as e:
            log(f"[google_news] XML 파싱 실패 '{query}': {e}")
            continue
        count = 0
        for node in root.findall("./channel/item"):
            title = (node.findtext("title") or "").strip()
            link = (node.findtext("link") or "").strip()
            source_name = (node.findtext("source") or "구글 뉴스").strip()
            if not title or not link:
                continue
            # 제목 끝의 " - 언론사" 제거
            title = re.sub(r"\s+-\s+[^-]{1,30}$", "", title).strip()
            if is_excluded(title):
                continue
            # '경품'만 언급한 일반 기사(봇테크 등)를 거르기 위해 행사 신호를 요구한다.
            if not any(s in title for s in ["이벤트", "추첨", "응모", "증정", "행사", "퀴즈", "룰렛", "체험단"]):
                continue
            start, end = parse_period(title)
            announce = None
            m = re.search(r"발표[^0-9]*(20\d{2}[.\-/]\d{1,2}[.\-/]\d{1,2})", title)
            if m:
                announce = parse_date(m.group(1))
            item = new_item("google_news", f"구글 뉴스({source_name})", "", title, link,
                            start, end, announce, default_category="etc")
            items.append(item)
            count += 1
        log(f"[google_news] '{query}': {count}건")
    return items


COLLECTORS = {
    "danawa": collect_danawa,
    "quasarzone": collect_quasarzone,
    "compuzone": collect_compuzone,
    "google_news": collect_google_news,
}


# ---------------------------------------------------------------- 병합/출력

def normalize_title(title: str) -> str:
    return re.sub(r"[^0-9a-z가-힣]", "", title.lower())


def merge_items(existing: dict, collected: list[dict], today: date) -> dict:
    """기존 아카이브와 수집 결과를 병합한다. first_seen은 유지한다."""
    merged = dict(existing)
    # 제목+마감일이 같은 다른 출처 항목은 중복으로 보고 합친다.
    title_index = {}
    for guid, item in merged.items():
        key = (normalize_title(item.get("title", "")), item.get("end_date"))
        if key[0]:
            title_index.setdefault(key, guid)
    for item in collected:
        guid = item["guid"]
        if guid not in merged:
            key = (normalize_title(item["title"]), item.get("end_date"))
            dup_guid = title_index.get(key)
            if dup_guid and dup_guid != guid:
                guid = dup_guid
                item = {**item, "guid": guid}
        if guid in merged:
            old = merged[guid]
            updated = {**old}
            for field in ["title", "url", "source", "start_date", "end_date",
                          "announce_date", "prize", "category", "tags"]:
                if item.get(field):
                    updated[field] = item[field]
            updated["last_seen"] = today.isoformat()
            merged[guid] = updated
        else:
            item = {**item, "first_seen": today.isoformat(), "last_seen": today.isoformat()}
            merged[guid] = item
            key = (normalize_title(item["title"]), item.get("end_date"))
            if key[0]:
                title_index.setdefault(key, guid)
    return merged


def in_feed(item: dict, today: date) -> bool:
    """오늘 <= (발표일 또는 마감일)+14일. 날짜 없으면 first_seen+14일."""
    base = parse_date(item.get("announce_date") or "") or parse_date(item.get("end_date") or "")
    if base is None:
        base = parse_date(item.get("first_seen") or "") or today
    return today <= base + timedelta(days=RETENTION_DAYS)


def item_description(item: dict) -> str:
    lines = []
    if item.get("start_date") or item.get("end_date"):
        lines.append(f"기간: {item.get('start_date') or '?'} ~ {item.get('end_date') or '?'}")
    if item.get("announce_date"):
        lines.append(f"당첨 발표일: {item['announce_date']}")
    if item.get("prize"):
        lines.append(f"경품: {item['prize']}")
    lines.append(f"출처: {item.get('source', '')}")
    if item.get("tags"):
        lines.append("태그: " + ", ".join(item["tags"]))
    lines.append(item["url"])
    return "\n".join(lines)


def build_rss(items: list[dict], title: str, link: str, description: str, now: datetime) -> bytes:
    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = title
    ET.SubElement(channel, "link").text = link
    ET.SubElement(channel, "description").text = description
    ET.SubElement(channel, "language").text = "ko-KR"
    ET.SubElement(channel, "lastBuildDate").text = format_datetime(now)
    for item in items:
        node = ET.SubElement(channel, "item")
        ET.SubElement(node, "title").text = item["title"]
        ET.SubElement(node, "link").text = item["url"]
        guid = ET.SubElement(node, "guid", {"isPermaLink": "false"})
        guid.text = item["guid"]
        first_seen = parse_date(item.get("first_seen") or "") or now.date()
        pub = datetime(first_seen.year, first_seen.month, first_seen.day, 9, 0, tzinfo=KST)
        ET.SubElement(node, "pubDate").text = format_datetime(pub)
        ET.SubElement(node, "description").text = item_description(item)
        ET.SubElement(node, "category").text = CATEGORIES.get(item.get("category", "etc"), "기타")
    ET.indent(rss, space="  ")
    return ET.tostring(rss, encoding="utf-8", xml_declaration=True)


def sort_items(items: list[dict]) -> list[dict]:
    """처음 발견한 날짜 최신순, 같은 날이면 마감 임박순."""
    by_deadline = sorted(items, key=lambda i: i.get("end_date") or "9999-12-31")
    return sorted(by_deadline, key=lambda i: i.get("first_seen") or "", reverse=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="DropRadar 경품 이벤트 RSS 수집기")
    parser.add_argument("--config", default=str(ROOT / "config.json"))
    parser.add_argument("--today", default=None, help="기준 날짜 YYYY-MM-DD (테스트용)")
    args = parser.parse_args(argv)

    config = json.loads(Path(args.config).read_text(encoding="utf-8"))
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

    collected: list[dict] = []
    stats = {}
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
    all_items = sort_items(list(merged.values()))
    feed_items = [i for i in all_items if in_feed(i, today)]

    base_url = config.get("base_url", "").rstrip("/") + "/"
    site_title = config.get("title", "DropRadar")
    (docs / "rss.xml").write_bytes(build_rss(
        feed_items, site_title, base_url,
        "사람들이 좋아할 만한 경품 응모 이벤트 모음 (다나와·퀘이사존·컴퓨존·구글 뉴스)", now))
    for slug, label in CATEGORIES.items():
        cat_items = [i for i in feed_items if i.get("category") == slug]
        (docs / "feeds" / f"{slug}.xml").write_bytes(build_rss(
            cat_items, f"{site_title} - {label}", f"{base_url}feeds/{slug}.xml",
            f"{label} 경품 응모 이벤트", now))

    archive = {
        "generated_at": now.isoformat(),
        "count": len(all_items),
        "items": all_items,
    }
    data_path.write_text(json.dumps(archive, ensure_ascii=False, indent=2), encoding="utf-8")

    log(f"소스별: {stats}")
    log(f"아카이브 전체 {len(all_items)}건, RSS 포함 {len(feed_items)}건")
    by_cat = {}
    for i in feed_items:
        by_cat[i.get("category", "etc")] = by_cat.get(i.get("category", "etc"), 0) + 1
    log(f"카테고리별(RSS): {by_cat}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

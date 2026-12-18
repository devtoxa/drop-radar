# DropRadar

경품 이벤트 RSS 피드입니다.

사람들이 좋아할 만한 경품 응모 이벤트를 여러 웹에서 모아 RSS 피드로 만드는 프로젝트입니다.
GitHub Actions가 3시간마다 수집해 GitHub Pages(`docs/`)에 정적 파일로 배포합니다.
Python 표준 라이브러리만 사용하므로 외부 패키지 설치가 필요 없습니다.

## 피드 주소

배포 후 아래 주소로 구독할 수 있습니다.

- 통합: https://devtoxa.github.io/drop-radar/rss.xml
- 카테고리별: `feeds/pc-it.xml`, `feeds/home-digital.xml`, `feeds/life-food.xml`,
  `feeds/travel.xml`, `feeds/auto.xml`, `feeds/culture.xml`,
  `feeds/beauty-fashion.xml`, `feeds/etc.xml`
- 전체 아카이브 데이터: `data.json`

## 수집 소스

| 소스 | 방식 | 비고 |
|---|---|---|
| 다나와 이벤트 | 진행 중 목록(페이지네이션) + 상세 페이지 경품 추출 | 기간·당첨 발표일·유형 제공 |
| 퀘이사존 이벤트 | 이벤트 게시판 목록 + 상세 표(기간/발표일/경품) | 사이트가 자동 접근을 403으로 차단하면 그 회차는 건너뛰고 로그만 남김 (우회하지 않음) |
| 컴퓨존 이벤트존 | 배너 목록(기간) + 상세 제목·행사규정 | 경품이 이미지 안에만 있는 경우가 많아 경품 칸이 비을 수 있음 |
| 구글 뉴스 검색 RSS | 검색어별 피드(`when:7d`) | 새 이벤트 발견용. 기간·경품은 제목에서만 추정 |

범위는 PC/IT만이 아니라 가전·생활·여행·자동차·문화·뷰티 등 사람들이 좋아할 만한
경품 전반입니다. 당첨자 발표 글, 종료된 이벤트, 경품 없는 단순 특가/할인,
채용/공모전은 제외합니다. 구매가 필요한 이벤트와 체험단은 제외하지 않고
`구매필요`, `체험단` 태그로 구분해 포함합니다.

## 누적 규칙

- **개수 제한 없음.** 조건에 맞는 이벤트를 전부 누적합니다.
- `guid`는 출처+원본 ID(없으면 정규화 URL 해시)로 고정하고,
  `pubDate`는 처음 발견한 날짜로 고정해 중복 알림을 막습니다.
- RSS 포함 조건: **오늘 ≤ (당첨 발표일 또는 마감일) + 14일**.
  날짜가 전혀 없는 항목은 처음 발견 후 14일까지만 포함합니다.
- RSS에서 빠진 항목도 `docs/data.json` 아카이브에는 계속 보관됩니다.
  매 실행 때 기존 `data.json`을 읽어 `first_seen`을 유지하고 정보를 갱신합니다.
- 제목과 마감일이 같은 다른 출처 항목은 중복으로 보고 합칩니다.

## 실행 방법

```bash
python3 crawler.py            # 수집 + docs/rss.xml, docs/feeds/*.xml, docs/data.json 생성
python3 -m unittest discover -s tests -v   # 단위 테스트
```

한 소스가 실패해도 나머지는 계속 진행하고, 실패는 로그로 남습니다.
요청 간에는 짧은 지연(`config.json`의 `delay`)을 두고 User-Agent를 명시합니다.

## 소스/검색어 추가법

`config.json`에서 관리합니다.

- 구글 뉴스 검색어 추가: `sources.google_news.queries` 배열에 검색어 문자열을 추가하면 됩니다.
  예: `"\"경품 이벤트\" 캠핑 when:7d"`
- 소스 끄기/켜기: 각 소스의 `enabled`를 `false`/`true`로 바꿉니다.
- 수집량 조절: `max_pages`(다나와), `max_posts`(퀘이사존·컴퓨존), `delay`(요청 간 지연 초).
- 사이트 제목/주소: `title`, `base_url`(GitHub Pages 주소)을 바꿉니다.

새 사이트를 직접 수집하려면 `crawler.py`에 수집 함수를 추가하고 `COLLECTORS`에
등록한 뒤 `config.json`의 `sources`에 같은 이름으로 항목을 넣으면 됩니다.
수집 함수는 제목·주소·기간·발표일·경품·출처·카테고리·태그를 담은 dict 목록을
반환하면 됩니다(`new_item()` 헬퍼 참고).

## 자동 업데이트

`.github/workflows/update.yml`이 3시간 간격 cron과 수동 실행(`workflow_dispatch`)으로
크롤러를 돌리고, `docs/` 변경분을 커밋/푸시합니다. GitHub Pages 소스를
`main` 브랜치의 `/docs` 폴더로 설정하면 `rss.xml`에 바로 접근할 수 있습니다.
전부 무료 범위 안에서 동작합니다.

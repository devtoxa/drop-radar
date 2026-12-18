# DropRadar

경품 이벤트 RSS 피드와 Flutter 앱을 담은 단일 저장소입니다.

> 2026-12-18 기준 정리. 이후 규칙이 바뀌면 이 문서를 함께 업데이트합니다.
> 수집·의미분석·RSS 생성은 저장소 루트에서, 앱 소스는 `flutter/` 폴더에서 관리합니다.
> RSS 주소 https://devtoxa.github.io/drop_radar/rss.xml ·
> 앱 주소 https://devtoxa.github.io/drop_radar/app/
> Pages는 `main` 브랜치 `/docs`에서 배포되며, 앱 빌드 결과는 `docs/app/`에 커밋됩니다.

사람들이 좋아할 만한 경품 응모 이벤트를 여러 웹에서 모아 RSS 피드로 만드는 프로젝트입니다.
GitHub Actions가 하루 1회 새벽에 수집해(예정, 아래 자동 업데이트 참고) GitHub Pages(`docs/`)에 정적 파일로 배포합니다.
Python 표준 라이브러리만 사용하므로 외부 패키지 설치가 필요 없습니다.

## 피드 주소

배포 후 아래 주소로 구독할 수 있습니다.

- 통합: https://devtoxa.github.io/drop_radar/rss.xml
- 카테고리별: `feeds/pc-it.xml`, `feeds/home-digital.xml`, `feeds/life-food.xml`,
  `feeds/travel.xml`, `feeds/auto.xml`, `feeds/culture.xml`,
  `feeds/beauty-fashion.xml`, `feeds/etc.xml`
- 전체 아카이브 데이터: `data.json`

## 수집 소스

| 소스 | 방식 | 비고 |
|---|---|---|
| 빙 뉴스 검색 RSS | 국내(한글 제목·cc=KR) 최근 1주 검색어 피드 + 원본 기사 추출 | robots.txt 검사 후 허용된 경로만 수집 |
| 구글 뉴스 검색 RSS (주력) | 카테고리별 검색어 피드(`when:7d`) + 원본 기사 본문에서 날짜/경품 추출 | 429가 나면 검색 간격을 늘리고 로그를 남김 |
| 다나와 이벤트 | 진행 중 목록(페이지네이션) + 상세 페이지 경품 추출 | 시작일·종료일·발표일·경품명이 구조화돼 있음 |
| 퀘이사존/컴퓨존 | 파서는 남아 있지만 `enabled: false`로 비활성 | 켜면 다시 수집되며, 꺼진 소스의 아카이브 항목은 자동 정리됨 |

범위는 PC/IT만이 아니라 가전·생활·여행·자동차·문화·뷰티 등 사람들이 좋아할 만한
경품 전반입니다. 당첨자 발표 글, 종료·중단된 이벤트, 경품 없는 단순 특가/할인,
채용/공모전은 제외합니다. 구매가 필요한 이벤트와 체험단은 제외하지 않고
`구매필요`, `체험단` 태그로 구분해 포함합니다.

상품명(또는 상품명 리스트)이 나올 수 있는 항목 위주로 조금 더 거릅니다.
구글 뉴스 수집 단계에서는 강한 경품 신호(경품/추첨/응모/증정/당첨/선물/룰렛/래플)
나 상품 후보어(상품권/쿠폰/포인트/노트북 등)가 제목·설명에 있는 항목만 받습니다.
"감사 이벤트", "특별 행사"처럼 일반어만 있는 기사는 받지 않습니다.
이미 아카이브에 있는 항목은 소스(다나와 포함)와 경품 신호 강약에
관계없이, 의미분석 후에도 실제 상품명이 비어 있으면 피드에서 숨깁니다.
아직 의미분석 전인 항목은 다음 분석에서 상품명을 채울 기회를 주기 위해
피드에 남기지만, 앱에서는 실제 경품명이 확인된 이벤트만 표시합니다.
아카이브(`data.json`)에서는 지우지 않으므로 즐겨찾기 guid 참조는 깨지지
않고, 상품명이 채워지면 다시 나타납니다.

실제 응모 페이지가 없는 단순 기사도 거릅니다. 의미분석에서 실제 응모
가능한 이벤트인지(`is_event`)를 판정하는데, 응모/신청/참여 방법·응모
기간·당첨자 발표·이벤트 페이지 같은 실제 응모 신호가 있어야 이벤트로
인정하고, 경품 키워드만 있는 행사 보도·제품 소개·기부/캠페인 소식은
이벤트가 아닌 것으로 분류해 피드와 앱에서 숨깁니다(아카이브에는 남겨
guid 유지, 내용이 바뀌면 재판정). 다나와처럼 구조화된 이벤트 게시판
소스는 그대로 인정합니다. 앱도 RSS의 `dropradar:isEvent=false` 항목을
숨기며, 판정 전 항목은 상품명 기준으로 표시합니다. 워크플로 rebase
충돌 시에는 데이터 파일을 한쪽으로 덮지 않고 양쪽 `data.json`을
guid 단위로 병합(`crawler.py --merge-archives`)해 출력물을 재생성하므로,
중복 병합·의미분석 결과가 서로 사라지거나 흡수된 중복이 되살아나지
않습니다.

## 피드 항목 컬럼

각 RSS 항목 설명에 아래 컬럼이 항상 같은 순서로 표시됩니다.
날짜 값이 아직 없으면 `추적중`으로 표기합니다(수집·의미분석으로 계속
채우는 중이라는 뜻, 앱에서는 ? 표시). 경품명이 비어 있는 항목은 앱에
표시하지 않고, 의미분석 후에도 비어 있으면 피드에서도 숨깁니다.
robots.txt로 크롤링이 막혀 날짜 확인이 필요한 항목은
`직접 확인 필요`로 표기합니다(앱에서는 ! 표시).
내부 값은 어느 쪽도 null/빈 값으로 유지합니다.

```
이벤트명: ...
시작일: 2026-12-18
종료일: 2026-12-24
발표일: 2026-12-28
경품명: 네이버페이 포인트 2만원권 5명
출처: 다나와
```

기계가 읽을 수 있도록 `dropradar:eventName`, `dropradar:startDate`,
`dropradar:endDate`, `dropradar:announceDate`, `dropradar:prizeName`,
`dropradar:searchTags`, `dropradar:robotsBlocked`,
`dropradar:status`(`tracking`/`robots_blocked`/`complete`),
`dropradar:mergedGuids`(병합으로 흡수된 guid 목록, 쉼표 구분)
네임스페이스 요소도 함께 들어갑니다. `data.json`에는 `event_name`,
`start_date`, `end_date`, `announce_date`, `prize_name`, `search_tags`,
`merged_guids` 필드가 있습니다.
날짜와 경품명은 문맥 패턴으로만 추출하고 추정해서 만들지 않습니다.

## 업데이트 규칙

- RSS는 누적이 아니라 **업데이트 방식**입니다. 이미 있는 이벤트가 다시
  수집되면 새 항목을 쌓지 않고 기존 항목을 제자리에서 수정합니다.
- **개수 제한 없음.** 조건에 맞는 이벤트를 전부 보관합니다.
- `guid`는 출처+원본 ID(없으면 정규화 URL 해시)로 고정하고,
  `pubDate`는 처음 발견한 날짜로 고정해 중복 알림을 막습니다.
- RSS 포함 조건: **오늘 ≤ (당첨 발표일 또는 마감일) + 14일**.
  날짜가 전혀 없는 항목은 처음 발견 후 14일까지만 포함합니다.
- RSS에서 빠진 항목도 `docs/data.json` 아카이브에는 계속 보관됩니다.
  매 실행 때 기존 `data.json`을 읽어 `first_seen`을 유지하고 정보를 갱신합니다.
- 같은 이벤트가 여러 언론사로 중복 수집되면 제목 핵심 토큰 유사도, 같은
  원본 링크, 상품명+마감일+주최 토큰, 본문 겹침으로 묶어 대표 항목
  하나로 합칩니다. 의미분석으로 상품명·날짜가 채워진 뒤 드러나는 중복도
  출력 직전 병합으로 하나로 만들고, 앱 표시 단계에서도 한 번 더 걸러냅니다. 종료일/발표일이 서로 다르거나, 다나와 원본 ID가
  다르면 합치지 않습니다.
- 이미 있는 이벤트가 다시 수집되면 새 항목을 쌓지 않고 기존 항목을
  제자리에서 갱신합니다. `guid`와 `pubDate`는 고정하고, 제목·날짜·경품명
  등 내용은 최신·더 완전한 값으로 수정하며, 수정 시각은 `atom:updated`로
  표시합니다. 병합된 중복의 guid는 `merged_guids`에 기록해 다시 들어와도
  되살아나지 않습니다.

## 실행 방법

```bash
python3 crawler.py            # 수집 + docs/rss.xml, docs/feeds/*.xml, docs/data.json 생성
python3 -m unittest discover -s tests -v   # 단위 테스트
```

한 소스가 실패해도 나머지는 계속 진행하고, 실패는 로그로 남습니다.
요청 간에는 짧은 지연(`config.json`의 `delay`)을 두고 User-Agent를 명시합니다.

**robots.txt 준수**: 크롤링과 링크 본문 fetch 전에 대상 사이트의
robots.txt를 확인해 우리 User-Agent(`DropRadar`, 없으면 `*`)에 대해
Disallow된 경로는 열지 않습니다. robots.txt를 못 읽으면(네트워크 오류/5xx)
보수적으로 금지로 보고, 404/410이면 제한 없음으로 봅니다. 차단은 우회하지
않습니다. robots로 막힌 항목은 날짜/상품명을 억지로 채우지 않고
`robots_blocked` 상태로 남겨 "직접 확인 필요"로 표시합니다.
단, 구글 뉴스 검색 RSS 피드 경로(`news.google.com/rss/search`)는
구독해 읽으라고 공개된 피드라 robots.txt 검사에서 예외로 두어 계속
수집합니다. 예외는 이 피드 경로에만 한정하고, 기사 원본 링크 본문
fetch와 다른 사이트 크롤링은 계속 robots.txt를 준수합니다.

## 구조 다이어그램

```mermaid
flowchart LR
  A[수집 봇<br/>구글 뉴스·빙 뉴스·다나와] --> B[의미분석<br/>Qwen2.5-1.5B]
  B --> C[RSS 피드<br/>rss.xml · data.json]
  C --> D[Flutter 앱<br/>레이더·Search·캘린더·즐겨찾기]
  E[관리자 페이지<br/>본인 계정만] -->|봇 on/off| F[(Supabase<br/>bot_settings)]
  F -->|실행 시작 때 읽음| A
  D -->|즐겨찾기·로그인| G[(Supabase<br/>Auth·즐겨찾기)]
```

## 봇 on/off와 관리자 페이지

- 봇 전체: `config.json`의 `bot.enabled`를 `false`로 바꾸면 수집 실행이
  건너뛰어집니다. 소스별로는 각 소스의 `enabled`로 켜고 끕니다.
- 관리자 페이지: 앱 오른쪽 위 회원정보 메뉴의 "관리자"는 본인 계정
  (`louis.develog@gmail.com`)으로 로그인했을 때만 보입니다. 여기서 봇
  전체/소스별 on/off를 바꾸면 Supabase `bot_settings` 테이블에 저장되고,
  수집 봇이 실행 시작 때 읽어 다음 실행부터 반영합니다.
- 처음 한 번은 `flutter/supabase.sql`을 Supabase SQL Editor에서 실행해
  `bot_settings` 테이블과 관리자 전용 쓰기 정책(RLS)을 만들어야 합니다.
  비밀키는 코드에 넣지 않으며, 봇은 publishable key로 설정만 읽습니다.
- 수집 범위는 국내만입니다(한글 제목, 빙 뉴스 cc=KR). robots.txt 정책은
  새 소스에도 그대로 적용됩니다(차단 시 수집 안 함, 구글 뉴스 RSS 피드
  경로만 예외).

## 소스/검색어 추가법

`config.json`에서 관리합니다.

- 구글 뉴스 검색어 추가: `sources.google_news.queries` 배열에 검색어 문자열을 추가하면 됩니다.
  예: `"\"경품 이벤트\" 캠핑 when:7d"`
- 소스 끄기/켜기: 각 소스의 `enabled`를 `false`/`true`로 바꿉니다.
- 수집량 조절: `max_pages`(다나와), `delay`(요청 간 지연 초), 구글 뉴스의 `fetch_original`/`max_original_fetches`(원본 기사 추출).
- 사이트 제목/주소: `title`, `base_url`(GitHub Pages 주소)을 바꿉니다.

새 사이트를 직접 수집하려면 `crawler.py`에 수집 함수를 추가하고 `COLLECTORS`에
등록한 뒤 `config.json`의 `sources`에 같은 이름으로 항목을 넣으면 됩니다.
수집 함수는 제목·주소·기간·발표일·경품·출처·카테고리·태그를 담은 dict 목록을
반환하면 됩니다(`new_item()` 헬퍼 참고).

## 자동 업데이트

`.github/workflows/update.yml`이 하루 1회 새벽 cron(한국 시간 04:17,
UTC `17 19 * * *`로 변경 예정)과 수동 실행(`workflow_dispatch`)으로
크롤러를 돌리고, `docs/` 변경분을 커밋/푸시합니다. GitHub Pages 소스를
`main` 브랜치의 `/docs` 폴더로 설정하면 `rss.xml`에 바로 접근할 수 있습니다.
전부 무료 범위 안에서 동작합니다.

## 의미분석 보강 (enrich.py)

규칙 파서로 날짜·경품명을 못 채운 항목은 가벼운 로컬 LLM으로 한 번 더
추출합니다. API가 아니라 모델 파일을 GitHub Actions에서 직접 실행하는
방식이라 비용이 들지 않습니다.

- 모델: `Qwen/Qwen2.5-1.5B-Instruct-GGUF`의 Q4_K_M 양자화(약 1.1GB,
  Apache-2.0) + `llama-cpp-python`. 모델은 Actions 캐시에 저장돼
  처음 한 번만 다운로드합니다.
- `.github/workflows/enrich.yml`이 6시간 간격으로 실행되며, 수집
  워크플로(3시간)와 같은 concurrency 그룹을 써서 푸시가 겹치지 않습니다.
- 시작일/종료일/발표일/경품명 중 비어 있는 항목만, 제목이나 수집 내용이
  바뀐 경우에만 분석합니다(`semantic_hash`로 재처리 방지). 분석 입력은
  제목만이 아니라 수집 때 저장한 RSS 설명(`description`)과 원본 본문의
  날짜/경품 키워드 주변 발췌(`content`, 합쳐서 최대 약 800자)까지 포함합니다.
- 환각 방지: 모델이 낸 날짜는 원문에 월/일 숫자나 상대 표현(연말까지,
  크리스마스까지, 이달 말 등) 근거가 있을 때만 채택하고, 경품명은
  원문에 실제로 있는 문자열일 때만 채택합니다. 기존 값은 덮지 않습니다.
- **검색 태그 사전 분석**: 같은 프롬프트 출력에 `search_tags`(검색 태그,
  한국어 키워드 최대 8개: 상품 종류·브랜드·카테고리·동의어)를 함께 뽑아
  아카이브와 RSS `dropradar:searchTags`, `dropradar:robotsBlocked`,
`dropradar:status`(`tracking`/`robots_blocked`/`complete`)에 실어 앱 의미 검색에 씁니다.
  일반어(경품/이벤트 등)와 중복은 거르고, 날짜/상품명이 다 차 있어도
  태그가 없으면 분석 대상이 됩니다. 임베딩 벡터는 아직 없고, 나중에
  `search_embedding` 필드를 같은 항목에 붙일 수 있게 분리해 뒀습니다.
- **실제 응모 이벤트 판정**: 같은 출력에 `is_event`와 근거 신호
  `event_signals`(`entry_method`/`entry_period`/`announce`/`event_page`)를
  함께 뽑아 규칙 기반 신호와 결합해 검증합니다. 원문 근거 없는 모델
  신호는 버리고, 응모 신호가 전혀 없으면 보수적으로 제외합니다.
  판정 결과는 RSS `dropradar:isEvent`/`dropradar:eventSignals`에도 실립니다.
- 프롬프트는 RSS 컬럼(시작일/종료일/발표일/경품명/검색 태그/판정)에 맞는 JSON 객체
  하나만 출력하도록 지정돼 있고, 빈 값은 `null`입니다. "미정"/"추적중"
  같은 표시 문구는 모델 출력이 아니라 피드를 만들 때 붙입니다.
- **링크 본문 분석**: 상품명(경품명)이 비어 있거나 저장된 본문이 부족한
  항목은 의미분석 시점에 원본 링크를 직접 열어 본문을 분석합니다.
  구글 뉴스 링크는 canonical/og:url/meta refresh가 가리키는 원본 기사
  주소까지 따라갑니다. 본문에서 규칙으로 찾을 수 있는 값은 모델 없이
  먼저 채우고, 나머지는 경품 키워드 주변 발췌를 모델 입력에 넣습니다.
- **대상 서버 부담 최소화**: 링크 fetch는 동시 4개 이하, 같은 도메인은
  2개 이하에 요청 시작 간격 최소 1초로 제한합니다. 403/429 응답이면
  재시도하지 않고 그 도메인은 이번 실행에서 중단합니다(우회 없음).
  이미 본문이 저장된 항목은 링크를 다시 열지 않고, 링크 확인 후
  7일 안에는 다시 열지 않습니다(`link_checked_at`).
- **동적 시간 관리**: 항목별 평균 처리 시간을 재서, 시간 예산
  (기본 20분, 워크플로 제한 30분 안쪽)을 넘길 것 같은 항목은
  시작하지 않고 다음 실행으로 넘깁니다. 처리한 만큼은 저장·피드
  재생성하고 정상 종료합니다.
- 로컬 실행: `pip install -r requirements-enrich.txt` 후
  `python3 enrich.py` (`--dry-run`으로 대상만 확인 가능).

## 파일 구조

```
crawler.py              수집기 (표준 라이브러리만). 소스 수집·중복 제거·피드 생성
enrich.py               의미분석 보강 (링크 본문 분석 + 로컬 LLM 추출)
config.json             소스 on/off, 구글 뉴스 검색어, 수집 간격 등 설정
requirements-enrich.txt 의미분석 의존성 (llama-cpp-python, huggingface-hub)
tests/                  단위 테스트 (test_crawler.py, test_enrich.py)
docs/                   GitHub Pages 배포물 (rss.xml, feeds/*.xml, data.json, 로고/아이콘)
.github/workflows/      update.yml(수집 3시간), enrich.yml(의미분석 6시간)
```

테스트는 2026-12-18 기준 111개가 통과합니다
(`python3 -m unittest discover -s tests`).

## 비용

전부 무료 범위에서 동작합니다. 공개 저장소 GitHub Actions/Pages,
허깅페이스 공개 모델 다운로드(토큰 불필요, API 호출 없음)만 사용하며
유료 플랜 전환이나 결제수단 등록은 없습니다.

## Flutter 앱 (flutter/)

앱 주소: https://devtoxa.github.io/drop_radar/app/
랜딩: https://devtoxa.github.io/drop_radar/ (로고 클릭 시 앱 이동)

RSS를 가져와 Flutter 안에서 JSON 구조로 변환해 표시합니다. 하단 탭은
**레이더 / Search / 캘린더 / 즐겨찾기**이며 첫 화면은 레이더입니다.

- **레이더(메인)**: 화면 전체 패널에 이벤트 점 표시(시작 초록/마감 빨강/
  발표 파랑), 기간(7일/한달/전체)·날짜 종류(전체/시작/마감/발표)·
  상태(? 추적중/미확인 / ! 직접 확인 필요) 필터, 확대·이동, 점 클릭 시 상세 모달.
  지난 이벤트는 레이더에 표시하지 않음. 범례 전체/즐겨찾기 토글로
  즐겨찾기한 이벤트만 볼 수 있음(로그인 필요)
- **Search**: 검색과 목록을 하나로 합친 화면. 입력 중 비슷한 검색어·
  관련 이벤트 추천 박스(동의어·연관어·초성), 인기 키워드 가로 스크롤,
  카테고리 필터, 페이지당 8개. 검색어와 카테고리는 함께 적용되며,
  카테고리를 고른 상태에서 검색 0건이면 추천 상품 목록 없이 0건으로만
  표시되고, "전체"에서 0건일 때만 다른 경품을 추천합니다
- **캘린더**: 주간/월간, 날짜 칸 아이콘+짧은 이벤트명 리스트, 날짜 클릭
  시 표 형태 모달, 즐겨찾기만 필터
- **즐겨찾기**: 로그인하면 필터 표시·탭 선명, 비로그인은 탭 희미하게
  표시하고 누르면 로그인 안내. 지난 이벤트는 Search·캘린더·즐겨찾기에서
  회색으로 표시하고(목록은 취소선+만료됨 배지), 레이더에는 표시하지 않음.
  동일 이벤트는 즐겨찾기가 함께 처리되고 안내가 뜸
- 실제 경품명이 확인된 실제 응모 이벤트만 표시하고, 모바일 화면에 맞춰
  글자 잘림 없이 최적화(기간은 범례+짧은 날짜)
- 로그인: 이메일/비밀번호 직접 입력 + Google 로그인. Supabase 서울
  리전(ap-northeast-2) 프로젝트 사용, 테이블은 `event_categories`·
  `prize_events`(RSS guid PK)·`prize_favorites`(`auth.users` 연결만)
  정규화 구조에 RLS 적용
- 로컬 실행: `flutter run -d chrome --web-port=8080` (포트 8080 고정)

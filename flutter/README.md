# DropRadar Flutter 앱

![DropRadar 로고](assets/logo.png)

RSS 피드(`https://devtoxa.github.io/drop_radar/rss.xml`)를 가져와
Flutter 안에서 JSON 구조로 변환해 보여주는 학습용 앱입니다.

> 2026-12-18 기준 정리. 이후 기능이 바뀌면 이 문서를 함께 업데이트합니다.
> 수집·의미분석·RSS 생성은 [devtoxa/drop-radar](https://github.com/devtoxa/drop_radar)
> 저장소가 담당하고, 이 저장소는 앱 화면과 즐겨찾기를 담당합니다.
> 앱 주소: https://devtoxa.github.io/drop_radar/app/

- 앱을 열면 **레이더가 메인**으로 먼저 나옵니다. Search 탭은 검색과 목록을 하나로 합쳐, 상단
  검색 영역(구글 느낌: 가운데 로고 + 큰 검색창 + 인기 키워드·카테고리 칩)
  아래에 이벤트 목록이 바로 이어집니다. 검색하면 같은 화면에서 목록이
  관련도 순 결과로 바뀌고(검색 후에는 로고를 접어 목록을 넓게 봄),
  "검색 지우기"로 전체 목록(마감 임박 순)으로 돌아갑니다.
  입력 중에는 구글처럼 검색창 아래 작은 박스에 **비슷한 검색어**(최대 6개)와
  **관련 이벤트**(최대 3건)가 함께 뜨고, 추천을 누르거나 엔터를
  눌러야 검색이 실행됩니다(방향키+엔터, Esc 닫기 지원). 입력 중에는
  결과 목록을 전부 다시 나열하지 않으며, 확정된 검색 결과만 목록에
  관련도 순으로 보여줍니다.
  검색은 상품명·이벤트명·카테고리·설명을 의미분석해 관련도 순으로 보여줍니다
  (동의어 확장: 폰↔스마트폰, 상품권↔쿠폰·기프트카드 등, 띄어쓰기 무시, 유사도 점수, 외부 API 없음).
  RSS에 사전 분석 태그(`searchTags`)가 실리면 태그 일치를 가장 강하게 반영하고,
  태그가 없어도 상품명·이벤트명·설명에서 토큰과 개념어를 뽑아 추천합니다.
  연관어 사전으로 비슷한 것도 추천합니다(아이패드→태블릿·에어팟,
  치킨→음식·상품권, 커피→스타벅스·상품권). 브랜드↔제품(애플↔아이폰·
  에어팟, 삼성↔갤럭시·버즈), 편의점(CU·GS25), PC 부품 등도 확장하고,
  초성 입력(ㅇㅇㅍㄷ→아이패드)도 지원합니다. 검색 결과에서도 연관어
  이벤트가 정확한 일치 아래에 따라오고, 결과가 없으면 비슷한 검색어
  칩을 보여줍니다.
  인기 키워드 칩은 줄바꿈 없이 한 줄 가로 스크롤로 이어져 있어
  옆으로 밀거나 마우스 휠을 굴려 넘겨보며 바로 검색할 수 있습니다.
- 하단 탭은 **레이더 / Search / 캘린더 / 즐겨찾기** 4개입니다.
  즐겨찾기 탭은 비로그인에서 희미하게 표시되고 누르면 로그인 안내
  다이얼로그가 뜨며, 로그인하면 선명해집니다.
  레이더와 Search의 **카테고리 필터**와 캘린더 컨트롤의
  **"즐겨찾기만" 토글**은 로그인 상태에서만 표시됩니다.
  즐겨찾기 우선 정렬·강조 배치는 하지 않습니다.
- **즐겨찾기 관리 뷰**: 즐겨찾기 목록을 표 형태로 모아 보고 별 해제로
  관리합니다. 오른쪽 위 회원정보 메뉴의 "즐겨찾기 관리"로도 이동할 수
  있습니다(로그인 상태에서만 표시). 상품명이 없는 즐겨찾기도 여기서
  볼 수 있고, 이미 지난 것(종료일 경과·피드에서 사라짐)은 아래쪽에
  취소선+회색+**만료됨** 배지로 표시됩니다. 정렬은 마감 임박순,
  지난 것은 아래로 보냅니다.
- **Search 뷰**: 상단 검색 + 엑셀 표 느낌 격자(★ | 경품명/이벤트명 | 기간),
  카테고리·즐겨찾기 필터, 검색 전 마감 임박 순·검색 후 관련도 순,
  페이지당 8개 페이징. 모바일(520px 미만)에서는 기간을 범례
  (■ 시작 ■ 마감 ■ 발표) + 짧은 날짜(예: 12.18)로 줄이고, 표 여백·글자를
  좁혀 가로 넘침 없이 표시합니다(즐겨찾기·캘린더 모달 표도 동일).
  인기 키워드 칩은 내용 너비대로 늘어나는 한 줄 가로 스크롤이라
  글자가 잘리지 않습니다
- **캘린더 뷰**: 상단 탭에서 오늘/주간/월간/연간으로 나눠 봅니다. 모든 보기는 잔디 형태로 통일해, 칸 색이 진할수록 그날 이벤트가 많습니다. 오늘 탭은 전체/시작/마감/발표 내부 탭(잔디 칸)을 눌러 아래 목록을 종류별로 바꿔 보고 페이지당 8개로 페이징하며, 주간/월간 날짜 칸은 시작(초록)·마감(빨강)·발표(파랑) 세 줄의 색 농도와 건수로 표시합니다. 연간 탭은 연도 필터와 함께 한 해를 시작/마감/발표 세 표로 보여줍니다. 오늘 탭 목록 행을 누르면 모달 없이 이동 확인 후 이벤트 페이지로 이동하고, 주간/월간/연간 날짜나 칸을 누르면 그날 이벤트가 표 형태 모달(오른쪽 위 X·바깥 탭으로 닫기)로 열리며, 모달 위쪽 전체/시작/마감/발표 칩으로 종류별 필터가 가능하고(0건인 종류는 비활성), 제목 건수는 필터 적용 시 표시/전체로 바뀌며 목록은 페이지당 8개로 페이징됩니다.
- **레이더 뷰**: 화면 전체를 꽉 채우는 각진 직사각형 패널(모바일 세로에서는
  세로로, 태블릿/PC 가로에서는 가로로 길게 늘어남) + 동심 사각형 링, 스캐너
  회전 애니메이션(한 바퀴 8초). 범례·탐지 상태는 위쪽에 있고, 카테고리·
  즐겨찾기·상태·날짜 종류·탐지 범위·확대 컨트롤은 오른쪽 위 필터 아이콘
  하나로 합쳐 눌렀을 때만 패널로 펼쳐지며, 기본값과 다른 필터 수는 아이콘
  배지로 표시됩니다. 평소에는 접혀 있어 점이 찍히는 영역이 넓어집니다.
  필터 패널에서 날짜 종류
  (전체/시작/마감/발표), 탐지 범위(7일/한달/전체, 기본 7일), 상태
  (전체/?/!)를 함께 바꿀 수 있고, ?/!를 고르면
  범위가 전체로 맞춰집니다. 상태 버튼은 ?와 ! 기호만 표시하고, 화면
  위쪽 범례에 ?는 추적중, !는 직접 확인 필요라고 설명합니다.
  카테고리·즐겨찾기 필터와도 함께 동작합니다.
  핀치·마우스 휠·버튼으로 확대/축소/이동·초기화할 수 있고,
  확대·이동 중에도 패널 배경색이 화면 전체를 채우며 이동 범위를 제한해
  흰 여백이 드러나지 않습니다.
  점 하나 = 이벤트 하나(전체일 때는 가장 가까운 날짜, 날짜 종류를 고르면
  그 날짜 기준 링 구간·색). 같은 날짜 구간
  안에서는 guid 해시 기반으로 각도·반경을 분산하고 최소 간격을 보정해
  점들이 구간 전체 면적에 골고루 퍼집니다. 날짜가 없어 추적중인
  이벤트는 "전체" 범위의 바깥 구간에 ? 마커로, robots.txt로 수집이
  막힌 이벤트는 ! 마커(직접 확인 필요)로 퍼져 표시됩니다.
  점을 누르면 모달로 이벤트 상세(상품명·이벤트명·기간·즐겨찾기·이동 버튼)가
  열리고 오른쪽 위 X나 바깥 영역 탭으로 닫힙니다. 점과 ?/! 마커는
  누르기 쉽게 조금 크게 표시합니다.
  레이블 텍스트는 표시하지 않고 점만 표시하며, 상품명·이벤트명은 점을 눌렀을 때 모달에서 확인합니다.
  카테고리·즐겨찾기 필터로 탐지 대상을 좁힐 수 있습니다.
- 즐겨찾기는 Supabase 정규화 테이블에 회원별로 저장 (RLS로 본인 것만).
  즐겨찾기 관리 탭과 Search 즐겨찾기 필터에서는 피드에서 사라졌거나
  종료일이 지난 즐겨찾기도 회색 **만료됨** 배지와 함께 표시됩니다.
  동일 이벤트(병합된 guid·같은 링크·이벤트명+상품명+마감일이 같은 항목)는
  그룹으로 묶여, 하나를 즐겨찾기하면 전체가 함께 즐겨찾기되고 해제할 때도
  함께 해제됩니다. 여러 개가 한 번에 처리되면 "동일한 이벤트 N개가 함께
  즐겨찾기 처리됐어요" 안내가 뜹니다. 즐겨찾기 목록에는 동일 이벤트가
  대표 한 건만 표시됩니다.
- 날짜 색 규칙은 전 뷰 공통: 시작일 초록 / 마감일 빨강 / 발표일 파랑,
  지난/삭제된 이벤트(마감일 경과·피드에서 사라짐)는 회색. 레이더는
  탐지 범위 "전체"에서 바깥 구간 회색 점, Search·캘린더 모달·즐겨찾기는
  회색 배경+취소선+"만료됨" 배지(목록 아래쪽), 캘린더 지난 날짜 칸은
  회색 잔디로 표시됩니다.
- RSS는 누적이 아니라 업데이트 방식입니다. 이미 있는 이벤트는 기존
  항목이 수정되고, RSS에서 빠진 항목도 아카이브(`data.json`)에는 남습니다.
- 실제 경품명이 확인된 이벤트만 레이더/Search/캘린더에 표시합니다.
  경품명이 비어 있는 항목은 의미분석으로 채워진 뒤에 나타납니다.
  이미 즐겨찾기한 경품명 없는 항목은 즐겨찾기 관리 탭(과 Search
  "즐겨찾기만")에서 예외로 보여줘 해제/만료 확인이 가능합니다.
- 빈 날짜는 "미정"이 아니라 **추적중**으로 표시하고, 경품명은 확인됐지만
  robots.txt로 날짜 수집이 막힌 항목은 **직접 확인 필요**(!)로 구분해 표시
- 로그인: Supabase 이메일/비밀번호 직접 입력 + Google 로그인
- 앱바: DropRadar 로고를 누르면 레이더 메인으로 돌아가며 검색·필터·페이지가 초기화되고,
  도움말 아이콘으로 사용법 페이지, 회원정보 메뉴에서 즐겨찾기 관리 이동,
  오른쪽 위 전원 버튼으로 종료 확인 모달을 엽니다.
  웹에서는 창이 안 닫히면 탭을 닫으라는 안내 화면으로 대체됩니다.
- 테마: 네이버 느낌 연두·초록(`#03C75A`) + 검은 pill 카테고리 탭,
  카테고리별 아이콘/색상 카드

## 실행 순서

### 1. Supabase 준비 (한 번만)
1. Supabase 대시보드 → **SQL Editor** → `supabase.sql` 내용을 붙여넣고 **Run**
2. **Authentication → Sign In/Providers**에서 **Email 켜기**, **Google도 켜기**
   - Google을 켜려면 Google Cloud Console에서 OAuth 클라이언트 ID를 만들어야 합니다.
     1. [Google Cloud Console](https://console.cloud.google.com/apis/credentials) → **사용자 인증 정보 만들기 → OAuth 클라이언트 ID → 웹 애플리케이션**
     2. **승인된 리디렉션 URI**에 Supabase 콜백 주소 입력:
        `https://vsnxiflwjdhrkofzvejc.supabase.co/auth/v1/callback`
        (정확한 주소는 Supabase Google Provider 설정 화면에 표시됩니다)
     3. 발급된 **Client ID**와 **Client Secret**을 Supabase Google Provider 설정에 입력하고 저장
   - Client Secret은 Supabase 설정 화면에만 넣고, 코드나 저장소에는 넣지 마세요.
3. **Authentication → URL Configuration → Redirect URLs**에 아래 두 주소 추가
   - `http://localhost:8080/**` (로컬 실행)
   - `https://devtoxa.github.io/drop_radar/app/**` (온라인 배포)
   (기존 `http://localhost:3000/**`은 Next.js용이라 지우지 마세요. Site URL도 그대로 둡니다.)
4. **Project Settings → API**에서 Project URL과 publishable key 확인

### 2. 키 넣기
`lib/main.dart` 맨 위 두 줄을 본인 값으로 교체하세요.

```dart
const supabaseUrl = 'https://vsnxiflwjdhrkofzvejc.supabase.co'; // 서울 리전 프로젝트
const supabasePublishableKey = 'sb_publishable_...';
```

> secret key(`sb_secret_...`)는 앱에 넣으면 안 됩니다. publishable key만 넣으세요.
> 키를 안 넣어도 레이더·Search·캘린더는 동작하고, 즐겨찾기만 비활성화됩니다.

### 3. Flutter 프로젝트에 넣고 실행
새 프로젝트를 만들고 이 폴더의 `lib/main.dart`와 `pubspec.yaml`을 덮어쓰세요.

```bash
flutter create drop_radar
# 이 폴더의 lib/main.dart, pubspec.yaml 복사
flutter pub get
flutter run -d chrome --web-port=8080
```

## 구조 메모 (학습 포인트)

- `fetchEvents()`: RSS XML → `List<Map<String, String?>>`(JSON 구조) → `PrizeEvent` 모델.
  JSON 파일을 따로 만들지 않고 매번 변환합니다.
- 테이블은 정규화해서 3개로 나뉩니다. 회원 테이블은 따로 만들지 않고 `auth.users`를 그대로 씁니다.

  ```
  auth.users ─1:N─ prize_favorites ─N:1─ prize_events ─N:1─ event_categories
  ```

  - `auth.users`: 회원 (Supabase Auth 관리, 이메일·비밀번호·가입일)
  - `event_categories`: 카테고리 이름만 (중복 없음)
  - `prize_events`: 이벤트 정보는 여기 한 곳에만 (RSS guid가 PK)
  - `prize_favorites`: 회원↔이벤트 연결만 (`user_id`, `event_id`, 추가일)
  - 같은 이벤트를 여러 회원이 즐겨찾기해도 이벤트 정보는 1행만 저장됩니다.
  - 별을 누르면 카테고리 → 이벤트 → 즐겨찾기 순서로 upsert하고,
    즐겨찾기 목록은 조인(`prize_events(*, event_categories(name))`)으로 가져와 Search 필터에 병합합니다.
- 즐겨찾기 키는 RSS `guid`(`event_id`)라서, 피드에서 항목이 사라져도
  `prize_events`에 정보가 남아 즐겨찾기 관리 탭에 계속 보입니다.
- 별 토글은 `upsert(onConflict: 'user_id,event_id')` / `delete`로 처리합니다.
- 캘린더는 패키지 없이 직접 그린 월 달력입니다.

## GitHub Pages 배포 (온라인 동작)

`.github/workflows/deploy-pages.yml`이 들어 있어, 저장소에 푸시하면
GitHub Actions가 Flutter Web을 빌드해 Pages에 배포합니다.

1. GitHub에 `drop_radar_flutter` 저장소를 만들고 이 프로젝트를 푸시
   (VS Code 왼쪽 소스 제어 아이콘 → **Publish to GitHub**로도 가능)
2. 저장소 **Settings → Pages → Build and deployment → Source**를
   **GitHub Actions**로 선택
3. `main`(또는 `master`)에 푸시하면 자동 배포.
   주소는 `https://devtoxa.github.io/drop_radar/app/`

주의:

- `main.dart`의 Supabase URL/publishable key를 넣은 상태로 푸시해야
  온라인에서도 즐겨찾기가 동작합니다. publishable key는 공개돼도 되는 키이고,
  secret key는 절대 넣지 마세요.
- Supabase **Authentication → URL Configuration → Redirect URLs**에
  `https://devtoxa.github.io/drop_radar/app/**`도 추가하세요.
  (로컬용 `http://localhost:8080/**`와 함께 둘 다 유지)
- RSS 피드는 이미 공개 주소에서 가져오므로 온라인에서도 그대로 동작합니다.

## 파일 구조

```
lib/main.dart                    앱 전체 (뷰·모델·RSS 변환·Supabase 연동)
pubspec.yaml                     패키지 (material_ui, supabase_flutter, http, xml, url_launcher)
supabase.sql                     테이블·RLS·GRANT·마이그레이션 (SQL Editor에서 실행)
assets/                          로고/아이콘 PNG
web/                             Flutter Web 스캐폴드 (파비콘·매니페스트 포함)
.vscode/launch.json              로컬 실행 포트 8080 고정
.github/workflows/deploy-pages.yml  푸시 시 Flutter Web 빌드 → GitHub Pages 배포
.gitignore                       로컬 빌드 산출물·비밀값 파일 제외
```

## 남은 설정 (2026-12-18 기준)

- Google 로그인을 실제로 쓰려면 위 "실행 순서"의 Google Cloud OAuth
  클라이언트 생성과 Supabase Google Provider 활성화가 필요합니다.
- Supabase Redirect URLs에 로컬(`http://localhost:8080/**`)과
  온라인(`https://devtoxa.github.io/drop_radar/app/**`) 주소를
  모두 추가해야 회원가입 인증·Google 로그인이 제자리로 돌아옵니다.
- `supabase.sql` 실행 여부와 회원가입·즐겨찾기 동작은 본인 프로젝트에서
  한 번 확인이 필요합니다.

## 비용

전부 무료 범위에서 동작합니다. 공개 저장소 GitHub Actions/Pages와
Supabase 무료 플랜만 사용하며, 유료 플랜 전환이나 결제수단 등록은
없습니다.

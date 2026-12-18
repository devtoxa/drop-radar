#!/usr/bin/env bash
# 스테이징된 변경을 커밋하고, 실행 중 다른 커밋이 먼저 푸시됐으면
# 원격 변경 위로 rebase 해서 다시 푸시한다. (non-fast-forward 거부 방지)
#
# 사용법: commit-push.sh "<커밋 메시지>" <data|app>
#   data: 수집/의미분석. docs/ 데이터 파일 충돌 시 이번 실행 결과(분석 결과)를
#         우선하고, docs/app/ 은 원격(앱 배포 커밋)을 유지한다.
#   app : 앱 배포. docs/app/ 충돌 시 이번 빌드를 우선하고, 그 외 파일은
#         원격을 유지한다.
set -u

message="$1"
mode="$2"

git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"

if git diff --cached --quiet; then
  echo "변경 없음"
  exit 0
fi

git commit -m "$message"

# 데이터 파일 충돌은 한쪽을 통째로 고르지 않는다. 원격과 이번 실행의
# data.json을 guid 단위로 병합해 출력물을 재생성해야, 다른 쪽에서 한
# 중복 병합·의미분석 결과가 사라지거나 흡수된 중복이 되살아나지 않는다.
merge_data_conflicts() {
  local ours theirs
  ours="$(mktemp)" ; theirs="$(mktemp)"
  # rebase 중 stage 2 = 원격(origin/main), stage 3 = 이번 실행 커밋.
  # data.json 자체가 충돌이 아니면 각 커밋에서 직접 꺼낸다.
  git show :2:docs/data.json > "$ours" 2>/dev/null \
    || git show origin/main:docs/data.json > "$ours" 2>/dev/null \
    || echo '{"items":[]}' > "$ours"
  git show :3:docs/data.json > "$theirs" 2>/dev/null \
    || git show REBASE_HEAD:docs/data.json > "$theirs" 2>/dev/null \
    || echo '{"items":[]}' > "$theirs"
  if python3 crawler.py --merge-archives "$ours" "$theirs"; then
    git add docs/data.json docs/rss.xml docs/feeds
    rm -f "$ours" "$theirs"
    return 0
  fi
  echo "데이터 병합 재생성 실패. 이번 실행 결과를 우선합니다."
  rm -f "$ours" "$theirs"
  return 1
}

# rebase 충돌 해결. rebase 중에는 --ours 가 원격(origin/main),
# --theirs 가 다시 적용 중인 이번 실행 커밋이다.
resolve_conflicts() {
  local file side
  while [ -d .git/rebase-merge ] || [ -d .git/rebase-apply ]; do
    if [ "$mode" = "data" ] && git diff --name-only --diff-filter=U \
        | grep -Eq '^docs/(data\.json|rss\.xml|feeds/)'; then
      merge_data_conflicts || true
    fi
    for file in $(git diff --name-only --diff-filter=U); do
      case "$mode:$file" in
        data:docs/app/*) side=ours ;;    # 앱 배포 결과 유지
        data:*)          side=theirs ;;  # 분석/수집 결과 우선
        app:docs/app/*)  side=theirs ;;  # 이번 앱 빌드 우선
        app:*)           side=ours ;;    # 데이터 파일은 원격 유지
      esac
      if ! git checkout "--$side" -- "$file" 2>/dev/null; then
        # 고른 쪽에서 삭제된 파일이면 삭제를 받아들인다.
        git rm -f -q -- "$file" 2>/dev/null || true
      else
        git add -- "$file"
      fi
    done
    if ! GIT_EDITOR=true git rebase --continue; then
      # 해결할 충돌이 더 없는데도 실패하면 중단하고 알린다.
      if [ -z "$(git diff --name-only --diff-filter=U)" ]; then
        git rebase --abort || true
        return 1
      fi
    fi
  done
  return 0
}

for attempt in 1 2 3 4 5; do
  if git push origin HEAD:main; then
    echo "푸시 완료 (시도 $attempt)"
    exit 0
  fi
  echo "푸시 거부됨. 원격 변경을 가져와 rebase 후 재시도합니다 (시도 $attempt)"
  git fetch origin main || exit 1
  if ! git rebase origin/main; then
    if ! resolve_conflicts; then
      echo "rebase 충돌을 해결하지 못했습니다."
      exit 1
    fi
  fi
  sleep $((attempt * 5))
done

echo "5회 재시도 후에도 푸시하지 못했습니다."
exit 1

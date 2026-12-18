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

# rebase 충돌 해결. rebase 중에는 --ours 가 원격(origin/main),
# --theirs 가 다시 적용 중인 이번 실행 커밋이다.
resolve_conflicts() {
  local file side
  while [ -d .git/rebase-merge ] || [ -d .git/rebase-apply ]; do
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

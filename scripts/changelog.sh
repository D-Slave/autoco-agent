#!/usr/bin/env bash
# CHANGELOG.md에서 한 버전의 절(제목 줄 `## [X.Y.Z]` 아래부터 다음 `## ` 앞까지)을 출력한다.
# 릴리스 노트로 쓴다(scripts/package.sh --tag). 절이 없거나 비면 실패한다.
#   scripts/changelog.sh X.Y.Z [CHANGELOG 경로]
set -euo pipefail
VERSION=${1:?usage: scripts/changelog.sh X.Y.Z [CHANGELOG.md]}
FILE=${2:-"$(cd "$(dirname "$0")/.." && pwd -P)/CHANGELOG.md"}
[ -f "$FILE" ] || { echo "$FILE이 없습니다." >&2; exit 1; }
NOTES=$(awk -v head="## [$VERSION]" '
  index($0, head) == 1 { found = 1; next }
  found && /^## / { exit }
  found { print }
' "$FILE" | sed -e '/./,$!d')
if [ -z "$(printf '%s' "$NOTES" | tr -d '[:space:]')" ]; then
  echo "CHANGELOG.md에 [$VERSION] 절이 없거나 비었습니다." >&2
  exit 1
fi
printf '%s\n' "$NOTES"

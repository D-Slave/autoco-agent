#!/usr/bin/env bash
# 파이썬 잠금 파일(해시 포함)을 다시 만든다(설계 docs/specs/2026-12-08-p2.md 6.2).
#   requirements.lock      실행 의존성 + 빌드 도구
#   requirements-dev.lock  위 + 테스트·린트
# uv가 필요하다(개발자만). 받는 사람은 이 스크립트를 돌리지 않는다.
#
#   scripts/lock.sh            지금 잠금의 버전은 그대로 두고 해시만 다시 쓴다
#   scripts/lock.sh --upgrade  EXCLUDE_NEWER(기본: 2주 전) 이전에 올라온 최신 버전으로 올린다
set -euo pipefail
cd "$(dirname "$0")/.."

command -v uv >/dev/null 2>&1 || { echo "uv가 필요합니다(brew install uv)" >&2; exit 1; }

UPGRADE=0
[ "${1:-}" = "--upgrade" ] && UPGRADE=1
if [ -z "${EXCLUDE_NEWER:-}" ]; then
  EXCLUDE_NEWER=$(python3 -c 'import datetime as d; print((d.date.today() - d.timedelta(days=14)).isoformat())')
fi

compile() {
  local out=$1 own=$2
  shift 2
  local keep=()
  # 버전을 올리지 않을 때는 지금 잠금을 제약으로 준다(해시만 새로)
  if [ "$own" = keep ] && [ "$UPGRADE" = 0 ] && [ -f "$out" ]; then
    cp "$out" "$out.prev"
    keep=(-c "$out.prev")
  fi
  uv pip compile --quiet --universal --python-version 3.11 --generate-hashes \
    --exclude-newer "$EXCLUDE_NEWER" --no-emit-index-url \
    --custom-compile-command "scripts/lock.sh" \
    ${keep[@]+"${keep[@]}"} "$@" -o "$out"
  rm -f "$out.prev"
  # 제약 파일 표시는 지운다(다시 만들어도 같은 결과가 나오게)
  grep -v -e '^    #   -c ' "$out" > "$out.tmp"
  mv "$out.tmp" "$out"
}

# 개발 잠금을 먼저 만들고, 실행 잠금은 그 버전에 맞춘다(두 파일의 같은 패키지는 같은 버전)
compile requirements-dev.lock keep pyproject.toml requirements-build.in --extra dev
compile requirements.lock fresh pyproject.toml requirements-build.in -c requirements-dev.lock
echo "requirements.lock, requirements-dev.lock을 다시 만들었습니다(exclude-newer $EXCLUDE_NEWER)."

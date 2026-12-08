#!/usr/bin/env bash
# 화면 소스(web/)의 내용 해시를 출력한다. run.sh는 이 값이 src/autoco_agent/static/.web-stamp와 같으면
# 화면을 다시 빌드하지 않는다. 릴리스 묶음(scripts/package.sh)도 같은 값을 .web-stamp에 쓴다.
set -euo pipefail
cd "$(dirname "$0")/../web"

sha256() {
  # 표준 입력의 sha256(macOS는 shasum, Linux는 보통 sha256sum)
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum | cut -d' ' -f1
  else
    shasum -a 256 | cut -d' ' -f1
  fi
}

web_files() {
  # 화면 소스 목록(없는 경로는 건너뛴다)
  local p
  for p in app public components lib next.config.mjs package.json pnpm-lock.yaml tsconfig.json; do
    [ -e "$p" ] && find "$p" -type f -not -path '*/node_modules/*'
  done
  return 0
}

web_files | LC_ALL=C sort | while read -r f; do printf '%s\n' "$f"; cat "$f"; done | sha256

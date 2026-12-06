#!/usr/bin/env bash
# autoco-agent 실행(설계 docs/specs/2026-12-06-p0.md 3장):
#   점검 → (처음이거나 바뀌었으면) 설치·화면 빌드 → 데이터 폴더·열쇠 → 서버 → 브라우저 열기
#
# 옵션:
#   --reset-key    브라우저 열쇠를 새로 만든다(기존 세션은 모두 끊긴다)
#   --no-browser   브라우저를 열지 않는다(AUTOCO_AGENT_NO_BROWSER=1과 같다)
#   --port <n>     포트(AUTOCO_AGENT_PORT와 같다, 기본 7357)
# 환경변수: AUTOCO_AGENT_HOME(데이터 폴더, 기본 ~/.autoco-agent), AUTOCO_AGENT_PORT, AUTOCO_AGENT_NO_BROWSER
#
# 인터넷에서 스크립트를 받아 실행하지 않는다. 의존성은 잠금 파일(uv.lock 또는 requirements.lock)의 고정 버전만 설치한다.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")" && pwd -P)
cd "$ROOT"

RESET_KEY=0
NO_BROWSER=${AUTOCO_AGENT_NO_BROWSER:-0}
while [ $# -gt 0 ]; do
  case "$1" in
    --reset-key) RESET_KEY=1 ;;
    --no-browser) NO_BROWSER=1 ;;
    --port)
      [ $# -ge 2 ] || { echo "--port needs a value" >&2; exit 2; }
      export AUTOCO_AGENT_PORT="$2"
      shift ;;
    -h|--help)
      sed -n '2,12p' "$0"
      exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done
PORT=${AUTOCO_AGENT_PORT:-7357}
case "$PORT" in
  ''|*[!0-9]*) echo "port must be a number" >&2; exit 2 ;;
esac

say() { printf '%s\n' "$*"; }
warn() { printf '! %s\n' "$*" >&2; }
fail() { printf 'x %s\n' "$*" >&2; exit 1; }

# 1. OS·도구 점검 ---------------------------------------------------------------
[ "$(uname -s)" = "Darwin" ] || fail "P0는 macOS만 지원합니다(Linux·Windows WSL2는 P1)."

hash_files() {
  # 주어진 파일들의 내용 해시(없는 파일은 건너뛴다)
  local f
  for f in "$@"; do [ -f "$f" ] && { printf '%s\n' "$f"; cat "$f"; }; done | shasum -a 256 | cut -d' ' -f1
}

USE_UV=0
if command -v uv >/dev/null 2>&1; then
  USE_UV=1
fi

PYTHON=""
find_python() {
  local candidate
  for candidate in python3.13 python3.12 python3.11 python3; do
    if command -v "$candidate" >/dev/null 2>&1 &&
      "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
      PYTHON=$(command -v "$candidate")
      return 0
    fi
  done
  return 1
}
if [ "$USE_UV" = 0 ] && ! find_python; then
  fail "파이썬 3.11 이상 또는 uv가 필요합니다. 설치: brew install uv   (또는 brew install python@3.12)"
fi

# 화면 소스·빌드 결과
STATIC_DIR="$ROOT/src/autoco_agent/static"
web_files() {
  # 화면 소스 목록(없는 경로는 건너뛴다)
  local p
  for p in app public components lib next.config.mjs package.json pnpm-lock.yaml tsconfig.json; do
    [ -e "$p" ] && find "$p" -type f -not -path '*/node_modules/*'
  done
  return 0
}
WEB_HASH=$(cd "$ROOT/web" && web_files | LC_ALL=C sort | while read -r f; do printf '%s\n' "$f"; cat "$f"; done |
  shasum -a 256 | cut -d' ' -f1)
WEB_STAMP="$STATIC_DIR/.web-stamp"
NEED_WEB=1
if [ -f "$WEB_STAMP" ] && [ "$(cat "$WEB_STAMP")" = "$WEB_HASH" ]; then
  NEED_WEB=0
fi

PNPM=()
if [ "$NEED_WEB" = 1 ]; then
  command -v node >/dev/null 2>&1 || fail "화면을 빌드하려면 Node 20 이상이 필요합니다. 설치: brew install node"
  node -e 'process.exit(Number(process.versions.node.split(".")[0]) >= 20 ? 0 : 1)' ||
    fail "Node 20 이상이 필요합니다(지금 $(node --version)). 설치: brew install node"
  if command -v pnpm >/dev/null 2>&1; then
    PNPM=(pnpm)
  elif command -v corepack >/dev/null 2>&1; then
    PNPM=(corepack pnpm)
  else
    fail "pnpm이 필요합니다. 설치: corepack enable pnpm   (또는 brew install pnpm)"
  fi
fi

# 2. claude·gh 로그인(없어도 띄우고 화면 '환경 점검'에 빨간 표시) --------------------
if ! command -v claude >/dev/null 2>&1; then
  warn "claude CLI가 없습니다. 설계 노드를 쓰려면 Claude Code를 설치하고 로그인하세요."
fi
if ! command -v gh >/dev/null 2>&1; then
  warn "gh CLI가 없습니다. 설치: brew install gh  그 뒤 gh auth login"
elif ! gh auth status >/dev/null 2>&1; then
  warn "gh에 로그인돼 있지 않습니다. 터미널에서 gh auth login을 실행하세요."
fi

# 3. 파이썬 의존성(.venv) -------------------------------------------------------------
VENV="$ROOT/.venv"
PY_STAMP="$VENV/.autoco-stamp"
if [ "$USE_UV" = 1 ] && [ -f "$ROOT/uv.lock" ]; then
  PY_HASH="uv:$(hash_files pyproject.toml uv.lock)"
else
  PY_HASH="pip:$(hash_files pyproject.toml requirements.lock)"
fi
if [ ! -x "$VENV/bin/python" ] || [ ! -f "$PY_STAMP" ] || [ "$(cat "$PY_STAMP")" != "$PY_HASH" ]; then
  say "파이썬 의존성을 설치합니다(.venv)..."
  if [ "$USE_UV" = 1 ] && [ -f "$ROOT/uv.lock" ]; then
    uv sync --frozen --no-dev
  elif [ "$USE_UV" = 1 ]; then
    [ -x "$VENV/bin/python" ] || uv venv --python ">=3.11" "$VENV"
    uv pip install --python "$VENV/bin/python" -r requirements.lock
    uv pip install --python "$VENV/bin/python" --no-deps -e .
  else
    [ -x "$VENV/bin/python" ] || "$PYTHON" -m venv "$VENV"
    "$VENV/bin/python" -m pip install --quiet --disable-pip-version-check -r requirements.lock
    "$VENV/bin/python" -m pip install --quiet --disable-pip-version-check --no-deps -e .
  fi
  printf '%s' "$PY_HASH" > "$PY_STAMP"
fi
PY="$VENV/bin/python"

# 화면 빌드 ------------------------------------------------------------------------
if [ "$NEED_WEB" = 1 ]; then
  say "화면을 빌드합니다(web → src/autoco_agent/static)..."
  (cd "$ROOT/web" && "${PNPM[@]}" install --frozen-lockfile && NEXT_TELEMETRY_DISABLED=1 "${PNPM[@]}" build)
  rm -rf "$STATIC_DIR"
  cp -R "$ROOT/web/out" "$STATIC_DIR"
  printf '%s' "$WEB_HASH" > "$WEB_STAMP"
fi

# 4. 데이터 폴더·열쇠 ----------------------------------------------------------------
if [ "$RESET_KEY" = 1 ]; then
  KEY=$("$PY" -m autoco_agent key --reset)
  say "열쇠를 새로 만들었습니다. 열려 있던 브라우저 세션은 끊깁니다."
else
  KEY=$("$PY" -m autoco_agent key)
fi
URL="http://127.0.0.1:$PORT/#key=$KEY"

# 5. 서버 → 브라우저 -----------------------------------------------------------------
"$PY" -m autoco_agent serve &
SERVER_PID=$!
stop_server() {
  kill "$SERVER_PID" 2>/dev/null || true
  wait "$SERVER_PID" 2>/dev/null || true
}
trap 'stop_server; exit 130' INT
trap 'stop_server; exit 143' TERM

ready=0
for _ in $(seq 1 100); do
  if ! kill -0 "$SERVER_PID" 2>/dev/null; then
    wait "$SERVER_PID" || true
    fail "서버가 시작하지 못했습니다(위 로그를 보세요. 포트 $PORT를 다른 프로그램이 쓰고 있을 수 있습니다)."
  fi
  if curl -s -o /dev/null -H "Host: 127.0.0.1:$PORT" "http://127.0.0.1:$PORT/" 2>/dev/null; then
    ready=1
    break
  fi
  sleep 0.2
done
[ "$ready" = 1 ] || { stop_server; fail "서버가 20초 안에 준비되지 않았습니다."; }

say ""
say "autoco-agent가 실행 중입니다. 브라우저에서 이 주소를 여세요(열쇠가 들어 있으니 남에게 보여 주지 마세요):"
say "  $URL"
say "끝내려면 Ctrl+C"
if [ "$NO_BROWSER" != 1 ]; then
  open "$URL" >/dev/null 2>&1 || warn "브라우저를 열지 못했습니다. 위 주소를 직접 여세요."
fi

wait "$SERVER_PID"

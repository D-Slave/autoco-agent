#!/usr/bin/env bash
# autoco-agent 실행(설계 docs/specs/2026-12-06-p0.md 3장):
#   점검 → (처음이거나 바뀌었으면) 설치·화면 빌드 → 데이터 폴더·열쇠 → 포트 확인 → 서버 → 준비 확인 → 브라우저 열기
#   준비 확인은 실행마다 만든 값으로 /api/health에 묻고 답을 검사한다(다른 프로그램에 열쇠 주소를 열지 않게).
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
export AUTOCO_AGENT_PORT="$PORT"

say() { printf '%s\n' "$*"; }
warn() { printf '! %s\n' "$*" >&2; }
fail() { printf 'x %s\n' "$*" >&2; exit 1; }

# 1. OS·도구 점검 ---------------------------------------------------------------
OS=$(uname -s)
case "$OS" in
  Darwin|Linux) ;;
  *) fail "macOS와 Linux만 지원합니다(지금: $OS). Windows는 아직 지원하지 않습니다." ;;
esac

# OS마다 다른 설치 안내
install_hint() {
  if [ "$OS" = Darwin ]; then
    case "$1" in
      uv) echo "brew install uv   (또는 brew install python@3.12)" ;;
      node) echo "brew install node" ;;
      pnpm) echo "corepack enable pnpm   (또는 brew install pnpm)" ;;
      gh) echo "brew install gh" ;;
    esac
  else
    case "$1" in
      uv) echo "sudo apt install python3 python3-venv   (배포판 패키지로 파이썬 3.11 이상)" ;;
      node) echo "배포판 패키지나 nodejs.org 안내로 Node 20 이상" ;;
      pnpm) echo "corepack enable pnpm" ;;
      gh) echo "sudo apt install gh   (또는 cli.github.com 안내)" ;;
    esac
  fi
}

sha256() {
  # 표준 입력의 sha256(macOS는 shasum, Linux는 보통 sha256sum)
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum | cut -d' ' -f1
  else
    shasum -a 256 | cut -d' ' -f1
  fi
}

hash_files() {
  # 주어진 파일들의 내용 해시(없는 파일은 건너뛴다)
  local f
  for f in "$@"; do [ -f "$f" ] && { printf '%s\n' "$f"; cat "$f"; }; done | sha256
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
  fail "파이썬 3.11 이상 또는 uv가 필요합니다. 설치: $(install_hint uv)"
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
  sha256)
WEB_STAMP="$STATIC_DIR/.web-stamp"
NEED_WEB=1
if [ -f "$WEB_STAMP" ] && [ "$(cat "$WEB_STAMP")" = "$WEB_HASH" ]; then
  NEED_WEB=0
fi

PNPM=()
if [ "$NEED_WEB" = 1 ]; then
  command -v node >/dev/null 2>&1 || fail "화면을 빌드하려면 Node 20 이상이 필요합니다. 설치: $(install_hint node)"
  node -e 'process.exit(Number(process.versions.node.split(".")[0]) >= 20 ? 0 : 1)' ||
    fail "Node 20 이상이 필요합니다(지금 $(node --version)). 설치: $(install_hint node)"
  if command -v pnpm >/dev/null 2>&1; then
    PNPM=(pnpm)
  elif command -v corepack >/dev/null 2>&1; then
    PNPM=(corepack pnpm)
  else
    fail "pnpm이 필요합니다. 설치: $(install_hint pnpm)"
  fi
fi

# 2. claude·gh 로그인(없어도 띄우고 화면 '환경 점검'에 빨간 표시) --------------------
if ! command -v claude >/dev/null 2>&1; then
  warn "claude CLI가 없습니다. 설계 노드를 쓰려면 Claude Code를 설치하고 로그인하세요."
fi
if ! command -v gh >/dev/null 2>&1; then
  warn "gh CLI가 없습니다. 설치: $(install_hint gh)  그 뒤 gh auth login"
elif ! gh auth status >/dev/null 2>&1; then
  warn "gh에 로그인돼 있지 않습니다. 터미널에서 gh auth login을 실행하세요."
fi

# Linux 샌드박스(bubblewrap): 없거나 막혀 있어도 띄우되(설계·승인·PR은 된다) 구현·검사 노드는 시작하지 않는다
if [ "$OS" = Linux ]; then
  if ! command -v bwrap >/dev/null 2>&1; then
    warn "bubblewrap(bwrap)이 없습니다. 구현·검사 노드를 쓰려면: sudo apt install bubblewrap"
  elif ! bwrap --ro-bind / / --dev /dev --proc /proc --unshare-net --unshare-pid --die-with-parent true >/dev/null 2>&1; then
    if [ "$(cat /proc/sys/kernel/apparmor_restrict_unprivileged_userns 2>/dev/null || echo 0)" = 1 ]; then
      warn "AppArmor가 bubblewrap을 막고 있습니다. README의 'Linux 샌드박스'대로 bwrap용 AppArmor 프로필을 더하세요."
    else
      warn "bubblewrap을 실행하지 못했습니다(사용자 네임스페이스를 쓸 수 없는 환경일 수 있습니다). 구현·검사 노드는 시작하지 않습니다."
    fi
  fi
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
# 여기부터 만드는 파일·폴더(데이터 폴더, DB WAL·SHM, 로그, 작업 폴더)는 나만 읽게(600·700). 서버도 시작 때 다시 077로 둔다
umask 077
if [ "$RESET_KEY" = 1 ]; then
  KEY=$("$PY" -m autoco_agent key --reset)
  say "열쇠를 새로 만들었습니다. 열려 있던 브라우저 세션은 끊깁니다."
else
  KEY=$("$PY" -m autoco_agent key)
fi
URL="http://127.0.0.1:$PORT/#key=$KEY"

# 5. 서버 → 브라우저 -----------------------------------------------------------------
# 포트를 이미 누가 쓰면 시작하지 않는다(다른 프로그램을 우리 서버로 알고 열쇠 주소를 열지 않게)
if ! "$PY" -m autoco_agent port-check; then
  fail "포트 ${PORT}를 이미 다른 프로그램이 쓰고 있습니다. 그 프로그램을 끄거나 --port로 다른 포트를 고르세요."
fi

# 실행마다 새로 만드는 값. 서버는 이 값으로 /api/health 질문에 답하고, 아래 준비 확인이 그 답을 검사한다
AUTOCO_AGENT_INSTANCE_NONCE=$("$PY" -c 'import secrets; print(secrets.token_hex(32))')
export AUTOCO_AGENT_INSTANCE_NONCE
"$PY" -m autoco_agent serve &
SERVER_PID=$!
OPEN_PAGE=""
stop_server() {
  kill "$SERVER_PID" 2>/dev/null || true
  wait "$SERVER_PID" 2>/dev/null || true
  [ -z "$OPEN_PAGE" ] || rm -f "$OPEN_PAGE"
}
trap 'stop_server; exit 130' INT
trap 'stop_server; exit 143' TERM

ready=0
for _ in $(seq 1 100); do
  if ! kill -0 "$SERVER_PID" 2>/dev/null; then
    wait "$SERVER_PID" || true
    fail "서버가 시작하지 못했습니다(위 로그를 보세요. 포트 ${PORT}를 다른 프로그램이 쓰고 있을 수 있습니다)."
  fi
  status=0
  "$PY" -m autoco_agent health-check || status=$?
  if [ "$status" = 0 ]; then
    ready=1
    break
  elif [ "$status" = 3 ]; then
    stop_server
    fail "포트 ${PORT}에서 다른 프로그램이 답합니다. 열쇠 주소를 열지 않고 끝냅니다."
  fi
  sleep 0.2
done
[ "$ready" = 1 ] || { stop_server; fail "서버가 20초 안에 준비되지 않았습니다."; }
unset AUTOCO_AGENT_INSTANCE_NONCE

say ""
say "autoco-agent가 실행 중입니다. 브라우저에서 이 주소를 여세요."
say "이 주소에는 열쇠가 들어 있습니다. 남에게 보여 주거나 화면 공유·채팅에 붙이지 마세요(SECURITY.md):"
say "  $URL"
say "끝내려면 Ctrl+C"
open_browser() {
  if [ "$OS" = Darwin ]; then
    open "$1" >/dev/null 2>&1
  elif [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] && command -v xdg-open >/dev/null 2>&1; then
    xdg-open "$1" >/dev/null 2>&1
  else
    return 1  # 화면 없는 Linux(서버·SSH): 주소를 직접 연다
  fi
}
if [ "$NO_BROWSER" != 1 ]; then
  # 열쇠를 open·xdg-open의 argv에 넣지 않는다: 데이터 폴더(700)에 600 HTML을 만들어 그 파일을 열고 몇 초 뒤 지운다
  if OPEN_PAGE=$("$PY" -m autoco_agent open-page) && open_browser "$OPEN_PAGE"; then
    (sleep 10; rm -f "$OPEN_PAGE") &
  else
    [ -z "$OPEN_PAGE" ] || rm -f "$OPEN_PAGE"
    warn "브라우저를 열지 못했습니다. 위 주소를 직접 여세요."
  fi
fi

wait "$SERVER_PID"

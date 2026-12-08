#!/usr/bin/env bash
# 릴리스 묶음이 Node·pnpm 없이 뜨는지 본다(CI와 릴리스 워크플로가 쓴다).
#   scripts/smoke-bundle.sh <묶음 폴더(tar.gz와 SHA256SUMS)>
# SHA256SUMS로 확인 → 임시 폴더에 풀기 → node·pnpm·corepack을 부르면 표시를 남기는 가짜를 PATH 앞에 두고
# ./run.sh --no-browser → 준비 확인을 통과해 주소를 출력하면(화면 파일도 받아 보고) 끄고, 가짜가 불리지 않았는지 본다.
set -euo pipefail
DIR=$(cd "${1:?usage: scripts/smoke-bundle.sh <묶음 폴더>}" && pwd -P)

if command -v sha256sum >/dev/null 2>&1; then
  (cd "$DIR" && sha256sum -c SHA256SUMS)
else
  (cd "$DIR" && shasum -a 256 -c SHA256SUMS)
fi
TARBALL=$(cd "$DIR" && ls autoco-agent-*.tar.gz)

WORK=$(mktemp -d)
RUN_PID=""
cleanup() {
  if [ -n "$RUN_PID" ]; then
    kill "$RUN_PID" 2>/dev/null || true
    wait "$RUN_PID" 2>/dev/null || true
  fi
  rm -rf "$WORK"
}
trap cleanup EXIT

tar -xzf "$DIR/$TARBALL" -C "$WORK"
APP="$WORK/${TARBALL%.tar.gz}"
[ -f "$APP/src/autoco_agent/static/index.html" ] || { echo "x 묶음에 빌드한 화면이 없습니다" >&2; exit 1; }
[ -f "$APP/src/autoco_agent/RELEASE" ] || { echo "x 묶음에 릴리스 표시 파일이 없습니다" >&2; exit 1; }

# node·pnpm·corepack을 부르면 표시를 남기고 실패하는 가짜
mkdir -p "$WORK/no-node"
for tool in node pnpm corepack npm npx; do
  printf '#!/bin/sh\necho "%s" >> "%s/called"\nexit 127\n' "$tool" "$WORK" > "$WORK/no-node/$tool"
  chmod +x "$WORK/no-node/$tool"
done

PORT=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()')
LOG="$WORK/run.log"
(cd "$APP" && PATH="$WORK/no-node:$PATH" AUTOCO_AGENT_HOME="$WORK/home" ./run.sh --no-browser --port "$PORT") > "$LOG" 2>&1 &
RUN_PID=$!

ready=0
for _ in $(seq 1 600); do
  if grep -q "^  http://127.0.0.1:$PORT/#key=" "$LOG"; then
    ready=1
    break
  fi
  kill -0 "$RUN_PID" 2>/dev/null || break
  sleep 0.5
done
if [ "$ready" != 1 ]; then
  echo "x run.sh가 준비되지 않았습니다. 로그:" >&2
  sed -e 's/#key=[A-Za-z0-9_-]*/#key=***/' "$LOG" >&2
  exit 1
fi
python3 - "$PORT" <<'PY'
import sys, urllib.request
port = sys.argv[1]
with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=10) as r:
    body = r.read().decode("utf-8", "replace")
    assert r.status == 200 and "<html" in body.lower(), "화면 파일을 받지 못했습니다"
PY

kill "$RUN_PID"
wait "$RUN_PID" 2>/dev/null || true
RUN_PID=""
if [ -f "$WORK/called" ]; then
  echo "x Node 도구를 불렀습니다: $(sort -u "$WORK/called" | tr '\n' ' ')" >&2
  exit 1
fi
if grep -q "화면을 빌드합니다" "$LOG"; then
  echo "x 화면을 다시 빌드하려 했습니다" >&2
  exit 1
fi
echo "통과: ${TARBALL}이 Node 없이 떴습니다."

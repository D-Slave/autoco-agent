#!/usr/bin/env bash
# 릴리스 묶음을 만든다(설계 docs/specs/2026-12-08-p2.md 6.1).
#   scripts/package.sh [--tag vX.Y.Z] <출력 폴더>
#   scripts/package.sh --tag vX.Y.Z --check-only   태그와 버전(과 CHANGELOG 절)만 맞춰 본다
# --tag를 주면 CHANGELOG.md의 그 버전 절을 <출력 폴더>/RELEASE_NOTES.md로 쓴다(SHA256SUMS에는 넣지 않는다).
# 커밋된 소스(HEAD)를 임시 폴더에 풀고, 거기서 화면을 빌드해 src/autoco_agent/static(+ .web-stamp)과
# 릴리스 표시 파일(src/autoco_agent/RELEASE)을 넣은 autoco-agent-X.Y.Z.tar.gz와 SHA256SUMS를 만든다.
# 받은 사람은 Node·pnpm 없이 ./run.sh로 띄운다. 버전은 pyproject.toml 하나가 기준이고, --tag가 다르면 실패한다.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd -P)
cd "$ROOT"

TAG=""
OUT=""
CHECK_ONLY=0
while [ $# -gt 0 ]; do
  case "$1" in
    --tag)
      [ $# -ge 2 ] || { echo "--tag needs a value" >&2; exit 2; }
      TAG="$2"
      shift ;;
    --check-only) CHECK_ONLY=1 ;;
    -*) echo "unknown option: $1" >&2; exit 2 ;;
    *) OUT="$1" ;;
  esac
  shift
done
[ "$CHECK_ONLY" = 1 ] || [ -n "$OUT" ] || { echo "usage: scripts/package.sh [--tag vX.Y.Z] <출력 폴더>" >&2; exit 2; }

VERSION=$(python3 -c 'import tomllib; print(tomllib.load(open("pyproject.toml", "rb"))["project"]["version"])')
case "$VERSION" in
  *[!0-9A-Za-z.+-]*|'') echo "pyproject.toml의 버전이 이상합니다: $VERSION" >&2; exit 1 ;;
esac
if [ -n "$TAG" ] && [ "$TAG" != "v$VERSION" ]; then
  echo "태그($TAG)와 pyproject.toml의 버전(v$VERSION)이 다릅니다." >&2
  exit 1
fi
if [ -n "$TAG" ]; then
  # 릴리스는 CHANGELOG.md에 그 버전 절이 있어야 한다(릴리스 노트로 쓴다)
  NOTES=$(scripts/changelog.sh "$VERSION")
fi
if [ "$CHECK_ONLY" = 1 ]; then
  echo "버전 확인: v$VERSION"
  exit 0
fi
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  echo "! 커밋하지 않은 변경은 묶음에 들어가지 않습니다(HEAD를 묶습니다)." >&2
fi

if command -v pnpm >/dev/null 2>&1; then
  PNPM=(pnpm)
else
  PNPM=(corepack pnpm)
fi

NAME="autoco-agent-$VERSION"
STAGE=$(mktemp -d)
trap 'rm -rf "$STAGE"' EXIT
git archive --format=tar --prefix="$NAME/" HEAD | tar -x -C "$STAGE"
SRC="$STAGE/$NAME"

echo "화면을 빌드합니다($NAME)..."
(cd "$SRC/web" && "${PNPM[@]}" install --frozen-lockfile && NEXT_TELEMETRY_DISABLED=1 "${PNPM[@]}" build)
STAMP=$("$SRC/scripts/web-hash.sh")
cp -R "$SRC/web/out" "$SRC/src/autoco_agent/static"
printf '%s' "$STAMP" > "$SRC/src/autoco_agent/static/.web-stamp"
rm -rf "$SRC/web/node_modules" "$SRC/web/out" "$SRC/web/.next"
printf '%s\n' "$VERSION" > "$SRC/src/autoco_agent/RELEASE"

mkdir -p "$OUT"
OUT=$(cd "$OUT" && pwd -P)
tar -C "$STAGE" -czf "$OUT/$NAME.tar.gz" "$NAME"
if command -v sha256sum >/dev/null 2>&1; then
  (cd "$OUT" && sha256sum "$NAME.tar.gz" > SHA256SUMS)
else
  (cd "$OUT" && shasum -a 256 "$NAME.tar.gz" > SHA256SUMS)
fi
if [ -n "$TAG" ]; then
  printf '%s\n' "$NOTES" > "$OUT/RELEASE_NOTES.md"
fi
echo "만들었습니다: $OUT/$NAME.tar.gz"
cat "$OUT/SHA256SUMS"

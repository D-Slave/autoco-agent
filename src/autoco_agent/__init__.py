"""autoco-agent: 내 컴퓨터에서 내 계정으로 도는 노드 기반 개발 자동화."""

from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

try:
    # 버전은 pyproject.toml 하나가 기준이다(설치한 패키지 정보로 읽는다)
    __version__ = version("autoco-agent")
except PackageNotFoundError:  # pragma: no cover - 설치하지 않고 소스에서 직접 부를 때
    __version__ = "0.0.0"

# 릴리스 묶음에만 있는 표시 파일(scripts/package.sh가 넣는다)
RELEASE_MARKER = Path(__file__).resolve().parent / "RELEASE"


def install_kind() -> str:
    """릴리스 묶음이면 `release`, 아니면(git clone 등) `git`."""
    return "release" if RELEASE_MARKER.is_file() else "git"

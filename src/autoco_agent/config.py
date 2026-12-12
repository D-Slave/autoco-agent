"""실행 설정. 모두 환경변수로 바꿀 수 있다(테스트는 임시 데이터 폴더를 넣는다).

비밀값은 여기 두지 않는다: claude·codex·gh가 각자 로그인 정보를 보관하고, 열쇠는 데이터 폴더의 `key` 파일에만 있다.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from autoco_agent.health import instance_nonce

log = logging.getLogger(__name__)

DEFAULT_PORT = 7357
TEST_SANDBOX_WRITE_ENV = "AUTOCO_AGENT_TEST_SANDBOX_WRITE"
# 시험 전용: CI 기다리기·PR 리뷰 반영의 확인 주기(초)를 줄인다. E2E가 쓴다(0이면 노드 속성값)
TEST_GITHUB_POLL_ENV = "AUTOCO_AGENT_TEST_GITHUB_POLL_SECONDS"
LOOPBACK_HOST = "127.0.0.1"


def _env_int(name: str, default: int, minimum: int, maximum: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc
    if not minimum <= value <= maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}")
    return value


def _env_str(name: str, default: str) -> str:
    value = os.environ.get(name, "").strip()
    return value or default


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    port: int = DEFAULT_PORT
    concurrency: int = 1
    retention_days: int = 7
    claude_command: str = "claude"
    codex_command: str = "codex"
    gh_command: str = "gh"
    git_command: str = "git"
    # 복제 주소의 앞부분. 테스트는 로컬 bare 레포 폴더(file://)를 넣는다
    github_url: str = "https://github.com"
    # 자식 프로세스 PATH. 기본은 서버를 띄운 셸의 PATH(비밀값이 아니다)
    child_path: str = field(default_factory=lambda: os.environ.get("PATH", "/usr/bin:/bin"))
    kill_grace_seconds: float = 5.0
    cleanup_interval_seconds: float = 3600.0
    # 테스트에서 노드 시간 제한을 줄인다(0이면 노드 선언값)
    timeout_override_seconds: float = 0.0
    # 도는 단계의 사용량을 단계 행에 적는 간격(설계 P5 3.1). 시험은 0(바뀔 때마다)
    usage_flush_seconds: float = 5.0
    # 테스트에서 CI·PR 리뷰 확인 주기를 줄인다(0이면 노드 속성값)
    ci_poll_override_seconds: float = 0.0
    # 처음 실행 때 예제 흐름을 넣는다(테스트는 끈다)
    seed_example_flow: bool = True
    # run.sh가 실행마다 만드는 값(`GET /api/health` 확인용, autoco_agent.health). 비어 있으면 확인 불가
    instance_nonce: str = ""
    # 테스트 전용: 샌드박스에서 더 쓰게 할 폴더(가짜 CLI가 호출 기록을 남기는 곳). E2E는 TEST_SANDBOX_WRITE_ENV로 넣는다
    sandbox_extra_write: tuple[Path, ...] = ()
    # 같은 알림을 묶는 시간(초). E2E는 0으로 묶지 않는다(앞 테스트의 알림과 묶이지 않게)
    notify_group_seconds: float = 60.0

    @property
    def host(self) -> str:
        return LOOPBACK_HOST

    @property
    def db_path(self) -> Path:
        return self.data_dir / "data.db"

    @property
    def runs_dir(self) -> Path:
        return self.data_dir / "runs"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def key_path(self) -> Path:
        return self.data_dir / "key"

    @property
    def github_host(self) -> str | None:
        """`github_url`의 호스트(소문자, 포트 포함). https가 아니면(테스트의 file://) None: 토큰을 어떤 호스트에도 주지 않는다."""
        parsed = urlsplit(self.github_url)
        if parsed.scheme != "https" or not parsed.netloc or "@" in parsed.netloc:
            return None
        return parsed.netloc.lower()

    @property
    def allowed_hosts(self) -> frozenset[str]:
        return frozenset({f"127.0.0.1:{self.port}", f"localhost:{self.port}"})

    @property
    def allowed_origins(self) -> frozenset[str]:
        return frozenset(f"http://{host}" for host in self.allowed_hosts)


def default_data_dir() -> Path:
    raw = os.environ.get("AUTOCO_AGENT_HOME", "").strip()
    return Path(raw).expanduser() if raw else Path.home() / ".autoco-agent"


def _github_url() -> str:
    url = _env_str("AUTOCO_AGENT_GITHUB_URL", "https://github.com").rstrip("/")
    parsed = urlsplit(url)
    if parsed.scheme not in ("https", "file") or "@" in parsed.netloc:
        raise ValueError("AUTOCO_AGENT_GITHUB_URL must be an https:// URL without credentials")
    return parsed._replace(netloc=parsed.netloc.lower()).geturl()


def _test_sandbox_write() -> tuple[Path, ...]:
    """E2E 전용: 샌드박스 쓰기를 더 허용할 폴더(`:` 구분). 이미 있는 절대 경로 폴더만, `/`·홈 폴더 자체는 거부."""
    raw = os.environ.get(TEST_SANDBOX_WRITE_ENV, "").strip()
    if not raw:
        return ()
    paths = tuple(Path(part) for part in raw.split(os.pathsep) if part)
    home = Path.home().resolve()
    for path in paths:
        if not path.is_absolute() or not path.is_dir() or path.resolve() in (Path("/"), home):
            raise ValueError(f"{TEST_SANDBOX_WRITE_ENV} must list existing absolute folders (not / or home)")
    log.warning(
        "%s is set: sandboxed steps may also write to %d test folder(s)", TEST_SANDBOX_WRITE_ENV, len(paths)
    )
    return paths


def load_settings() -> Settings:
    return Settings(
        data_dir=default_data_dir(),
        port=_env_int("AUTOCO_AGENT_PORT", DEFAULT_PORT, 1024, 65535),
        concurrency=_env_int("AUTOCO_AGENT_CONCURRENCY", 1, 1, 16),
        retention_days=_env_int("AUTOCO_AGENT_RETENTION_DAYS", 7, 1, 365),
        claude_command=_env_str("AUTOCO_AGENT_CLAUDE_COMMAND", "claude"),
        codex_command=_env_str("AUTOCO_AGENT_CODEX_COMMAND", "codex"),
        gh_command=_env_str("AUTOCO_AGENT_GH_COMMAND", "gh"),
        git_command=_env_str("AUTOCO_AGENT_GIT_COMMAND", "git"),
        github_url=_github_url(),
        instance_nonce=instance_nonce(),
        sandbox_extra_write=_test_sandbox_write(),
        notify_group_seconds=float(_env_int("AUTOCO_AGENT_NOTIFY_GROUP_SECONDS", 60, 0, 3600)),
        ci_poll_override_seconds=float(_env_int(TEST_GITHUB_POLL_ENV, 0, 0, 600)),
    )

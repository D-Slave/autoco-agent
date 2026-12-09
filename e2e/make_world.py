"""E2E용 가짜 세상: 가짜 claude·gh·codex(tests/fakes)와 로컬 bare 원격을 주어진 폴더에 만든다.

pytest와 같은 `tests.fakes.world.make_world`를 쓴다. 실제 Claude·GitHub는 부르지 않는다.
출력(JSON 한 줄): {"bin": 가짜 실행 파일 폴더, "remotes": bare 원격 폴더(AUTOCO_AGENT_GITHUB_URL=file://...)}
"""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tests.fakes import github as gh  # noqa: E402
from tests.fakes.world import World, make_world  # noqa: E402

from autoco_agent.config import Settings  # noqa: E402

# 설계 페이지 E2E: 가짜 gh의 `gh api` 응답(GitHub 검색 → 미리 보기 → 설치)
SKILL_REPO = "octo/skills"
SKILL_SHA = "a" * 40
SKILL_MD = "---\nname: API 점검\ndescription: API 설계 점검표\n---\n# API 점검\n\n- 엔드포인트마다 오류 응답을 적는다\n"


def serve_github_skill(bin_dir: Path) -> None:
    gh.put(
        bin_dir,
        "search/code",
        {
            "total_count": 1,
            "items": [{"path": "skills/api-check/SKILL.md", "repository": {"full_name": SKILL_REPO}}],
        },
    )
    gh.repo_info(bin_dir, SKILL_REPO, stars=42)
    gh.head(bin_dir, SKILL_REPO, "main", SKILL_SHA)
    gh.skill_folder(
        bin_dir,
        SKILL_REPO,
        "skills/api-check",
        {"SKILL.md": SKILL_MD, "refs/guide.md": "# 안내\n", "run.sh": "echo hi"},
    )


# 예제 흐름 v2 E2E: 검사 노드가 읽는 레포 설정(기본 브랜치 커밋). P0 흐름은 이 파일을 보지 않는다.
CHECKS_CONFIG = 'version: 1\nchecks:\n  - name: 사용법 문서\n    run: "test -f USAGE.md && echo ok"\n'


def push_checks_config(world: World) -> None:
    seed = world.root / "seed"
    (seed / ".autoco-agent.yml").write_text(CHECKS_CONFIG, encoding="utf-8")
    world.git("add", ".autoco-agent.yml", cwd=seed)
    world.git("commit", "-q", "-m", "add .autoco-agent.yml", cwd=seed)
    world.git("push", "-q", str(world.remote), "HEAD:refs/heads/main", cwd=seed)


def serve_setup_repo(bin_dir: Path) -> None:
    """시작하기 E2E: 레포 미리 점검이 읽는 레포 정보·기본 브랜치의 검사 설정(위와 같은 내용)."""
    gh.put(
        bin_dir,
        "repos/octo/hello",
        {"full_name": "octo/hello", "default_branch": "main", "permissions": {"admin": False, "push": True}},
    )
    raw = CHECKS_CONFIG.encode("utf-8")
    gh.put(
        bin_dir,
        "repos/octo/hello/contents/.autoco-agent.yml",
        {"type": "file", "size": len(raw), "encoding": "base64", "content": base64.encodebytes(raw).decode()},
    )


# 업데이트 안내 E2E: 고정 레포의 최신 릴리스(가짜 gh의 API 응답). 확인은 git 체크아웃이라 화면에서 켜야 돈다
LATEST_RELEASE_TAG = "v99.0.0"


def serve_latest_release(bin_dir: Path) -> None:
    gh.put(bin_dir, "repos/D-Slave/autoco-agent/releases/latest", {"tag_name": LATEST_RELEASE_TAG})


# 설계 단계가 몇 초 걸리게(화면이 SSE로 '실행 중' → '승인 대기'를 실시간으로 보이는지 확인)
SLOW_DELAY = "#sleep 3"


def main() -> int:
    target = Path(sys.argv[1]).resolve()
    world = make_world(target, Settings(data_dir=target / "unused"))
    scenarios = world.bin / "scenarios"
    lines = (scenarios / "design-ok.jsonl").read_text(encoding="utf-8").splitlines()
    # 첫 이벤트 줄(system init) 바로 뒤에 잠깐 쉰다
    first = next(i for i, line in enumerate(lines) if not line.startswith("#"))
    slow = [*lines[: first + 1], SLOW_DELAY, *lines[first + 1 :]]
    (scenarios / "design-slow.jsonl").write_text("\n".join(slow) + "\n", encoding="utf-8")
    world.scenario("design-slow")
    serve_github_skill(world.bin)
    push_checks_config(world)
    serve_setup_repo(world.bin)
    serve_latest_release(world.bin)
    print(json.dumps({"bin": str(world.bin), "remotes": str(world.remote.parent.parent)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())

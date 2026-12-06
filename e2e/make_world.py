"""E2E용 가짜 세상: 가짜 claude·gh·codex(tests/fakes)와 로컬 bare 원격을 주어진 폴더에 만든다.

pytest와 같은 `tests.fakes.world.make_world`를 쓴다. 실제 Claude·GitHub는 부르지 않는다.
출력(JSON 한 줄): {"bin": 가짜 실행 파일 폴더, "remotes": bare 원격 폴더(AUTOCO_AGENT_GITHUB_URL=file://...)}
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tests.fakes.world import make_world  # noqa: E402

from autoco_agent.config import Settings  # noqa: E402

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
    print(json.dumps({"bin": str(world.bin), "remotes": str(world.remote.parent.parent)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())

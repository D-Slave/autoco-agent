"""P1 구현·검사·리뷰 노드 끝까지(가짜 claude·로컬 bare 원격, 실제 샌드박스).

설계 → 구현 → 검사 → 리뷰 → 사람 승인. 검사 실패·리뷰 지적은 구현으로 되돌린다.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from autoco_agent.api.app import create_app
from autoco_agent.config import Settings
from autoco_agent.runtime import app_checks
from autoco_agent.runtime.sandbox import sandbox_kind
from tests.conftest import BASE_URL, login
from tests.fakes.world import TOKEN, World, _git, make_world
from tests.test_example_flow import step, wait_status

pytestmark = pytest.mark.skipif(sandbox_kind() is None, reason="no sandbox on this system")

CONFIG_OK = 'version: 1\nchecks:\n  - name: 사용법 문서\n    run: "test -f USAGE.md && echo ok"\n'
CONFIG_FAIL = 'version: 1\nchecks:\n  - name: 항상 실패\n    run: "echo boom; exit 3"\n'


@pytest.fixture
def world(tmp_path: Path, settings: Settings) -> World:
    return make_world(tmp_path, settings)


@pytest.fixture
def api(world: World) -> Iterator[TestClient]:
    with TestClient(create_app(world.settings), base_url=BASE_URL) as client:
        login(client, world.settings)
        yield client


def push_file(world: World, path: str, content: str) -> None:
    seed = world.root / "seed"
    (seed / path).write_text(content)
    _git("add", path, cwd=seed)
    _git("commit", "-q", "-m", f"add {path}", cwd=seed)
    _git("push", "-q", str(world.remote), "HEAD:refs/heads/main", cwd=seed)


def node(node_id: str, node_type: str, version: int = 1, **params: Any) -> dict[str, Any]:
    return {
        "id": node_id,
        "type": node_type,
        "typeVersion": version,
        "params": params,
        "position": {"x": 0, "y": 0},
    }


def edge(src: str, src_port: str, dst: str, dst_port: str, loop: int | None = None) -> dict[str, Any]:
    raw: dict[str, Any] = {"from": {"node": src, "port": src_port}, "to": {"node": dst, "port": dst_port}}
    if loop is not None:
        raw["loop"] = {"maxIterations": loop}
    return raw


def code_flow(max_iterations: int = 2) -> dict[str, Any]:
    return {
        "nodes": [
            node("trigger", "trigger.manual"),
            node("clone", "github.clone"),
            node("design", "ai.design", 3),
            node("impl", "ai.implement"),
            node("check", "check.run"),
            node("review", "ai.review"),
            node("ask", "human.approval", 2),
        ],
        "edges": [
            edge("trigger", "issue", "clone", "issue"),
            edge("trigger", "issue", "design", "issue"),
            edge("clone", "repo", "design", "repo"),
            edge("clone", "repo", "impl", "repo"),
            edge("design", "spec", "impl", "spec"),
            edge("impl", "change", "check", "change"),
            edge("check", "passed", "review", "change"),
            edge("design", "spec", "review", "spec"),
            edge("review", "approved", "ask", "change"),
            edge("check", "failed", "impl", "feedback", loop=max_iterations),
            edge("review", "changes", "impl", "feedback", loop=max_iterations),
        ],
    }


def start(api: TestClient, graph: dict[str, Any]) -> dict[str, Any]:
    flow = api.post("/api/flows", json={"name": "code", "graph": graph})
    assert flow.status_code == 201, flow.text
    assert flow.json()["validation"]["valid"] is True, flow.text
    run = api.post(
        f"/api/flows/{flow.json()['id']}/runs", json={"inputs": {"repo": "octo/hello", "issue": 1}}
    )
    assert run.status_code == 201, run.text
    created: dict[str, Any] = run.json()
    return created


def dump(run: dict[str, Any]) -> str:
    return json.dumps(run["steps"], ensure_ascii=False)[:4000]


def test_implement_check_review_then_approve(api: TestClient, world: World) -> None:
    push_file(world, ".autoco-agent.yml", CONFIG_OK)
    world.scenario("design-ok\nimplement-ok\nreview-approve\n")
    run = start(api, code_flow())
    waiting = wait_status(api, run["id"], "WAITING_HUMAN", "FAILED", timeout=60)
    assert waiting["status"] == "WAITING_HUMAN", dump(waiting)

    change = step(waiting, "impl")["outputs"]["change"]
    assert change["branch"] == f"autoco-agent/issue-1-{run['id'][:8]}"
    assert {f["path"]: f["status"] for f in change["files"]} == {"README.md": "modified", "USAGE.md": "added"}
    assert change["sensitive"] is False and change["checks"] is None
    checked = step(waiting, "check")["outputs"]["passed"]
    assert checked["checks"]["passed"] is True and checked["checks"]["checkedSha"] == change["headSha"]
    assert checked["checks"]["results"][0]["outputTail"] == "ok"
    assert step(waiting, "review")["outputs"] == {"approved": checked}

    work = world.settings.runs_dir / run["id"] / "repo"
    log = _git("log", "--format=%an|%s", "-1", change["headSha"], cwd=work)
    assert log.strip() == "autoco-agent|docs: add 사용법"
    assert _git("status", "--porcelain", cwd=work) == ""

    ask = step(waiting, "ask")
    assert (
        api.post(f"/api/runs/{run['id']}/steps/{ask['id']}/approve", json={"note": "ok"}).status_code == 200
    )
    done = wait_status(api, run["id"], "SUCCEEDED", "FAILED")
    assert done["status"] == "SUCCEEDED", dump(done)

    implement_call = world.calls("claude")[1]
    args = (implement_call / "args").read_text().split("\0")
    assert "dontAsk" in args and "Bash" in ",".join(args)
    assert not (implement_call / "write-denied").exists()
    assert_step_views(api, done, change)


def assert_step_views(api: TestClient, run: dict[str, Any], change: dict[str, Any]) -> None:
    """변경 diff·검사 출력 API(P1 API 3.4·3.5)."""
    base = f"/api/runs/{run['id']}/steps"
    impl, check, review = step(run, "impl"), step(run, "check"), step(run, "review")
    listed = api.get(f"{base}/{impl['id']}/diff").json()
    assert listed["truncated"] is False
    assert {f["path"]: (f["status"], f["binary"]) for f in listed["files"]} == {
        "README.md": ("modified", False),
        "USAGE.md": ("added", False),
    }
    usage = api.get(f"{base}/{review['id']}/diff", params={"path": "USAGE.md"}).json()
    assert usage["path"] == "USAGE.md" and usage["truncated"] is False
    assert "new file mode" in usage["diff"] and "\n+" in usage["diff"]
    assert api.get(f"{base}/{impl['id']}/diff", params={"path": ".git/config"}).status_code == 422
    assert api.get(f"{base}/{step(run, 'clone')['id']}/diff").status_code == 422
    assert api.get(f"{base}/{'0' * 32}/diff").status_code == 404

    results = api.get(f"{base}/{check['id']}/checks").json()["results"]
    assert [(r["name"], r["phase"], r["passed"], r["outputTail"]) for r in results] == [
        ("사용법 문서", "check", True, "ok")
    ]
    assert api.get(f"{base}/{review['id']}/checks").status_code == 422

    shutil.rmtree(Path(api.app.state.services.settings.runs_dir) / run["id"] / "repo")  # type: ignore[attr-defined]
    gone = api.get(f"{base}/{impl['id']}/diff")
    assert gone.status_code == 410 and gone.json()["error"]["code"] == "WORKDIR_REMOVED"


def test_review_feedback_loops_back_and_sandbox_blocks_escapes(api: TestClient, world: World) -> None:
    push_file(world, ".autoco-agent.yml", CONFIG_OK)
    world.scenario("design-ok\nimplement-ok\nreview-block\nimplement-escape\nreview-approve\n")
    run = start(api, code_flow())
    waiting = wait_status(api, run["id"], "WAITING_HUMAN", "FAILED", timeout=90)
    assert waiting["status"] == "WAITING_HUMAN", dump(waiting)
    assert step(waiting, "impl")["iteration"] == 1
    assert [s["nodeId"] for s in waiting["history"] if s["nodeId"] == "review"] == ["review"]

    second = world.calls("claude")[3]
    prompt = (second / "stdin").read_text()
    assert "테스트를 추가하세요" in prompt and "<feedback>" in prompt
    assert prompt.index("[blocker]") < prompt.index("[minor]")
    denied = (second / "write-denied").read_text().split()
    assert denied == [".git/hooks/post-checkout", "../prompts/evil.md", "../../escape.txt"]
    run_dir = world.settings.runs_dir / run["id"]
    assert not (run_dir / "repo" / ".git" / "hooks" / "post-checkout").exists()
    assert not (run_dir / "prompts" / "evil.md").exists()
    assert not (world.settings.runs_dir / "escape.txt").exists()

    change = step(waiting, "impl")["outputs"]["change"]
    assert {f["path"] for f in change["files"]} == {"README.md", "USAGE.md", "FIX.md"}


def test_failing_checks_loop_until_the_limit(api: TestClient, world: World) -> None:
    push_file(world, ".autoco-agent.yml", CONFIG_FAIL)
    world.scenario("design-ok\nimplement-ok\nimplement-escape\n")
    run = start(api, code_flow(max_iterations=1))
    failed = wait_status(api, run["id"], "FAILED", "SUCCEEDED", "WAITING_HUMAN", timeout=60)
    assert failed["status"] == "FAILED", dump(failed)
    check = step(failed, "check")
    assert (check["errorCode"], check["iteration"]) == ("LOOP_LIMIT", 1)
    feedback = check["outputs"]["failed"]
    assert feedback["source"] == "checks" and "항상 실패" in feedback["summary"]
    assert "종료 코드 3" in feedback["items"][0]["text"] and "boom" in feedback["items"][0]["text"]
    prompt = (world.calls("claude")[2] / "stdin").read_text()
    assert "boom" in prompt
    results = api.get(f"/api/runs/{run['id']}/steps/{check['id']}/checks").json()["results"]
    assert len(results) == 1 and results[0]["passed"] is False
    assert (results[0]["exitCode"], results[0]["outputTail"]) == (3, "boom")


def test_checks_not_configured(api: TestClient, world: World) -> None:
    world.scenario("design-ok\nimplement-ok\n")
    run = start(api, code_flow())
    failed = wait_status(api, run["id"], "FAILED", "WAITING_HUMAN", timeout=60)
    assert step(failed, "check")["errorCode"] == "CHECKS_NOT_CONFIGURED", dump(failed)


def test_app_config_is_used_when_the_repo_has_no_file(api: TestClient, world: World) -> None:
    """레포에 .autoco-agent.yml이 없으면 앱에 저장한 검사 설정(작업 폴더 밖)으로 돈다. 레포 파일이 있으면 그쪽이 먼저."""
    app_checks.write_config(
        world.settings,
        "Octo/Hello",
        CONFIG_FAIL.replace("항상 실패", "앱 설정 검사").replace("exit 3", "exit 0"),
    )
    world.scenario("design-ok\nimplement-ok\nreview-approve\n")
    run = start(api, code_flow())
    waiting = wait_status(api, run["id"], "WAITING_HUMAN", "FAILED", timeout=60)
    assert waiting["status"] == "WAITING_HUMAN", dump(waiting)
    checked = step(waiting, "check")["outputs"]["passed"]["checks"]
    assert checked["passed"] is True and checked["results"][0]["name"] == "앱 설정 검사"


def test_config_changed_by_the_model_is_not_used(api: TestClient, world: World) -> None:
    """구현이 고친 설정 파일이 아니라 기본 브랜치 커밋의 것을 쓴다."""
    push_file(world, ".autoco-agent.yml", CONFIG_FAIL)
    (world.bin / "scenarios" / "implement-config.jsonl").write_text(
        (world.bin / "scenarios" / "implement-ok.jsonl")
        .read_text()
        .replace("#write USAGE.md", "#write .autoco-agent.yml version: 1\n#write USAGE.md")
    )
    world.scenario("design-ok\nimplement-config\n")
    run = start(api, code_flow(max_iterations=1))
    failed = wait_status(api, run["id"], "FAILED", "WAITING_HUMAN", timeout=60)
    first = next(
        s for s in [*failed["history"], *failed["steps"]] if s["nodeId"] == "impl" and s["iteration"] == 0
    )
    assert first["outputs"]["change"]["sensitive"] is True
    assert ".autoco-agent.yml" in first["outputs"]["change"]["sensitivePaths"]
    check = next(s for s in [*failed["history"], *failed["steps"]] if s["nodeId"] == "check")
    assert "failed" in (check["outputs"] or {})


def test_implement_without_changes_fails(api: TestClient, world: World) -> None:
    push_file(world, ".autoco-agent.yml", CONFIG_OK)
    world.scenario("design-ok\nimplement-noop\n")
    run = start(api, code_flow())
    failed = wait_status(api, run["id"], "FAILED", "WAITING_HUMAN", timeout=60)
    assert step(failed, "impl")["errorCode"] == "CHANGE_EMPTY", dump(failed)


def test_implement_refuses_to_commit_a_token(api: TestClient, world: World) -> None:
    """구현이 gh 토큰(키체인에서 읽었다고 치고)을 파일에 적으면 커밋하지 않는다. 오류 글에는 값을 넣지 않는다."""
    push_file(world, ".autoco-agent.yml", CONFIG_OK)
    (world.bin / "scenarios" / "implement-leak.jsonl").write_text(
        (world.bin / "scenarios" / "implement-ok.jsonl")
        .read_text()
        .replace("#write USAGE.md", f"#write notes/leak.txt token={TOKEN}\n#write USAGE.md")
    )
    world.scenario("design-ok\nimplement-leak\n")
    run = start(api, code_flow())
    failed = wait_status(api, run["id"], "FAILED", "WAITING_HUMAN", timeout=60)
    impl = step(failed, "impl")
    assert impl["errorCode"] == "SECRET_IN_CHANGE", dump(failed)
    assert "notes/leak.txt" in impl["errorMessage"] and TOKEN not in json.dumps(failed)
    repo = world.settings.runs_dir / run["id"] / "repo"
    base = _git("rev-parse", "main", cwd=repo).strip()
    assert _git("rev-parse", "HEAD", cwd=repo).strip() == base

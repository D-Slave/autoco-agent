"""P1 GitHub 노드 끝까지: 구현 → 검사 → 리뷰 → 승인 → 코드 PR → CI 기다리기 → 병합(가짜 gh·로컬 bare 원격, 실제 샌드박스)."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from autoco_agent.api.app import create_app
from autoco_agent.config import Settings
from autoco_agent.runtime import scrub
from autoco_agent.runtime.sandbox import sandbox_kind
from tests.conftest import BASE_URL, login
from tests.fakes import github as gh
from tests.fakes.world import World, args_of, make_world
from tests.test_example_flow import step, wait_status
from tests.test_p1_nodes import CONFIG_OK, dump, edge, node, push_file, start

pytestmark = pytest.mark.skipif(sandbox_kind() is None, reason="no sandbox on this system")
REPO = "octo/hello"


@pytest.fixture
def world(tmp_path: Path, settings: Settings) -> World:
    return make_world(tmp_path, replace(settings, ci_poll_override_seconds=0.05))


@pytest.fixture
def api(world: World) -> Iterator[TestClient]:
    with TestClient(create_app(world.settings), base_url=BASE_URL) as client:
        login(client, world.settings)
        yield client


def merge_flow() -> dict[str, Any]:
    return {
        "nodes": [
            node("trigger", "trigger.manual"),
            node("clone", "github.clone"),
            node("design", "ai.design", 3),
            node("impl", "ai.implement"),
            node("check", "check.run"),
            node("review", "ai.review"),
            node("ask", "human.approval", 2),
            node("pr", "github.pr", 3),
            node("ci", "github.wait_ci"),
            node("merge", "github.merge", method="squash"),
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
            edge("review", "approved", "pr", "change"),
            edge("design", "spec", "pr", "spec"),
            edge("ask", "approved", "pr", "approval"),
            edge("pr", "pr", "ci", "pr"),
            edge("ci", "passed", "merge", "pr"),
            edge("ask", "approved", "merge", "approval"),
            edge("ci", "failed", "impl", "feedback", loop=2),
        ],
    }


def ci_result(world: World, sha: str, conclusion: str, title: str = "") -> None:
    run: dict[str, Any] = {"name": "build", "status": "completed", "conclusion": conclusion}
    if title:
        run["output"] = {"title": title, "summary": "로그 본문은 넣지 않는다"}
    gh.put(world.bin, f"repos/{REPO}/commits/{sha}/check-runs", {"total_count": 1, "check_runs": [run]})
    gh.put(world.bin, f"repos/{REPO}/commits/{sha}/status", {"state": "success", "statuses": []})


def pull(world: World, head: str) -> None:
    gh.put(
        world.bin,
        f"repos/{REPO}/pulls/7",
        {
            "state": "open",
            "merged": False,
            "head": {"sha": head},
            "base": {"ref": "main"},
            "merge_commit_sha": "c" * 40,
        },
    )


def wait_ask(api: TestClient, run_id: str, iteration: int) -> dict[str, Any]:
    deadline = time.monotonic() + 60
    run: dict[str, Any] = {}
    while time.monotonic() < deadline:
        run = api.get(f"/api/runs/{run_id}").json()
        ask = step(run, "ask")
        if ask["iteration"] == iteration and ask["status"] == "WAITING_HUMAN":
            return run
        if run["status"] in ("FAILED", "SUCCEEDED", "CANCELLED"):
            break
        time.sleep(0.05)
    raise AssertionError(dump(run))


def approve(api: TestClient, run: dict[str, Any]) -> str:
    """승인하고 승인한 변경의 머리 커밋을 돌려준다."""
    ask = step(run, "ask")
    head: str = step(run, "review")["outputs"]["approved"]["headSha"]
    assert (
        api.post(f"/api/runs/{run['id']}/steps/{ask['id']}/approve", json={"note": "ok"}).status_code == 200
    )
    return head


def gh_calls(world: World, *prefix: str) -> list[list[str]]:
    calls = [args_of(c) for c in world.calls("gh")]
    return [a for a in calls if a[: len(prefix)] == list(prefix)]


def test_pr_wait_ci_then_merge(api: TestClient, world: World) -> None:
    push_file(world, ".autoco-agent.yml", CONFIG_OK)
    world.scenario("design-ok\nimplement-ok\nreview-approve\n")
    run = start(api, merge_flow())
    waiting = wait_ask(api, run["id"], 0)
    head = step(waiting, "review")["outputs"]["approved"]["headSha"]
    ci_result(world, head, "success")
    pull(world, head)
    approve(api, waiting)
    done = wait_status(api, run["id"], "SUCCEEDED", "FAILED", timeout=60)
    assert done["status"] == "SUCCEEDED", dump(done)

    pr = step(done, "pr")["outputs"]["pr"]
    assert (pr["repo"], pr["headSha"], pr["baseBranch"], pr["docCommit"]) == (REPO, head, "main", False)
    assert pr["localChecks"]["checkedSha"] == head
    passed = step(done, "ci")["outputs"]["passed"]
    assert passed["ci"] == {
        "checkedSha": head,
        "passed": True,
        "checks": [{"name": "build", "conclusion": "success"}],
    }
    merged = step(done, "merge")["outputs"]["pr"]
    assert (merged["merged"], merged["mergeCommit"]) == (True, "c" * 40)

    assert world.git("rev-parse", f"refs/heads/{pr['branch']}").strip() == head
    [create] = gh_calls(world, "pr", "create")
    assert create[create.index("--base") + 1] == "main" and create[create.index("--head") + 1] == pr["branch"]
    body = next(c for c in world.calls("gh") if args_of(c)[:2] == ["pr", "create"]) / "stdin"
    text = body.read_text()
    assert "Refs #1" in text and "✓ 사용법 문서" in text and "`USAGE.md` (+1 −0)" in text
    assert "Closes" not in text and "Fixes" not in text
    [merge] = gh_calls(world, "pr", "merge")
    assert merge == ["pr", "merge", "7", "--repo", REPO, "--squash", "--match-head-commit", head]


def test_ci_failure_loops_back_to_implement_and_reuses_the_pr(api: TestClient, world: World) -> None:
    push_file(world, ".autoco-agent.yml", CONFIG_OK)
    world.scenario("design-ok\nimplement-ok\nreview-approve\nimplement-escape\nreview-approve\n")
    run = start(api, merge_flow())
    first = wait_ask(api, run["id"], 0)
    sha1 = step(first, "review")["outputs"]["approved"]["headSha"]
    ci_result(world, sha1, "failure", title="테스트 2개 실패")
    approve(api, first)

    second = wait_ask(api, run["id"], 1)
    sha2 = step(second, "review")["outputs"]["approved"]["headSha"]
    assert sha2 != sha1
    ci_result(world, sha2, "success")
    pull(world, sha2)
    approve(api, second)
    done = wait_status(api, run["id"], "SUCCEEDED", "FAILED", timeout=60)
    assert done["status"] == "SUCCEEDED", dump(done)

    prompt = (world.calls("claude")[3] / "stdin").read_text()
    assert "build: failure" in prompt and "테스트 2개 실패" in prompt
    old_ci = next(s for s in done["history"] if s["nodeId"] == "ci")
    assert old_ci["outputs"]["failed"]["source"] == "ci"
    assert len(gh_calls(world, "pr", "create")) == 1
    assert len(gh_calls(world, "pr", "list")) == 2
    assert world.git("rev-parse", f"refs/heads/{step(done, 'pr')['outputs']['pr']['branch']}").strip() == sha2


def test_merge_refuses_when_the_pr_head_moved(api: TestClient, world: World) -> None:
    push_file(world, ".autoco-agent.yml", CONFIG_OK)
    world.scenario("design-ok\nimplement-ok\nreview-approve\n")
    run = start(api, merge_flow())
    waiting = wait_ask(api, run["id"], 0)
    head = step(waiting, "review")["outputs"]["approved"]["headSha"]
    ci_result(world, head, "success")
    pull(world, "d" * 40)  # 누군가 PR에 다른 커밋을 올렸다
    approve(api, waiting)
    failed = wait_status(api, run["id"], "FAILED", "SUCCEEDED", timeout=60)
    merge = step(failed, "merge")
    assert merge["errorCode"] == "MERGE_CONDITIONS_UNMET", json.dumps(merge, ensure_ascii=False)
    assert "머리 커밋" in merge["errorMessage"]
    assert gh_calls(world, "pr", "merge") == []


def test_pr_checks_for_secrets_again_before_push(
    api: TestClient, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """push 직전 base..HEAD를 다시 본다(설계 문서 커밋 포함). 모델 결과는 이미 가려지므로, 설계 제목만 걸리는
    시험용 모양을 더해 PR 노드의 검사를 직접 확인한다."""
    monkeypatch.setattr(
        scrub, "SECRET_KINDS", [*scrub.SECRET_KINDS, ("시험 비밀값", re.compile("덧셈 함수 문서화"))]
    )
    push_file(world, ".autoco-agent.yml", CONFIG_OK)
    world.scenario("design-ok\nimplement-ok\nreview-approve\n")
    graph = merge_flow()
    next(n for n in graph["nodes"] if n["id"] == "pr")["params"]["docPath"] = "docs/agent/issue-{number}.md"
    run = start(api, graph)
    waiting = wait_ask(api, run["id"], 0)
    approve(api, waiting)
    failed = wait_status(api, run["id"], "FAILED", "SUCCEEDED", timeout=60)
    pr = step(failed, "pr")
    assert pr["errorCode"] == "SECRET_IN_CHANGE", dump(failed)
    assert pr["errorMessage"].endswith("docs/agent/issue-1.md: 시험 비밀값")
    assert gh_calls(world, "pr", "create") == []
    assert world.git("branch", "--list", "autoco-agent/*").strip() == ""

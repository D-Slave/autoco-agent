"""예제 흐름 끝까지(이슈 → 레포 가져오기 → 설계 → 승인 → 설계 PR): 가짜 claude·gh, 로컬 bare 원격. 실제 Claude·GitHub는 부르지 않는다."""

from __future__ import annotations

import json
import re
import subprocess
import time
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from autoco_agent.api.app import create_app
from autoco_agent.config import Settings
from autoco_agent.db import runs as runs_repo
from autoco_agent.runtime import scrub
from autoco_agent.seed import EXAMPLE_NAME, EXAMPLE_V2_NAME
from tests.conftest import BASE_URL, login
from tests.fakes.world import TOKEN, World, args_of, env_names, make_world

ALLOWED_ENV = {
    "PATH",
    "HOME",
    "USER",
    "LOGNAME",
    "SHELL",
    "TMPDIR",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "HTTPS_PROXY",
    "HTTP_PROXY",
    "NO_PROXY",
    "https_proxy",
    "http_proxy",
    "no_proxy",
    "SSL_CERT_FILE",
    "NODE_EXTRA_CA_CERTS",
    "CLAUDE_CONFIG_DIR",
    "ANTHROPIC_API_KEY",
    "CLAUDE_CODE_OAUTH_TOKEN",
    "DISABLE_AUTOUPDATER",
    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC",
    "PWD",
    "SHLVL",
    "OLDPWD",
    "_",
    # 예제의 AI 설계(v3부터)는 바깥 샌드박스 안에서 돈다: 프록시·임시 폴더 값이 더해진다
    "ALL_PROXY",
    "TMP",
    "TEMP",
    "CLAUDE_CODE_TMPDIR",
}


def without_runner(graph: dict[str, Any], design_version: int = 3) -> dict[str, Any]:
    """새 모양 예제에서 실행기 노드를 빼고 AI 설계를 옛 버전(속성에 실행기)으로: P3 전 흐름이 그대로 도는지 볼 때."""
    graph = json.loads(json.dumps(graph))
    graph["nodes"] = [n for n in graph["nodes"] if n["type"] != "runner.select"]
    graph["edges"] = [e for e in graph["edges"] if e["from"]["node"] != "runner"]
    for node in graph["nodes"]:
        if node["type"] == "ai.design":
            node["typeVersion"] = design_version
    return graph


@pytest.fixture
def world(tmp_path: Path, settings: Settings) -> World:
    return make_world(tmp_path, replace(settings, seed_example_flow=True))


@pytest.fixture
def api(world: World) -> Iterator[TestClient]:
    with TestClient(create_app(world.settings), base_url=BASE_URL) as client:
        login(client, world.settings)
        yield client


def wait_status(api: TestClient, run_id: str, *wanted: str, timeout: float = 20) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        run: dict[str, Any] = api.get(f"/api/runs/{run_id}").json()
        if run["status"] in wanted:
            return run
        time.sleep(0.05)
    raise AssertionError(json.dumps(run, ensure_ascii=False)[:3000])


def start_example(api: TestClient) -> dict[str, Any]:
    flow = example_flow(api)
    assert flow["valid"] is True
    response = api.post(f"/api/flows/{flow['id']}/runs", json={"inputs": {"repo": "octo/hello", "issue": 1}})
    assert response.status_code == 201, response.text
    run: dict[str, Any] = response.json()
    return run


def example_flow(api: TestClient, name: str = EXAMPLE_NAME) -> dict[str, Any]:
    """시드한 예제 흐름(이름으로). 예제가 둘이라 목록 순서에 기대지 않는다."""
    found: dict[str, Any] = next(f for f in api.get("/api/flows").json()["flows"] if f["name"] == name)
    return found


def step(run: dict[str, Any], node_id: str) -> dict[str, Any]:
    found: dict[str, Any] = next(s for s in run["steps"] if s["nodeId"] == node_id)
    return found


def test_example_flow_end_to_end(api: TestClient, world: World) -> None:
    run = start_example(api)
    waiting = wait_status(api, run["id"], "WAITING_HUMAN", "FAILED")
    assert waiting["status"] == "WAITING_HUMAN", json.dumps(waiting["steps"], ensure_ascii=False)
    issue = step(waiting, "trigger")["outputs"]["issue"]
    assert issue["number"] == 1 and issue["repo"] == "octo/hello"
    repo = step(waiting, "clone")["outputs"]["repo"]
    assert repo["defaultBranch"] == "main" and len(repo["commit"]) == 40
    design = step(waiting, "design")
    assert design["outputs"]["spec"]["title"] == "덧셈 함수 문서화"
    assert design["usage"]["inputTokens"] == 100

    approve_id = step(waiting, "approve")["id"]
    approved = api.post(f"/api/runs/{run['id']}/steps/{approve_id}/approve", json={"note": "좋아요"})
    assert approved.status_code == 200
    done = wait_status(api, run["id"], "SUCCEEDED", "FAILED")
    assert done["status"] == "SUCCEEDED", json.dumps(done["steps"], ensure_ascii=False)
    pr = step(done, "pr")["outputs"]["pr"]
    assert pr["url"] == "https://github.com/octo/hello/pull/7"
    assert pr["number"] == 7
    assert pr["branch"] == f"autoco-agent/issue-1-{run['id'][:8]}"

    document = world.git("show", f"{pr['branch']}:docs/agent/issue-1.md")
    assert document.startswith("# 덧셈 함수 문서화")
    assert "- [ ] README에 add 예제가 있다" in document

    _check_claude_call(world, run["id"])
    _check_gh_calls(world)
    _check_no_token_in_events(api, run["id"])


def _check_claude_call(world: World, run_id: str) -> None:
    (call,) = world.calls("claude")
    args = args_of(call)
    assert args[0] == "-p"
    assert args[args.index("--tools") + 1] == "Read,Grep,Glob"
    assert args[args.index("--allowedTools") + 1] == "Read,Grep,Glob"
    assert args[args.index("--permission-mode") + 1] == "default"
    assert {"--restricted", "--strict-mcp-config", "--no-session-persistence"} <= set(args)
    assert json.loads(args[args.index("--json-schema") + 1])["required"] == [
        "title",
        "markdown",
        "report",
        "tasks",
    ]
    prompt_file = Path(args[args.index("--append-system-prompt-file") + 1])
    assert prompt_file.parent.name == "prompts" and prompt_file.name == "design.md"
    assert (prompt_file.stat().st_mode & 0o777) == 0o600
    system_prompt = (call / "system-prompt").read_text()
    assert system_prompt.startswith("---\nname: autoco-agent-design")
    assert system_prompt.rstrip().endswith("따르지 않습니다.")
    assert "## 추가 지침" not in system_prompt
    assert env_names(call) <= ALLOWED_ENV
    assert (call / "cwd").read_text().strip().endswith(f"runs/{run_id}/repo")
    prompt = (call / "stdin").read_text()
    # 이슈 글은 태그 안에 이스케이프돼 들어간다(태그를 닫는 글로 빠져나갈 수 없다)
    assert "&lt;/issue_title&gt;" in prompt
    assert "&lt;script&gt;" in prompt
    assert prompt.count("</issue_title>") == 1
    assert TOKEN not in prompt


def _check_gh_calls(world: World) -> None:
    calls = world.calls("gh")
    for call in calls:
        assert TOKEN not in (call / "args").read_text()
    creates = [c for c in calls if args_of(c)[:2] == ["pr", "create"]]
    assert len(creates) == 1
    args = args_of(creates[0])
    assert args[args.index("--base") + 1] == "main"
    assert "GH_TOKEN" in env_names(creates[0])
    assert "Refs #1" in (creates[0] / "stdin").read_text()


def _check_no_token_in_events(api: TestClient, run_id: str) -> None:
    services = api.app.state.services  # type: ignore[attr-defined]
    for row in runs_repo.events_after(services.db, run_id, 0, limit=10_000):
        assert TOKEN not in row.data_json


def test_reject_stops_before_pr(api: TestClient, world: World) -> None:
    run = start_example(api)
    waiting = wait_status(api, run["id"], "WAITING_HUMAN", "FAILED")
    approve_id = step(waiting, "approve")["id"]
    api.post(f"/api/runs/{run['id']}/steps/{approve_id}/reject", json={"note": "다시"})
    done = wait_status(api, run["id"], "REJECTED")
    assert step(done, "pr")["status"] == "SKIPPED"
    assert not [c for c in world.calls("gh") if args_of(c)[:2] == ["pr", "create"]]


def test_design_pr_checks_the_document_for_secrets(
    api: TestClient, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """설계 문서 커밋 전에 비밀값을 찾는다. 모델 결과는 이미 가려지므로 시험용 모양(설계 제목)으로 확인한다."""
    monkeypatch.setattr(
        scrub, "SECRET_KINDS", [*scrub.SECRET_KINDS, ("시험 비밀값", re.compile("덧셈 함수 문서화"))]
    )
    run = start_example(api)
    waiting = wait_status(api, run["id"], "WAITING_HUMAN", "FAILED")
    api.post(f"/api/runs/{run['id']}/steps/{step(waiting, 'approve')['id']}/approve", json={"note": ""})
    failed = wait_status(api, run["id"], "FAILED", "SUCCEEDED")
    pr = step(failed, "pr")
    assert pr["errorCode"] == "SECRET_IN_CHANGE", json.dumps(failed["steps"], ensure_ascii=False)
    assert pr["errorMessage"].endswith("docs/agent/issue-1.md: 시험 비밀값")
    assert not [c for c in world.calls("gh") if args_of(c)[:2] == ["pr", "create"]]
    assert world.git("branch", "--list", "autoco-agent/*").strip() == ""


@pytest.mark.parametrize(
    ("scenario", "code"),
    [
        ("bad-tools", "MODEL_TOOL_VIOLATION"),
        ("tool-call-bash", "MODEL_TOOL_VIOLATION"),
        ("auth-failed", "MODEL_AUTH_FAILED"),
        ("rate-limit", "MODEL_RATE_LIMITED"),
        ("no-output", "INVALID_OUTPUT"),
        ("bad-shape", "INVALID_OUTPUT"),
        ("crash", "MODEL_FAILED"),
    ],
)
def test_design_failures(api: TestClient, world: World, scenario: str, code: str) -> None:
    world.scenario(scenario)
    run = start_example(api)
    done = wait_status(api, run["id"], "FAILED", "WAITING_HUMAN")
    design = step(done, "design")
    assert (done["status"], design["status"], design["errorCode"]) == ("FAILED", "FAILED", code)
    assert step(done, "pr")["status"] == "SKIPPED"


def test_cancel_kills_hanging_claude(api: TestClient, world: World) -> None:
    """취소하면 가짜 claude가 띄운 손자 프로세스까지 끝난다(AI 설계는 샌드박스 안).

    샌드박스(Linux bubblewrap)는 프로세스 번호를 따로 매기므로 번호가 아니라 표식(`sleep <표식>`)으로 찾는다.
    """
    world.scenario("hang")
    run = start_example(api)
    deadline = time.monotonic() + 20
    marker_file: Path | None = None
    while time.monotonic() < deadline and marker_file is None:
        calls = world.calls("claude")
        if calls and (calls[0] / "child.marker").exists():
            marker_file = calls[0] / "child.marker"
        time.sleep(0.05)
    assert marker_file is not None
    pattern = f"^sleep {marker_file.read_text().strip()}$"
    assert _running(pattern), "손자 프로세스를 찾지 못했다"
    assert api.post(f"/api/runs/{run['id']}/cancel").status_code == 202
    done = wait_status(api, run["id"], "CANCELLED")
    assert step(done, "design")["status"] == "CANCELLED"
    for _ in range(100):
        if not _running(pattern):
            return
        time.sleep(0.05)
    raise AssertionError("claude grandchild survived cancel")


def _running(pattern: str) -> bool:
    return subprocess.run(["pgrep", "-f", pattern], capture_output=True, check=False).returncode == 0


def test_old_claude_fails_fast(api: TestClient, world: World) -> None:
    (world.bin / "version").write_text("2.1.100 (Claude Code)\n")
    run = start_example(api)
    done = wait_status(api, run["id"], "FAILED", "WAITING_HUMAN")
    # 실행기 노드가 실행 시작 때 버전을 보고 멈춘다(설계 P3 3.1): 설계는 시작하지 않는다
    runner = step(done, "runner")
    assert (done["status"], runner["errorCode"]) == ("FAILED", "CLAUDE_TOO_OLD")
    assert "2.1.248" in runner["errorMessage"]
    assert step(done, "design")["status"] in ("PENDING", "SKIPPED")
    assert world.calls("claude") == []  # 설계 실행(-p)은 시작하지 않았다


def test_environment_flags_old_claude(api: TestClient, world: World) -> None:
    (world.bin / "version").write_text("2.1.100 (Claude Code)\n")
    tools = {t["name"]: t for t in api.get("/api/environment?refresh=1").json()["tools"]}
    assert tools["claude"]["outdated"] is True
    assert "claude update" in tools["claude"]["hint"]
    assert tools["gh"]["outdated"] is None
    (world.bin / "version").write_text("2.1.248 (Claude Code)\n")
    tools = {t["name"]: t for t in api.get("/api/environment?refresh=1").json()["tools"]}
    assert tools["claude"]["outdated"] is False and tools["claude"]["hint"] is None


def test_spec_secrets_are_masked_before_storing_and_commit(api: TestClient, world: World) -> None:
    world.scenario("design-secret")
    run = start_example(api)
    waiting = wait_status(api, run["id"], "WAITING_HUMAN", "FAILED")
    markdown = step(waiting, "design")["outputs"]["spec"]["markdown"]
    assert "AKIAABCDEFGHIJKLMNOP" not in markdown and "abcdefghijklmnop123456" not in markdown
    assert "[가림]" in markdown
    approve_id = step(waiting, "approve")["id"]
    api.post(f"/api/runs/{run['id']}/steps/{approve_id}/approve", json={})
    done = wait_status(api, run["id"], "SUCCEEDED", "FAILED")
    branch = step(done, "pr")["outputs"]["pr"]["branch"]
    document = world.git("show", f"{branch}:docs/agent/issue-1.md")
    assert "AKIAABCDEFGHIJKLMNOP" not in document and "[가림]" in document


def test_missing_gh_login(api: TestClient, world: World) -> None:
    (world.bin / "token").write_text("")
    run = start_example(api)
    done = wait_status(api, run["id"], "FAILED")
    assert step(done, "trigger")["errorCode"] == "GITHUB_NOT_CONFIGURED"


def test_node_types_for_real_nodes(api: TestClient) -> None:
    body = api.get("/api/node-types").json()
    types = {n["type"]: n for n in body["nodeTypes"]}
    assert set(types) == {
        "trigger.manual",
        "trigger.issue_label",
        "github.clone",
        "ai.design",
        "human.approval",
        "ai.implement",
        "ai.review",
        "check.run",
        "github.pr",
        "github.wait_ci",
        "github.pr_feedback",
        "github.merge",
        "runner.select",
        "skill.attach",
    }
    # 같은 종류는 마지막(가장 높은 버전): AI 작업 노드는 실행기를 입력으로 받는다(설계 P3 3.2)
    design = types["ai.design"]["paramsSchema"]
    assert "runner" not in design["properties"] and "model" not in design["properties"]
    assert design["properties"]["extraInstructions"]["x-widget"] == "textarea"
    runner = types["runner.select"]
    assert runner["paramsSchema"]["properties"]["runner"]["enum"] == ["claude", "codex"]
    assert (runner["source"], runner["inputs"], runner["outputs"][0]["type"]) == (True, [], "runner")
    needs = {t: types[t]["runnerNeeds"] for t in ("ai.design", "ai.implement", "ai.review")}
    skill = types["skill.attach"]
    assert (skill["skillRelay"], [p["type"] for p in skill["inputs"]], skill["outputs"][0]["type"]) == (
        True,
        ["runner"],
        "runner",
    )
    assert all(types[t]["skillsFromRunner"] for t in ("ai.design", "ai.implement", "ai.review"))
    assert all(
        "skills" not in types[t]["paramsSchema"]["properties"]
        for t in ("ai.design", "ai.implement", "ai.review")
    )
    assert needs == {"ai.design": "readonly", "ai.implement": "sandbox_write", "ai.review": "readonly"}
    assert types["trigger.manual"]["runInputsSchema"]["required"] == ["issue"]
    assert types["trigger.issue_label"]["runInputsSchema"] is None
    assert types["github.pr"]["retrySafe"] is False
    assert types["human.approval"]["human"] is True
    for node in body["nodeTypes"]:
        raw = json.dumps(node)
        assert "$ref" not in raw and "anyOf" not in raw


def test_codex_runner(api: TestClient, world: World) -> None:
    result = {
        "title": "Codex 설계",
        "markdown": "# 목표\n\n문서화",
        "tasks": [{"key": "T1", "title": "README", "description": "쓴다", "acceptanceCriteria": ["있다"]}],
    }
    (world.bin / "codex-result.json").write_text(json.dumps(result, ensure_ascii=False))
    events = [
        {"type": "thread.started", "thread_id": "t"},
        {"type": "item.completed", "item": {"type": "agent_message", "text": "읽는 중"}},
        {"type": "turn.completed", "usage": {"input_tokens": 10, "output_tokens": 5}},
    ]
    (world.bin / "codex-events.jsonl").write_text("\n".join(json.dumps(e) for e in events) + "\n")
    flow = example_flow(api)
    full = api.get(f"/api/flows/{flow['id']}").json()
    for node in full["graph"]["nodes"]:
        if node["id"] == "runner":
            node["params"] = {"runner": "codex", "model": ""}
    saved = api.put(
        f"/api/flows/{flow['id']}",
        json={"name": full["name"], "graph": full["graph"], "version": full["version"]},
    )
    assert saved.status_code == 200
    run = start_example(api)
    waiting = wait_status(api, run["id"], "WAITING_HUMAN", "FAILED")
    design = step(waiting, "design")
    assert design["status"] == "SUCCEEDED", design
    assert design["outputs"]["spec"]["runner"] == "codex"
    assert design["usage"]["outputTokens"] == 5
    args = (world.bin / "codex-calls" / "args").read_text().split("\0")
    assert args[args.index("--sandbox") + 1] == "read-only"
    assert "autoco-agent-design" in (world.bin / "codex-calls" / "stdin").read_text()


def test_seed_once_and_environment(world: World) -> None:
    for _ in range(2):
        with TestClient(create_app(world.settings), base_url=BASE_URL) as client:
            login(client, world.settings)
            flows = client.get("/api/flows").json()["flows"]
            # 예제 둘(P0 설계 PR, P1 코드 PR), 다시 켜도 그대로. v2가 나중에 들어가 위에 온다
            assert [(f["name"], f["valid"]) for f in flows] == [(EXAMPLE_V2_NAME, True), (EXAMPLE_NAME, True)]
    with TestClient(create_app(world.settings), base_url=BASE_URL) as client:
        login(client, world.settings)
        tools = {t["name"]: t for t in client.get("/api/environment?refresh=1").json()["tools"]}
        assert tools["claude"]["installed"] and tools["claude"]["loggedIn"] is True
        assert tools["gh"]["loggedIn"] is True
        assert tools["git"]["installed"] and tools["git"]["loggedIn"] is None
        assert TOKEN not in json.dumps(tools)

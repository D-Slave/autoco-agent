# 기여 안내 (Contributing)

이슈·PR 환영합니다. 보안 문제는 공개 이슈 대신 [`SECURITY.md`](SECURITY.md)의 방법으로 알려 주세요.
설계 기준은 [`docs/specs/2026-12-06-p0.md`](docs/specs/2026-12-06-p0.md), 화면과 서버 사이 약속은 [`docs/specs/2026-12-06-p0-api.md`](docs/specs/2026-12-06-p0-api.md)입니다.
API 모양을 바꾸면 계약 문서·서버·화면·테스트를 같은 PR에서 함께 고칩니다.

## 개발 환경

필요한 것: macOS, 파이썬 3.11+, Node 20+·pnpm(`corepack enable pnpm`). `claude`·`gh`는 앱을 실제로 쓸 때만 필요하고 테스트에는 필요 없습니다.

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.lock
.venv/bin/pip install --no-deps -e .
(cd web && pnpm install --frozen-lockfile)
(cd e2e && pnpm install --frozen-lockfile && pnpm exec playwright install chromium)
```

앱 띄우기: `./run.sh`(화면 소스가 바뀌면 다시 빌드한다). 화면만 고칠 때는 `./run.sh --no-browser`로 서버를 띄워 두고 `cd web && pnpm build` 후 다시 띄운다
(화면은 서버와 같은 출처의 정적 파일이라 `next dev` 프록시를 쓰지 않는다).

## PR 전에 돌릴 것

CI(`.github/workflows/ci.yml`, macOS)와 같습니다. 모두 통과해야 합니다.

```sh
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/mypy
.venv/bin/pytest -q
(cd web && pnpm lint && pnpm typecheck && pnpm test && pnpm build)
(cd e2e && pnpm typecheck && pnpm test:e2e)
```

규칙:
- **테스트는 실제 Claude·GitHub를 부르지 않습니다.** 가짜 `claude`·`gh`·`codex`(`tests/fakes/bin/`)와 로컬 bare 레포(`tests/fakes/world.py`)를 씁니다.
  가짜 claude의 출력은 `tests/fakes/claude/<시나리오>.jsonl`(`#sleep`·`#exit`·`#hang`·`#stderr` 지시문)입니다.
- 비밀값(토큰·열쇠)을 커밋·로그·argv·화면에 넣지 않습니다. 자식 프로세스에는 환경변수 허용 목록만 넘깁니다(`runtime/process.py` `child_env`).
- 이슈·레포·모델 글은 신뢰하지 않는 데이터입니다. 프롬프트에서는 태그로 감싸고(`nodes/common.py` `tag`), 화면에서는 텍스트로만 보입니다(`dangerouslySetInnerHTML` 금지).
- 오류 메시지는 고정 문구입니다(사용자가 보낸 값을 되풀이하지 않습니다). 덧붙임은 가린 글만.
- 의존성은 정확한 버전으로 고정하고 잠금 파일(`requirements*.lock`, `web/pnpm-lock.yaml`, `e2e/pnpm-lock.yaml`)을 함께 고칩니다.
- 커밋 메시지는 `feat(…)`·`fix(…)`·`docs:`·`test(…)` 모양, 한국어 설명을 씁니다.

## 노드 하나 더하기

노드 하나 = `src/autoco_agent/nodes/` 아래 모듈 하나입니다. 노드 종류는 코드로만 등록합니다(사용자 노드 확장은 P0 범위 밖).

### 1. 속성 모델(Pydantic)

```python
from pydantic import BaseModel, ConfigDict, Field

class Params(BaseModel):
    model_config = ConfigDict(extra="forbid", title="라벨 달기")

    label: str = Field(default="autoco", title="라벨", description="이슈에 달 라벨", min_length=1, max_length=50)
    notify: bool = Field(default=False, title="알림")
```

- 화면 속성 칸은 이 모델의 JSON 스키마로 자동으로 그려지고, 서버도 같은 모델로 검증합니다(저장 때 `INVALID_PARAMS`).
- 쓸 수 있는 것은 계약 2.1의 **작은 부분집합**입니다: 평평한 객체, 칸 타입은 `str`·`int`·`float`·`bool`,
  `title`·`description`·`default`·`Literal[...]`(고르기)·`ge`/`le`·`min_length`/`max_length`·`pattern`.
  여러 줄 입력은 `json_schema_extra={"x-widget": "textarea"}`. 중첩 모델·`Optional`·리스트는 등록 때 막힙니다(`core/schema.py`).
- `extra="forbid"`를 꼭 둡니다(모르는 키를 받지 않게).
- 트리거 노드는 실행 시작 때 받을 입력 모델(`run_inputs_model`)도 둡니다(`nodes/trigger_manual.py`).

### 2. 실행 함수

```python
from typing import Any

from autoco_agent.core.errors import StepErrorCode
from autoco_agent.core.registry import Failed, NodeResult, Succeeded
from autoco_agent.nodes.common import IssueValue, parse_input
from autoco_agent.runtime.context import StepContext

async def execute(ctx: StepContext, params: Params, inputs: dict[str, Any]) -> NodeResult:
    issue = parse_input(IssueValue, inputs.get("issue"))
    if issue is None:
        return Failed(StepErrorCode.INVALID_INPUT, "이슈 입력이 올바르지 않습니다")
    ctx.log("worker", f"라벨 {params.label}을 답니다")
    ...
    return Succeeded({"issue": issue.model_dump()})
```

- 입력은 포트 이름 → 앞 단계 출력 값입니다. 받은 값은 다시 검증합니다(`parse_input`).
- 결과는 `Succeeded(outputs, usage=None)`·`Failed(code, detail)`·`WaitHuman(message)`(사람 대기, `decide` 함수와 함께: `nodes/human_approval.py`) 중 하나입니다.
- 외부 명령은 `runtime/process.py`의 `run_process`로(`group=ctx.processes`를 넘겨야 취소 때 프로세스 트리가 끝납니다), GitHub는 `runtime/github.py`의 `GitHub(ctx)`로 부릅니다.
  작업 파일은 `ctx.work_dir`(실행 작업 폴더) 안에만 씁니다. 로그는 `ctx.log`(가린 뒤 2KB에서 자름)로 남깁니다.
- 출력 값은 저장 전에 가려집니다. 새 오류 코드가 필요하면 `core/errors.py`·계약 4.1·화면 `web/lib/format.ts`의 문구를 함께 고칩니다.

### 3. 선언과 등록

```python
from autoco_agent.core.permissions import Permission
from autoco_agent.core.ports import Port, PortType
from autoco_agent.core.registry import NodeDefinition, NodeSpec

DEFINITION = NodeDefinition(
    NodeSpec(
        type="github.label",            # ^[a-z][a-z0-9_.-]*$
        type_version=1,                 # 속성·포트 모양을 바꾸면 올린다
        title="라벨 달기",
        description="이슈에 라벨을 단다",
        category="github",              # 팔레트 묶음: trigger · github · ai · human
        inputs=(Port("issue", PortType.ISSUE, "이슈"),),
        outputs=(Port("issue", PortType.ISSUE, "이슈"),),
        params_model=Params,
        permissions=frozenset({Permission.GITHUB_WRITE}),
        timeout_seconds=120,
        retry_safe=False,               # 서버 재시작 때 다시 해도 되는지(아니면 INTERRUPTED로 실패)
    ),
    execute,
)
```

그리고 `src/autoco_agent/nodes/__init__.py`의 `ALL`에 모듈을 더합니다. 그러면 `GET /api/node-types`에 나오고 팔레트에 보입니다(화면 코드는 고치지 않아도 됩니다).
새 포트 타입이 필요하면 `core/ports.py`의 `PortType`·`PORT_TYPE_TITLES`와 계약 3장을 고칩니다.

### 4. 테스트

- 단위 테스트: `tests/nodes/`(속성 모델 검증, 입력 검증, 출력 모양).
- 가짜 CLI로 통합 테스트: `tests/fakes/world.py`의 `make_world`(가짜 `claude`·`gh`, 로컬 bare 원격)와 `tests/test_example_flow.py`를 참고합니다.
- 노드가 예제 흐름에 들어가면 `seed.py`와 E2E(`e2e/tests/p0.spec.ts`)도 함께 고칩니다.

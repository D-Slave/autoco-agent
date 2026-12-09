# 기여 안내 (Contributing)

이슈·PR 환영합니다. 보안 문제는 공개 이슈 대신 [`SECURITY.md`](SECURITY.md)의 방법으로 알려 주세요.
설계 기준은 [`docs/specs/2026-12-06-p0.md`](docs/specs/2026-12-06-p0.md)·[`docs/specs/2026-12-07-p1.md`](docs/specs/2026-12-07-p1.md)·[`docs/specs/2026-12-08-p2.md`](docs/specs/2026-12-08-p2.md), 화면과 서버 사이 약속은 [`docs/specs/2026-12-06-p0-api.md`](docs/specs/2026-12-06-p0-api.md)·[`docs/specs/2026-12-07-p1-api.md`](docs/specs/2026-12-07-p1-api.md)·[`docs/specs/2026-12-08-p2-api.md`](docs/specs/2026-12-08-p2-api.md)입니다.
API 모양을 바꾸면 계약 문서·서버·화면·테스트를 같은 PR에서 함께 고칩니다.

## 개발 환경

필요한 것: macOS 또는 Linux(bubblewrap, [README](README.md#linux-샌드박스)), 파이썬 3.11+, Node 20+·pnpm(`corepack enable pnpm`). `claude`·`gh`는 앱을 실제로 쓸 때만 필요하고 테스트에는 필요 없습니다.
샌드박스 테스트(구현·검사·리뷰 노드, 예제 흐름 v2)는 실제 `sandbox-exec`·`bwrap`을 씁니다. 샌드박스가 없는 곳에서는 건너뜁니다.

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.lock
.venv/bin/pip install --no-deps -e .
(cd web && pnpm install --frozen-lockfile)
(cd e2e && pnpm install --frozen-lockfile && pnpm exec playwright install chromium)
```

git clone으로 받으면 `./run.sh`가 화면을 빌드하므로 Node·pnpm이 필요합니다. 앱 띄우기: `./run.sh`(화면 소스가 바뀌면 다시 빌드한다). 화면만 고칠 때는 `./run.sh --no-browser`로 서버를 띄워 두고 `cd web && pnpm build` 후 다시 띄운다
(화면은 서버와 같은 출처의 정적 파일이라 `next dev` 프록시를 쓰지 않는다).

## PR 전에 돌릴 것

CI(`.github/workflows/ci.yml`: macOS의 `backend`·`web`·`e2e`, Ubuntu의 `backend-linux`·`e2e-linux`, 두 OS의 `bundle`)와 같습니다. 모두 통과해야 합니다.

```sh
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/mypy
.venv/bin/pytest -q
(cd web && pnpm lint && pnpm typecheck && pnpm test && pnpm build)
(cd e2e && pnpm typecheck && pnpm test:e2e)
```

규칙:
- **테스트는 실제 Claude·GitHub를 부르지 않습니다.** 가짜 `claude`·`gh`·`codex`(`tests/fakes/bin/`)와 로컬 bare 레포(`tests/fakes/world.py`)를 씁니다.
  가짜 claude의 출력은 `tests/fakes/claude/<시나리오>.jsonl`(`#sleep`·`#exit`·`#hang`·`#stderr`·`#write <경로> <글>`(작업 폴더에 파일 쓰기) 지시문)입니다.
  시나리오 파일(`world.scenario(...)`)이 여러 줄이면 claude의 k번째 호출이 k번째 줄을 씁니다(예: `design-ok\nimplement-ok\nreview-block\n…`).
- 비밀값(토큰·열쇠)을 커밋·로그·argv·화면에 넣지 않습니다. 자식 프로세스에는 환경변수 허용 목록만 넘깁니다(`runtime/process.py` `child_env`).
- 이슈·레포·모델 글은 신뢰하지 않는 데이터입니다. 프롬프트에서는 태그로 감싸고(`nodes/common.py` `tag`), 화면에서는 텍스트로만 보입니다(`dangerouslySetInnerHTML` 금지).
- 오류 메시지는 고정 문구입니다(사용자가 보낸 값을 되풀이하지 않습니다). 덧붙임은 가린 글만.
- 의존성은 정확한 버전으로 고정하고 잠금 파일(`requirements*.lock`, `web/pnpm-lock.yaml`, `e2e/pnpm-lock.yaml`)을 함께 고칩니다. 파이썬 잠금은 손으로 고치지 말고 `scripts/lock.sh`로 다시 만듭니다(해시 포함, 아래 '잠금 파일').
- 커밋 메시지는 `feat(…)`·`fix(…)`·`docs:`·`test(…)` 모양, 한국어 설명을 씁니다.

## E2E

Playwright, 헤드리스 Chromium:

```sh
cd e2e
pnpm install --frozen-lockfile
pnpm exec playwright install chromium   # Playwright 공식 브라우저(처음 한 번)
pnpm test:e2e
```

E2E는 `run.sh`로 앱을 띄운다(임시 데이터 폴더, 빈 포트, `--no-browser`).
먼저 `gh`·`claude`·`codex`가 PATH에 아예 없는 채로 한 번 띄웠다 꺼서 설치·화면 빌드를 끝내고,
본 실행은 PATH 맨 앞에 가짜 `claude`·`gh`·`codex`(`tests/fakes/`)를 두고 GitHub 원격은 로컬 bare 레포(`file://`)로 둔다.
PATH의 다른 폴더에 진짜 `gh`·`claude`·`codex`가 있으면 시작하지 않고, 환경변수는 새로 만들며(사용자의 `GH_HOST`·토큰을 물려받지 않음) 프록시는 닫힌 로컬 포트로 둔다.
시나리오: 열쇠 주소 → 흐름 편집(끌어 놓기·연결·거절 이유·속성·저장·새로 고침) → 실행·승인 → 설계 PR, 반려, 설계 중 취소, 환경 점검, 틀린 Host·CSRF 없는 쓰기 403,
설계 페이지(파일 올리기로 스킬 추가 → 가짜 GitHub 검색으로 스킬 설치 → 새 설계에서 두 스킬로 실행 → 가짜 `claude`가 받은 시스템 프롬프트 파일의 스킬 순서 → 설계 기록),
예제 흐름 v2(설계 승인 → 구현 → 리뷰 지적 → 구현 회차 2(샌드박스 밖 쓰기 시도는 막힘) → 리뷰 통과 → 검사 → 코드 PR, 회차·diff·지적·검사 결과 화면), 흐름 내보내기 → 가져오기,
승인 대기 데스크톱 알림(가짜 `osascript`)·실행 합계·사용량, 시작하기 띠·레포 미리 점검, 업데이트 띠, PR 리뷰 반영(기다리는 중 표시 → 봇 무시 → 쓰기 권한자 승인).
시험 전용 환경변수: `AUTOCO_AGENT_TEST_SANDBOX_WRITE`(가짜 CLI가 샌드박스 안에서 호출 기록을 남길 폴더), `AUTOCO_AGENT_NOTIFY_GROUP_SECONDS=0`(알림 묶기 끔), `AUTOCO_AGENT_TEST_GITHUB_POLL_SECONDS`(CI·PR 리뷰 확인 주기를 초로).
`AUTOCO_E2E_KEEP=1`이면 끝난 뒤 임시 폴더(서버 로그 `run.log` 포함)를 남긴다.

## 구조

`src/autoco_agent/core`(그래프·검증·노드 등록부·상태 규칙, 순수 파이썬), `nodes`(노드 하나 = 모듈 하나),
`runtime`(실행기·프로세스 실행·작업 폴더·샌드박스·폴러), `db`(SQLModel·Alembic, 시작 때 자동 마이그레이션), `api`(FastAPI·SSE·로컬 보안·정적 화면),
`web`(Next.js 정적 내보내기), `e2e`(Playwright). 노드를 더하는 방법은 아래 "노드 하나 더하기".

## 잠금 파일

파이썬 의존성은 **`requirements.lock`(실행 + 빌드 도구)·`requirements-dev.lock`(개발·CI)** 두 파일로 고정한다.
패키지마다 정확한 버전과 **모든 배포 파일의 sha256 해시**가 들어 있고, `run.sh`·CI는 `--require-hashes`로 설치한다(해시가 다른 파일은 설치하지 않는다).
우리 패키지(`-e .`)는 잠금에 든 `setuptools`·`wheel`로 `--no-build-isolation` 설치한다(빌드 도구를 따로 받지 않게). `run.sh`는 `uv`가 있으면 `uv pip`, 없으면 파이썬 `venv` + `pip`로 같은 파일을 쓴다.

다시 만들기(개발자만, `uv` 필요):

```sh
scripts/lock.sh            # 지금 버전 그대로, 해시만 다시
scripts/lock.sh --upgrade  # 2주 전(EXCLUDE_NEWER)까지 올라온 최신 버전으로
```

입력은 `pyproject.toml`과 빌드 도구 목록 `requirements-build.in`이다. 실행 잠금은 개발 잠금의 버전을 따른다(두 파일의 같은 패키지는 같은 버전).
화면 의존성은 `web/pnpm-lock.yaml`, E2E 의존성은 `e2e/pnpm-lock.yaml`로 고정한다.

## 릴리스

버전은 `pyproject.toml` 하나가 기준이다. 버전을 올려 main에 머지한 뒤 `vX.Y.Z` 태그를 push하면 `.github/workflows/release.yml`이
태그와 버전을 맞춰 보고(다르면 실패) → CI와 같은 시험 → 묶음 만들기(`scripts/package.sh`) → Node 없이 띄워 보기(`scripts/smoke-bundle.sh`) → GitHub 릴리스에 묶음과 `SHA256SUMS`를 올린다.
묶음은 커밋된 소스에 빌드한 화면(`src/autoco_agent/static`, `.web-stamp`)과 릴리스 표시 파일(`src/autoco_agent/RELEASE`)을 더한 것이다.
CI의 `bundle` 잡은 PR마다 macOS·Linux에서 묶음을 만들어 Node 없이 띄워 본다.

순서: ① `pyproject.toml`의 `version`과 `web/package.json`의 `version`을 올리고 `CHANGELOG.md`에 그 버전 절을 쓴 PR을 머지 ② main에서 `git tag vX.Y.Z && git push origin vX.Y.Z`
③ 릴리스 워크플로가 끝나면 릴리스 페이지에서 묶음·`SHA256SUMS`를 받아 `shasum -a 256 -c`로 확인하고 띄워 본다.
버전 규칙: [유의적 버전](https://semver.org/lang/ko/)을 따르되, **0.x 동안은 마이너 버전에도 깨지는 변경이 있을 수 있다**(CHANGELOG에 "깨지는 변경"으로 적는다). `-`가 붙은 버전(`0.3.0-rc.1`)은 사전 릴리스로 올라간다.

## 노드 하나 더하기

노드 하나 = `src/autoco_agent/nodes/` 아래 모듈 하나입니다. 노드 종류는 코드로만 등록합니다(사용자 노드 확장은 아직 범위 밖).

### 1. 속성 모델(Pydantic)

```python
from pydantic import BaseModel, ConfigDict, Field


class Params(BaseModel):
    model_config = ConfigDict(extra="forbid", title="라벨 달기")

    label: str = Field(
        default="autoco", title="라벨", description="이슈에 달 라벨", min_length=1, max_length=50
    )
    notify: bool = Field(default=False, title="알림")
```

- 화면 속성 칸은 이 모델의 JSON 스키마로 자동으로 그려지고, 서버도 같은 모델로 검증합니다(저장 때 `INVALID_PARAMS`).
- 쓸 수 있는 것은 계약 2.1의 **작은 부분집합**입니다: 평평한 객체, 칸 타입은 `str`·`int`·`float`·`bool`,
  `title`·`description`·`default`·`Literal[...]`(고르기)·`ge`/`le`·`min_length`/`max_length`·`pattern`.
  여러 줄 입력은 `json_schema_extra={"x-widget": "textarea"}`. 중첩 모델·`Optional`은 등록 때 막힙니다(`core/schema.py`).
  리스트는 두 가지만 됩니다: 짧은 글 목록 `list[Annotated[str, StringConstraints(...)]]` + `json_schema_extra={"x-widget": "string-list"}`(예: `nodes/github_wait_ci.py`의 `ignore`),
  스킬 고르기 `x-widget: "skill-picker"`(`skill_stage`와 함께, `nodes/ai_review.py`).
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
- **갈래**: 출력 포트를 `branch=True`로 둘 이상 선언하고, 결과에서는 그중 **하나만** 채웁니다(`Succeeded({"passed": ...})`). 채우지 않은 갈래 뒤 노드는 건너뜁니다.
  지적을 내는 갈래는 `feedback` 타입(`nodes/change.py`의 `FeedbackValue`, 항목 50개·글 길이 상한)입니다. 그 포트가 아무 데도 이어지지 않은 채 채워지면 `FEEDBACK_UNHANDLED`로 실패하니, 되돌림으로 이을 수 있게 합니다.
- **되돌림 입력**: 지적을 받아 다시 할 수 있는 노드는 `Port("feedback", PortType.FEEDBACK, "되돌림", required=False, loop_target=True)`를 둡니다.
  되돌림 회차에서는 `inputs["feedback"]`에 지적이 들어옵니다. 그 글은 신뢰하지 않는 데이터라 프롬프트에 넣을 때 `feedback_prompt`(태그로 감쌈)를 씁니다(`nodes/ai_implement.py`).
- **명령 실행**: 레포 코드나 모델의 명령을 돌리는 노드는 `runtime/sandbox.py`의 `sandbox_session(...)` 안에서 `box.wrap(argv)`로 띄우고, 환경변수는 `child_env(..., box.env)`로 만듭니다.
  레포 `.git`과 프롬프트 폴더는 `deny_write`에 넣고, 시험용 `extra_write=ctx.settings.sandbox_extra_write`를 넘깁니다(`nodes/check_run.py`). 샌드박스를 쓸 수 없으면 `SANDBOX_UNAVAILABLE`로 실패합니다.
  GitHub 토큰이 필요한 일(push 등)은 샌드박스 밖에서 `GitHub(ctx)`로 합니다.

### 3. 선언과 등록

```python
from autoco_agent.core.permissions import Permission
from autoco_agent.core.ports import Port, PortType
from autoco_agent.core.registry import NodeDefinition, NodeSpec

DEFINITION = NodeDefinition(
    NodeSpec(
        type="github.label",  # ^[a-z][a-z0-9_.-]*$
        type_version=1,  # 속성·포트 모양을 바꾸면 올린다
        title="라벨 달기",
        description="이슈에 라벨을 단다",
        category="github",  # 팔레트 묶음: trigger · github · ai · check · human
        inputs=(Port("issue", PortType.ISSUE, "이슈"),),
        outputs=(Port("issue", PortType.ISSUE, "이슈"),),
        params_model=Params,
        permissions=frozenset({Permission.GITHUB_WRITE}),
        timeout_seconds=120,
        retry_safe=False,  # 서버 재시작 때 다시 해도 되는지(아니면 INTERRUPTED로 실패)
    ),
    execute,
)
```

샌드박스 안에서 명령을 돌리는 노드는 `sandboxed=True`(샌드박스를 못 쓰면 시작하지 않고 화면이 경고한다), 쓰기·명령 실행 노드에 스킬을 붙이면 `executes_commands=True`(외부 스킬은 신뢰를 켠 것만)도 둡니다.
속성·포트 모양을 바꾸는 새 버전은 `type_version`을 올린 새 모듈로 만들고, 옛 버전은 지우지 말고 `deprecated=True`로 남깁니다(지난 흐름·실행을 읽으려고).

그리고 `src/autoco_agent/nodes/__init__.py`의 `ALL`에 모듈을 더합니다. 그러면 `GET /api/node-types`에 나오고 팔레트에 보입니다(화면 코드는 고치지 않아도 됩니다).
새 포트 타입이 필요하면 `core/ports.py`의 `PortType`·`PORT_TYPE_TITLES`와 계약 3장을 고칩니다.

### 4. 테스트

- 단위 테스트: `tests/nodes/`(속성 모델 검증, 입력 검증, 출력 모양).
- 가짜 CLI로 통합 테스트: `tests/fakes/world.py`의 `make_world`(가짜 `claude`·`gh`, 로컬 bare 원격)와 `tests/test_example_flow.py`를 참고합니다.
- 샌드박스 노드는 실제 샌드박스로 시험합니다(`tests/test_p1_nodes.py`: 작업 폴더 밖·`.git` 쓰기가 막히는지).
- 화면 테스트의 노드 종류 목록(`web/test/nodeTypesP1.json`)은 서버의 `GET /api/node-types` 응답을 저장한 것입니다. 화면 테스트가 쓰는 노드를 바꾸면 다시 저장합니다.
- 노드가 예제 흐름에 들어가면 `seed.py`와 E2E(`e2e/tests/p0.spec.ts`·`p1.spec.ts`)도 함께 고칩니다.

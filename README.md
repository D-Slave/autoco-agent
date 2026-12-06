# autoco-agent

내 컴퓨터에서, 내 Claude/Codex·GitHub 로그인으로 도는 **노드 기반 개발 자동화 에이전트**.
로컬 서버 하나와 브라우저 화면으로 흐름(이슈 → 설계 → 사람 승인 → PR)을 만들고 돌린다. 서버 호스팅·가입·결제는 없다.

A local, node-based development automation agent. Clone it, run `./run.sh`, and build flows in your browser
that run on your machine with your existing `claude`/`codex` and `gh` logins.

> 상태: P0(뼈대) 개발 중. 방향은 [`docs/vision.md`](docs/vision.md), 설계는 [`docs/specs/2026-12-06-p0.md`](docs/specs/2026-12-06-p0.md),
> API 계약은 [`docs/specs/2026-12-06-p0-api.md`](docs/specs/2026-12-06-p0-api.md).

## 필요한 것 (P0는 macOS만)

| 도구 | 왜 | 설치 |
|---|---|---|
| 파이썬 3.11+ **또는** [uv](https://docs.astral.sh/uv/) | 서버 | `brew install uv` 또는 `brew install python@3.12` |
| Node 20+ · pnpm | 화면 빌드(처음·화면 소스가 바뀔 때만) | `brew install node` 후 `corepack enable pnpm` |
| `claude` CLI(로그인) | AI 설계 노드 | Claude Code 설치 후 터미널에서 로그인 |
| `gh` CLI(로그인) | 이슈 읽기·복제·PR | `brew install gh` 후 `gh auth login` |
| `codex` CLI(선택) | AI 설계 노드를 Codex로 | 설치 후 `codex login` |

토큰을 따로 넣지 않는다. 이미 로그인된 `claude`·`gh`·`codex`를 그대로 쓰고, GitHub 토큰은 쓸 때마다 `gh auth token`으로 받아 메모리에서만 쓴다.

## 실행

```sh
git clone https://github.com/D-Slave/autoco-agent.git
cd autoco-agent
./run.sh
```

`run.sh`가 하는 일:
1. macOS·파이썬(또는 uv)·Node·pnpm을 점검하고, 없으면 설치 방법을 보여 주고 끝낸다. `claude`·`gh` 로그인이 없으면 경고만 한다.
2. 처음이거나 잠금 파일이 바뀌었으면 파이썬 의존성을 `.venv`에 설치하고, 화면 소스가 바뀌었으면 `web/`을 빌드해 `src/autoco_agent/static`에 복사한다.
3. 데이터 폴더(`~/.autoco-agent`, 권한 700)와 브라우저 열쇠(`key`, 600)를 만든다(없을 때만).
4. 포트를 이미 다른 프로그램이 쓰고 있으면 시작하지 않는다.
5. 서버를 `http://127.0.0.1:7357`에 띄우고, 실행마다 만든 임의 값으로 `GET /api/health`에 물어 **이번에 띄운 그 서버**가 답하는지 확인한다(아니면 끝낸다).
6. `http://127.0.0.1:7357/#key=<열쇠>`를 터미널에 출력하고 브라우저를 연다. 열쇠는 `open` 명령 인자에 넣지 않는다(데이터 폴더의 600 HTML을 열고 몇 초 뒤 지운다).
   **터미널에 찍힌 주소는 열쇠가 들어 있는 민감한 값이다.** 화면 공유·채팅·이슈에 붙이지 말고, 새었으면 `./run.sh --reset-key`.

옵션: `--no-browser`(브라우저 안 열기), `--port 8000`, `--reset-key`(열쇠 바꾸기. 열린 세션은 끊긴다).
환경변수: `AUTOCO_AGENT_HOME`(데이터 폴더), `AUTOCO_AGENT_PORT`, `AUTOCO_AGENT_NO_BROWSER=1`, `AUTOCO_AGENT_CONCURRENCY`(동시에 도는 단계 수, 기본 1),
`AUTOCO_AGENT_RETENTION_DAYS`(끝난 실행의 작업 폴더 보관 일수, 기본 7).

## 로컬 보안

- 서버는 `127.0.0.1`에만 열린다.
- `Host` 헤더가 `127.0.0.1:<포트>`·`localhost:<포트>`가 아니면 거절한다(DNS 리바인딩 차단).
- 로그인 대신 열쇠: 화면이 주소의 `#key`를 한 번 보내면 HttpOnly·SameSite=Strict 세션 쿠키를 받는다. 쓰기 요청은 세션 + CSRF 헤더 + `Origin` 검사.
- 이슈·레포·모델 글은 신뢰하지 않는 데이터로 다룬다(프롬프트에서는 태그로 감싸고, 화면에는 텍스트로만).
- AI 설계 노드는 읽기 전용 도구(Read·Grep·Glob)만 쓴다. 자식 프로세스에는 허용 목록의 환경변수만 넘긴다. `claude` CLI는 2.1.248 이상이 필요하다(`--restricted`).
- 설계 노드의 기본 실행기는 Claude다. **Codex 읽기 전용 샌드박스는 홈 폴더 전체를 읽을 수 있다**(쓰기는 막힘). 민감한 파일이 홈에 있으면 Claude를 쓴다.
- git에 넘기는 GitHub 토큰은 `https` + 설정한 GitHub 호스트(`AUTOCO_AGENT_GITHUB_URL`, 기본 `https://github.com`)에만 준다. `GH_HOST`가 그 호스트와 다르면 거절한다.
- 로그·화면·단계 출력(설계 문서 포함)은 저장 전에 토큰 모양(GitHub·Anthropic·OpenAI·AWS·Slack·npm·JWT·`Bearer …`)을 가린다.
- 위협 모델과 알려진 한계: [`SECURITY.md`](SECURITY.md).

## 개발

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.lock && .venv/bin/pip install --no-deps -e .
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/mypy
.venv/bin/pytest -q
(cd web && pnpm install --frozen-lockfile && pnpm build)
```

테스트는 실제 Claude·GitHub를 부르지 않는다(가짜 `claude`·`gh` 실행 파일과 로컬 bare 레포, `tests/fakes/`).

구조: `src/autoco_agent/core`(그래프·검증·노드 등록부·상태 규칙, 순수 파이썬), `nodes`(노드 하나 = 모듈 하나),
`runtime`(실행기·프로세스 실행·작업 폴더), `db`(SQLModel·Alembic, 시작 때 자동 마이그레이션), `api`(FastAPI·SSE·로컬 보안·정적 화면), `web`(Next.js 정적 내보내기).

### 잠금 파일

설계는 `uv.lock`을 기준으로 했지만, 지금 레포에는 **`requirements.lock`(실행)·`requirements-dev.lock`(개발·CI)** 이 있다.
첫 잠금을 만든 환경에 `uv`가 없었고, 설치 스크립트를 인터넷에서 받아 실행하지 않는다는 규칙 때문이다.
두 파일은 `pip install --uploaded-prior-to <2주 전 날짜> ...` 후 `pip freeze`로 만든 정확한 버전 목록이다(해시는 아직 없다).

`run.sh`는 둘 다 지원한다:
- `uv`가 있고 `uv.lock`이 있으면 `uv sync --frozen`
- `uv`만 있으면 `uv pip install -r requirements.lock`
- 없으면 파이썬 `venv` + `pip install -r requirements.lock`

`uv`가 있는 환경에서 `uv lock`으로 `uv.lock`을 만들어 커밋하면 그때부터 `uv` 사용자는 그것을 쓴다(두 잠금은 같은 버전으로 맞춘다).
화면 의존성은 `web/pnpm-lock.yaml`로 고정한다.

## 라이선스

MIT. `src/autoco_agent/nodes/skills/design/`의 설계 지침은 [obra/superpowers](https://github.com/obra/superpowers)(MIT)를 바탕으로 다시 썼다(같은 폴더 `SOURCE.md`).

# autoco-agent

내 컴퓨터에서, 내 Claude/Codex·GitHub 로그인으로 도는 **노드 기반 개발 자동화 에이전트**.
로컬 서버 하나와 브라우저 화면으로 흐름(이슈 → 설계 → 사람 승인 → PR)을 만들고 돌린다. 서버 호스팅·가입·결제는 없다.

A local, node-based development automation agent. Clone it, run `./run.sh`, and build flows in your browser
that run on your machine with your existing `claude`/`codex` and `gh` logins.

> 상태: P0(뼈대) 구현 완료(2026-12-06). 실제 Claude·GitHub로 끝까지 돌려 보는 확인은 남았다(테스트는 가짜 CLI로만 돈다).
> 방향은 [`docs/vision.md`](docs/vision.md), 설계는 [`docs/specs/2026-12-06-p0.md`](docs/specs/2026-12-06-p0.md),
> API 계약은 [`docs/specs/2026-12-06-p0-api.md`](docs/specs/2026-12-06-p0-api.md), 보안은 [`SECURITY.md`](SECURITY.md), 기여는 [`CONTRIBUTING.md`](CONTRIBUTING.md).

## 무엇을 하나

- 브라우저 캔버스에서 노드를 이어 흐름을 만든다. 포트에는 타입(`이슈`·`레포`·`설계`·`승인`·`PR`)이 있어 맞는 것끼리만 이어진다.
- P0 노드 5개: **수동 시작**(레포·이슈 번호 → `gh`로 이슈 읽기) → **레포 복제** → **AI 설계**(Claude 또는 Codex, 읽기 전용) →
  **사람 승인**(화면에서 승인·반려) → **설계 PR**(`docs/agent/issue-<번호>.md`를 새 브랜치에 커밋하고 PR).
- 실행은 단계별로 화면에 실시간(SSE)으로 보이고, 승인 단계에서 멈춰 기다린다. 서버를 다시 켜도 기다리던 실행은 그대로다.
- 처음 켜면 예제 흐름 **이슈 → 설계 → 승인 → 설계 PR**이 들어 있다.

## 필요한 것 (macOS·Linux)

| 도구 | 왜 | 설치 |
|---|---|---|
| 파이썬 3.11+ **또는** [uv](https://docs.astral.sh/uv/) | 서버 | `brew install uv` 또는 `brew install python@3.12` (Linux: `sudo apt install python3 python3-venv`) |
| Node 20+ · pnpm | 화면 빌드. **릴리스 묶음에는 빌드한 화면이 있어 필요 없다**(git clone이거나 화면 소스를 고쳤을 때만) | `brew install node` 후 `corepack enable pnpm` (Linux: 배포판 패키지나 nodejs.org) |
| `claude` CLI **2.1.248 이상**(로그인) | AI 설계 노드. 읽기 전용 실행 옵션 `--restricted`가 이 버전부터 있다 | Claude Code 설치 후 터미널에서 로그인, 오래됐으면 `claude update` |
| `gh` CLI(로그인) | 이슈 읽기·복제·PR | `brew install gh`(Linux: `sudo apt install gh`) 후 `gh auth login` |
| `git` | 복제·커밋·push | macOS 기본(Xcode Command Line Tools), Linux `sudo apt install git` |
| bubblewrap(Linux만) | 구현·검사 노드의 샌드박스. macOS는 기본 `sandbox-exec`을 쓴다 | `sudo apt install bubblewrap`, 아래 [Linux 샌드박스](#linux-샌드박스) |
| `codex` CLI(선택) | AI 설계 노드를 Codex로 | 설치 후 `codex login` |

토큰을 따로 넣지 않는다. 이미 로그인된 `claude`·`gh`·`codex`를 그대로 쓰고, GitHub 토큰은 쓸 때마다 `gh auth token`으로 받아 메모리에서만 쓴다.
`claude`가 2.1.248보다 낮으면 설계 단계는 시작하지 않고 `CLAUDE_TOO_OLD`로 실패한다(환경 점검 화면에 빨간 표시).

## 설치·실행

릴리스 묶음(Node 필요 없음): [릴리스 페이지](https://github.com/D-Slave/autoco-agent/releases)에서 `autoco-agent-X.Y.Z.tar.gz`와 `SHA256SUMS`를 받는다.

```sh
shasum -a 256 -c SHA256SUMS          # Linux: sha256sum -c SHA256SUMS
tar -xzf autoco-agent-X.Y.Z.tar.gz
cd autoco-agent-X.Y.Z
./run.sh
```

개발용(git clone, 화면을 빌드하므로 Node·pnpm이 필요하다):

```sh
git clone https://github.com/D-Slave/autoco-agent.git
cd autoco-agent
./run.sh
```

화면 아래에 버전이 보인다(git clone이면 "개발용 git 체크아웃"이 붙는다).
릴리스 묶음은 하루 한 번 `gh`로 최신 릴리스 번호만 읽어, 더 새 버전이 있으면 화면 위에 띠와 릴리스 노트 링크를 보인다. 자동으로 받거나 바꾸지 않는다.
끄려면 환경 점검 화면의 "업데이트 확인"이나 `AUTOCO_AGENT_NO_UPDATE_CHECK=1`. git clone에서는 기본으로 꺼져 있다.
새 버전은 새 폴더에 풀어 `./run.sh`로 띄우면 된다(데이터 폴더는 그대로 쓰고 시작할 때 마이그레이션한다. 옛 버전으로 되돌리기는 지원하지 않는다).

`run.sh`가 하는 일:
1. macOS·파이썬(또는 uv)·Node·pnpm을 점검하고, 없으면 설치 방법을 보여 주고 끝낸다. `claude`·`gh` 로그인이 없으면 경고만 한다.
2. 처음이거나 잠금 파일이 바뀌었으면 파이썬 의존성을 `.venv`에 설치하고, 화면 소스가 바뀌었으면 `web/`을 빌드해 `src/autoco_agent/static`에 복사한다.
3. 데이터 폴더(`~/.autoco-agent`, 권한 700)와 브라우저 열쇠(`key`, 600)를 만든다(없을 때만). 여기부터 umask 077이라 데이터 폴더 안의 파일은 모두 600·700이다(서버도 시작 때 077로 둔다).
4. 포트를 이미 다른 프로그램이 쓰고 있으면 시작하지 않는다.
5. 서버를 `http://127.0.0.1:7357`에 띄우고, 실행마다 만든 임의 값으로 `GET /api/health`에 물어 **이번에 띄운 그 서버**가 답하는지 확인한다(아니면 끝낸다).
6. `http://127.0.0.1:7357/#key=<열쇠>`를 터미널에 출력하고 브라우저를 연다(Linux는 화면이 있을 때만 `xdg-open`, 서버·SSH에서는 주소만 보인다). 열쇠는 `open` 명령 인자에 넣지 않는다(데이터 폴더의 600 HTML을 열고 몇 초 뒤 지운다).
   **터미널에 찍힌 주소는 열쇠가 들어 있는 민감한 값이다.** 화면 공유·채팅·이슈에 붙이지 말고, 새었으면 `./run.sh --reset-key`.

옵션: `--no-browser`(브라우저 안 열기), `--port 8000`, `--reset-key`(열쇠 바꾸기. 열린 세션은 끊긴다). 끝내려면 터미널에서 Ctrl+C.

| 환경변수 | 기본 | 뜻 |
|---|---|---|
| `AUTOCO_AGENT_HOME` | `~/.autoco-agent` | 데이터 폴더 |
| `AUTOCO_AGENT_PORT` | `7357` | 포트 |
| `AUTOCO_AGENT_NO_BROWSER` | | `1`이면 브라우저를 열지 않는다 |
| `AUTOCO_AGENT_CONCURRENCY` | `1` | 동시에 도는 단계 수(1~16) |
| `AUTOCO_AGENT_RETENTION_DAYS` | `7` | 끝난 실행의 작업 폴더 보관 일수 |
| `AUTOCO_AGENT_NO_UPDATE_CHECK` | | `1`이면 새 버전 확인을 하지 않는다 |
| `AUTOCO_AGENT_GITHUB_URL` | `https://github.com` | GitHub 주소(GitHub Enterprise면 그 주소). `GH_HOST`를 쓴다면 같은 호스트여야 한다 |

## 첫 흐름 돌려 보기

1. `./run.sh`가 연 브라우저(또는 터미널에 찍힌 주소)로 들어간다. 주소의 `#key=…`는 화면이 바로 지운다.
2. **흐름** 목록에서 예제 흐름 **이슈 → 설계 → 승인 → 설계 PR**을 연다. 캔버스에 노드 5개가 이어져 있다.
   - 왼쪽 팔레트에서 노드를 끌어 놓거나 눌러서 더하고, 출력 포트(오른쪽 점)에서 입력 포트(왼쪽 점)로 끌어 잇는다. 타입이 다르면 이유를 보여 주고 막는다.
   - 노드를 누르면 오른쪽에 속성 칸이 나온다(예: AI 설계의 실행기 `claude`/`codex`, 추가 지시). **저장**하면 버전이 하나 오른다.
     검증에 실패한 흐름도 초안으로 저장되지만 실행은 막힌다. 저장하지 않은 변경은 새로 고치면 버려진다.
3. **실행**을 누르고 레포(`owner/name`)와 이슈 번호를 넣는다. 내 레포의 작은 이슈로 시작하자.
4. 실행 상세 화면에서 단계가 차례로 바뀌는 것을 본다(수동 시작 → 레포 복제 → AI 설계). 단계를 누르면 그 단계의 결과와 로그만 본다.
5. **사람 승인** 단계에서 멈추면 설계 단계 결과(설계 문서·태스크)를 읽고 메모와 함께 **승인** 또는 **반려**한다.
   - 승인: 설계 PR 단계가 `autoco-agent/issue-<번호>-<실행 id 앞 8자>` 브랜치에 `docs/agent/issue-<번호>.md`를 커밋·push하고 PR을 연다. 실행은 **성공**.
   - 반려: 실행은 **반려됨**으로 끝나고 남은 단계는 **건너뜀**.
6. 돌고 있는 실행은 **취소**로 멈출 수 있다(돌던 CLI 프로세스 트리를 끝낸다).
7. **환경 점검** 화면에서 macOS·파이썬·`claude`·`codex`·`gh`·`git`의 설치·로그인·버전 상태와 데이터 폴더 크기를 본다.
   빨간 줄은 필수 도구가 없거나, 로그인이 안 됐거나, 버전이 너무 낮은 것이다.

## 내 레포에 예제 흐름 v2 돌리기

예제 흐름 **이슈 → 설계 → 승인 → 구현 → 리뷰 → 검사 → PR**은 이렇게 돈다.

```
수동 시작 → 복제 → 설계 → 승인 ─(반려)↺ 설계
                         └─(승인)→ 구현 → 리뷰 ─(지적)↺ 구현(최대 2)
                                          └─(통과)→ 검사 ─(실패)↺ 구현(최대 2)
                                                         └─(통과)→ PR
```

순서:

1. **도구와 로그인**: 위 [필요한 것](#필요한-것-macoslinux). `gh auth login`의 계정에 그 레포의 push·PR 권한이 있어야 한다.
2. **레포 기본 브랜치에 `.autoco-agent.yml`을 커밋한다**(아래 [검사 설정 파일](#검사-설정-파일-autoco-agentyml)). 없으면 검사 단계가 `CHECKS_NOT_CONFIGURED`로 실패한다.
   검사 명령은 **기본 브랜치에 있는 파일**에서만 읽는다. AI가 구현 중에 이 파일을 고쳐도 그 실행의 검사는 바뀌지 않는다.
3. `./run.sh`로 띄우고 **환경 점검** 화면에서 확인한다: `claude`·`gh` 로그인, **샌드박스** 칸이 통과(Linux는 [Linux 샌드박스](#linux-샌드박스)).
   샌드박스를 쓸 수 없으면 구현·검사 노드는 `SANDBOX_UNAVAILABLE`로 시작하지 않는다(흐름 편집 화면에도 경고가 뜬다).
4. 레포에 **작은 이슈**를 하나 연다(예: "README에 설치 방법 한 줄 추가"). 처음에는 바뀌는 파일이 몇 개뿐인 일로 시작하자.
5. **흐름** 목록에서 예제 v2의 **실행**을 누르고 레포(`owner/name`)와 이슈 번호를 넣는다.
6. **설계 승인**: 승인 상자에 설계 글이 보인다. 읽고 **승인**하면 구현이 시작한다. **반려**하면 메모가 지적이 되어 설계부터 다시 한다(최대 2회).
   승인하기 전에는 구현이 돌지 않는다.
7. **구현 → 리뷰 → 검사**는 사람 없이 돈다.
   - 구현은 `autoco-agent/issue-<번호>-<실행 id 앞 8자>` 브랜치에 커밋한다(작성자 `autoco-agent`).
   - 리뷰가 막는 지적(`blocker`)을 내거나 검사가 실패하면 구현이 그 지적을 받아 고친다. 캔버스와 단계 목록에 **회차**가 오르고, 되돌림 연결 글에 쓴 횟수(`↺ 1/2`)가 보인다.
   - 단계를 누르면 바뀐 파일과 diff, 리뷰 지적, 검사 명령별 결과(출력 끝)를 본다. 지난 회차는 펼쳐서 본다.
8. **PR**: 검사를 통과하면 그 브랜치를 push하고 PR을 연다. 본문은 설계 요약·태스크·바뀐 파일·로컬 검사 결과, 이슈는 `Refs #<번호>`로만 건다(닫지 않는다).
   병합은 사람이 GitHub에서 한다(예제에는 병합 노드가 없다).

되돌림을 다 써도 고쳐지지 않으면 그 단계가 `LOOP_LIMIT`로 실패하고 마지막 지적을 남긴다. 이슈를 더 작게 나누거나, 흐름 편집에서 되돌림 연결을 눌러 상한(최대 5)을 올린다.

### 검사 설정 파일 (`.autoco-agent.yml`)

레포 루트에 둔다. 검사 노드는 `setup`을 차례로, 그다음 `checks`를 모두 돌린다.

```yaml
version: 1
setup:                        # 선택. 하나라도 실패하면 checks는 돌지 않는다
  - name: 의존성 설치
    run: ["pnpm", "install", "--frozen-lockfile", "--store-dir", ".pnpm-store"]
    network: [registry.npmjs.org]   # setup에만: 이 단계에서 나갈 수 있는 호스트
    timeoutMinutes: 10
checks:                       # 하나 이상
  - name: 린트
    run: ["pnpm", "lint"]
  - name: 테스트
    run: "pnpm test -- --run"   # 문자열 한 줄이면 /bin/sh -c로 돈다
    timeoutMinutes: 15          # 기본 10, 최대 60
```

| 규칙 | |
|---|---|
| `run` | 인자 배열(셸 없음) 또는 문자열 한 줄(`/bin/sh -c`). 레포 루트에서, `CI=true`로 돈다 |
| 샌드박스 | 쓰기는 실행 작업 폴더와 단계 임시 폴더(`TMPDIR`)만. `~/.ssh`·`~/.aws`·`~/.config/gh` 같은 비밀 폴더는 읽기도 막힌다 |
| 네트워크 | 기본 차단. `setup`의 `network`에 적은 호스트만 허용 프록시(`HTTPS_PROXY`, 443 포트)로 나간다. 와일드카드는 `*.example.com` 한 단계까지. `checks`에는 `network`를 쓸 수 없다 |
| 홈 폴더 캐시 | 홈에 캐시를 쓰는 도구(`pnpm` 저장소, `npm`·`pip` 캐시 등)는 쓰기가 막힌다. 위 예처럼 캐시를 레포 안으로 돌리거나(`--store-dir .pnpm-store`, `npm ci --cache .npm-cache`, `pip install --no-cache-dir`) 끈다 |
| 크기 | 파일 64KB, `setup`·`checks` 합쳐 20개까지 |
| 결과 | 명령마다 통과·실패와 출력 끝 200줄(비밀값 모양은 가림). 실패하면 실패한 명령 이름과 출력 끝이 구현에 지적으로 간다 |
| 뒷정리 | 검사가 끝나면 작업 폴더를 커밋 상태로 되돌린다(`.gitignore`에 있는 파일은 둔다) |

검사 노드는 레포가 주는 명령을 돌린다. 신뢰하는 레포에만 쓰고, 이 파일을 바꾸는 PR은 사람이 읽고 병합한다([`SECURITY.md`](SECURITY.md)).

### 라벨로 시작하기(선택)

**라벨 트리거** 노드로 시작하는 흐름은 사람이 실행하지 않고, **켜 두면** 서버가 몇 분마다(2~60분, 기본 5분) 레포의 그 라벨(기본 `autoco`)을 확인한다.

- 흐름 편집에서 수동 시작 대신 라벨 트리거를 두고 레포·라벨을 정해 저장한 뒤 **켜기**.
- **켠 뒤에 붙은 라벨만** 실행한다. 라벨을 단 사람이 레포에 쓰기 권한(write·maintain·admin)이 있을 때만이고, 같은 라벨 이벤트로 두 번 돌지 않는다.
- 다시 돌리려면 라벨을 뗐다가 다시 단다. 실행이 끝나도 앱은 라벨을 바꾸지 않는다.
- 서버가 꺼져 있는 동안은 확인하지 않는다(켜면 그 사이 붙은 라벨을 읽는다). 마지막 확인 시각과 GitHub 호출 한도 대기는 환경 점검 화면에 보인다.
- 켜진 흐름은 지울 수 없다. 먼저 끈다.

### 병합 노드(선택)

**병합** 노드는 예제에 없다. 흐름에 넣으면 ① 로컬 검사가 PR 머리 커밋에서 통과 ② GitHub 검사가 그 커밋에서 모두 통과(**CI 기다리기** 노드) ③ 사람 승인이 모두 있을 때만
`gh pr merge --match-head-commit <sha>`로 병합한다. 민감한 경로(`.github/`·`.autoco-agent.yml`·`CLAUDE.md` 등)를 바꾼 변경은 늘 거부한다(`SENSITIVE_CHANGE`). 브랜치는 지우지 않는다.

### PR 리뷰 반영 노드(선택)

**PR 리뷰 반영** 노드(`github.pr_feedback`)는 예제에 없다. 코드 PR(보통 **CI 기다리기** 뒤)에 이어 두면 몇 분마다(1~60분, 기본 5분) PR의 리뷰와 줄 코멘트를 읽는다.

- 레포 쓰기 권한(write·maintain·admin)이 있는 사람 계정이 **지금 PR 머리 커밋**에 남긴 글만 센다. 봇·권한 없는 사람·옛 커밋의 글은 세지 않는다.
- 변경 요청 리뷰나 코멘트가 있으면 **지적** 출력으로 나간다. 이것을 **구현** 노드의 되돌림 입력에 이으면 구현이 고친 뒤 같은 PR에 새 커밋을 올린다. 코멘트는 지적으로 보지 않게 끌 수 있다(`countComments`).
- 지적 없이 승인 리뷰가 있으면 **승인됨** 출력으로 PR을 그대로 넘긴다(예: 병합 노드로).
- 기다리는 시간 상한(1~168시간, 기본 24시간)을 넘으면 `FEEDBACK_TIMEOUT`. PR이 닫히거나 누가 다른 커밋을 올리면 멈춘다.
- **쓰기 권한자의 코멘트는 구현 모델에 넘어간다.** 데이터로 감싸 넘기지만, 남의 글을 옮겨 붙이면 그 글도 지시처럼 읽힐 수 있다. 공개 레포에서는 PR에 남기는 글을 조심한다.

### 흐름 내보내기·가져오기

흐름 편집의 **내보내기**는 저장한 버전을 JSON 파일로 받는다. 흐름 목록의 **가져오기**는 그 파일(256KB까지)로 **새 흐름**을 만든다(이름 뒤 "(가져옴)", 라벨 트리거는 꺼진 채).
추가 지시와 스킬은 모델 지시문이 되니 **가져온 흐름은 실행 전에 노드마다 읽어 본다**. 스킬은 내 스킬 중 이름·출처가 같은 것으로만 맞추고, 없으면 빠졌다고 알린다.

## 설계 페이지와 스킬

상단 **설계** 메뉴는 이슈 하나를 넣고 바로 설계를 돌리는 화면이다(흐름 편집 없이). 왼쪽 하위 메뉴 넷:

- **새 설계**: 레포·이슈, 설계 흐름(`수동 시작`·`AI 설계`를 하나씩 가진 흐름, 기본은 예제 흐름), 실행기·모델·문서 언어·추가 지시, 스킬을 고르고 **설계 시작**.
  흐름은 그대로 돌리되 이번 실행 사본의 `AI 설계` 속성만 바뀐다(흐름 원본은 그대로). 시작하면 실행 상세 화면으로 간다.
- **설계 기록**: 설계 단계가 있는 실행(설계 제목·쓴 스킬·PR 링크). **같은 설정으로 다시**는 그 실행의 설정으로 새 설계를 채운다(그 사이 지워진 스킬은 빼고 알린다).
- **스킬**: 설계 모델에게 붙이는 지침(`SKILL.md` + 같은 폴더의 참고 `.md`, **마크다운 글만**). **+ 스킬 추가**로 들여온다:
  ① 파일 올리기 ② 내 Claude 스킬(`~/.claude/skills`) ③ GitHub 검색 ④ 마켓플레이스 레포(Claude 플러그인 마켓플레이스 형식).
  GitHub·마켓플레이스 스킬은 미리 보기에서 본 커밋 SHA·내용 해시로 고정해 설치하고, 업데이트는 바뀐 줄을 보고 누를 때만 한다.
- **기본값**: 새 설계에 미리 채울 흐름·실행기·모델·문서 언어·스킬 묶음, 설계 PR 문서 경로 틀(예 `docs/specs/{date}-issue-{number}.md`).

고른 스킬은 실행을 만들 때 사본으로 고정한다(나중에 스킬을 고치거나 지워도 지난 실행은 그대로). 내장 **기본 설계** 스킬은 늘 맨 앞에 들어간다.
**외부 스킬은 모델에게 주는 지시문이다.** 설치 전에 미리 보기로 내용을 읽자([`SECURITY.md`](SECURITY.md)).
흐름 편집 화면의 AI 설계 노드에서도 같은 스킬 칸으로 고를 수 있다.

## 데이터 폴더

`~/.autoco-agent/`(또는 `AUTOCO_AGENT_HOME`). 폴더는 700, 파일은 600.

| 경로 | 내용 |
|---|---|
| `data.db`(+ `-wal`·`-shm`) | SQLite(흐름·실행·단계·로그). 시작 때 마이그레이션을 자동으로 적용한다 |
| `key` | 브라우저 열쇠 |
| `runs/<실행 id>/` | 실행 작업 폴더(복제한 레포 등). 실행이 끝나고 보관 기간(기본 7일) 뒤 지운다 |
| `logs/` | 로그 |

비밀값(GitHub·Claude 토큰)은 저장하지 않는다. 로그·단계 결과는 저장 전에 토큰 모양을 가린다.
처음부터 다시 시작하려면 서버를 끄고 데이터 폴더를 지운다(`rm -rf ~/.autoco-agent`). 흐름·실행 기록도 함께 사라진다.

## 열쇠 바꾸기

```sh
./run.sh --reset-key
```

새 열쇠를 만들고 새 주소를 출력한다. 옛 주소와 열려 있던 브라우저 세션은 모두 끊긴다(화면에 "run.sh가 출력한 주소로 다시 여세요").
서버가 떠 있으면 먼저 끄고(Ctrl+C) 실행한다.

## 문제 해결

| 증상 | 할 일 |
|---|---|
| `포트 7357를 이미 다른 프로그램이 쓰고 있습니다` | 그 프로그램을 끄거나 `./run.sh --port 8000` |
| `포트 …에서 다른 프로그램이 답합니다` | 다른 프로그램이 포트에서 답해 열쇠 주소를 열지 않고 끝낸 것이다. 그 프로그램을 확인하고 다른 포트를 고른다 |
| 화면에 "run.sh가 출력한 주소로 다시 여세요" | 세션이 없거나 열쇠가 바뀌었다. 터미널에 찍힌 `#key=` 주소를 다시 연다 |
| "주소의 열쇠가 지금 열쇠와 다릅니다" | `--reset-key` 전의 옛 주소다. 새 주소를 연다 |
| 틀린 열쇠를 여러 번 넣어 429 | 1분 기다린다(틀린 열쇠는 1분에 10번까지) |
| 설계 단계 `CLAUDE_TOO_OLD` | `claude update`로 2.1.248 이상으로 올린다 |
| 설계 단계 `MODEL_NOT_CONFIGURED`·`MODEL_AUTH_FAILED` | `claude`(또는 `codex`)를 설치하고 터미널에서 로그인한다 |
| `GITHUB_NOT_CONFIGURED` | `gh auth login`. `GH_HOST`를 쓴다면 `AUTOCO_AGENT_GITHUB_URL`과 같은 호스트로 맞춘다 |
| `GIT_FAILED`·`GITHUB_FAILED` | 단계 결과의 덧붙임(가린 글)을 본다. 레포 권한(push·PR)과 브랜치 보호 규칙을 확인한다 |
| `INTERNAL` | 서버 내부 오류. 자세한 내용은 `run.sh`를 띄운 터미널의 서버 로그에만 있다. 되풀이되면 이슈로 알려 준다(비밀값은 지우고) |
| 화면 빌드 실패 | Node 20+·pnpm을 확인하고 `cd web && pnpm install --frozen-lockfile && pnpm build`로 오류를 본다 |
| 파이썬 의존성 설치가 꼬임 | `.venv`를 지우고 `./run.sh`를 다시 실행한다 |
| 구현·검사 단계 `SANDBOX_UNAVAILABLE` | 환경 점검 화면의 샌드박스 칸을 본다. Linux는 아래 [Linux 샌드박스](#linux-샌드박스) |
| `CHECKS_NOT_CONFIGURED`·`CHECKS_CONFIG_INVALID` | 기본 브랜치에 `.autoco-agent.yml`을 커밋한다. 모양은 [검사 설정 파일](#검사-설정-파일-autoco-agentyml) |
| 검사가 설치 단계에서 실패 | 단계 결과의 출력 끝을 본다. 네트워크가 필요하면 `setup`의 `network`에 호스트를, 홈에 캐시를 쓰는 도구면 캐시를 레포 안으로 |
| `LOOP_LIMIT` | 되돌림 상한까지 고쳐도 리뷰·검사를 넘지 못했다. 마지막 지적을 보고 이슈를 줄이거나 상한을 올린다 |
| `CHANGE_EMPTY` | 구현이 아무 파일도 바꾸지 않았다. 설계·이슈를 더 구체적으로 |
| `CHANGE_TOO_LARGE` | 바뀐 파일 200개·줄 50,000개를 넘었다. 이슈를 나눈다 |
| `SENSITIVE_CHANGE` | 구현이 `.github/`·`.autoco-agent.yml` 같은 민감 경로를 바꿨다. PR은 승인이 연결돼 있어야 열리고, 병합은 사람이 한다 |
| `SECRET_IN_CHANGE` | 바뀐 내용(또는 PR에 넣을 설계 문서)에 토큰·키가 있어 커밋·push하지 않았다. 오류 글에 파일과 종류가 있다. 이슈 글이 토큰을 적게 유도했는지 보고, 실제 토큰이 새었다고 보이면 그 토큰을 폐기한다 |
| `FEEDBACK_UNHANDLED` | 리뷰·검사·CI의 지적·실패 출력이 아무 데도 이어져 있지 않다. 되돌림 연결을 잇는다 |
| `CI_TIMEOUT`·`MERGE_CONDITIONS_UNMET` | CI가 시간 제한 안에 끝나지 않았거나, 병합 조건(로컬 검사·GitHub 검사·승인이 같은 커밋)이 맞지 않는다 |
| `FEEDBACK_TIMEOUT` | PR 리뷰 반영 노드가 기다리는 시간 안에 쓰기 권한자의 승인도 지적도 받지 못했다. 리뷰를 남기고 다시 실행하거나 상한을 올린다 |

## Linux 샌드박스

구현·검사 노드는 명령을 [bubblewrap](https://github.com/containers/bubblewrap)(`bwrap`) 안에서 돌린다. 없거나 막혀 있어도 앱은 뜨고 설계·승인·PR은 되지만, 그 노드는 `SANDBOX_UNAVAILABLE`로 시작하지 않는다. `run.sh`와 환경 점검 화면이 상태를 알려 준다.

```bash
sudo apt install bubblewrap
```

**Ubuntu 23.10 이상**은 AppArmor가 비특권 사용자 네임스페이스를 막아 `bwrap`이 `setting up uid map: Permission denied`로 실패한다(`/proc/sys/kernel/apparmor_restrict_unprivileged_userns`가 `1`). 시스템 전체의 제한을 끄지 말고 `bwrap`에만 허용 프로필을 더한다.

```bash
sudo tee /etc/apparmor.d/bwrap >/dev/null <<'EOF'
abi <abi/4.0>,
include <tunables/global>

profile bwrap /usr/bin/bwrap flags=(unconfined) {
  userns,

  include if exists <local/bwrap>
}
EOF
sudo apparmor_parser -r /etc/apparmor.d/bwrap
```

`bwrap`이 다른 경로(`command -v bwrap`)에 있으면 프로필의 경로를 바꾼다. 컨테이너 안처럼 사용자 네임스페이스를 아예 쓸 수 없는 곳에서는 구현·검사 노드를 쓸 수 없다.

## 로컬 보안

- 서버는 `127.0.0.1`에만 열린다. `Host`가 `127.0.0.1:<포트>`·`localhost:<포트>`가 아니면 403(DNS 리바인딩 차단).
- 로그인 대신 열쇠: 화면이 주소의 `#key`를 한 번 보내면 HttpOnly·SameSite=Strict 세션 쿠키를 받는다. 쓰기 요청은 세션 + CSRF 헤더 + `Origin` 검사.
- 이슈·레포·모델 글은 신뢰하지 않는 데이터로 다룬다(프롬프트에서는 태그로 감싸고, 화면에는 텍스트로만).
- AI 설계·리뷰 노드는 읽기 전용 도구(Read·Grep·Glob)만 쓰고 `claude --restricted`로 돈다. 자식 프로세스에는 허용 목록의 환경변수만 넘긴다.
- 구현·검사 노드는 샌드박스 안에서 돈다: 쓰기는 실행 작업 폴더만(`.git` 폴더도 막는다), 비밀 폴더 읽기 금지, 네트워크는 모델 API·`setup`에 적은 호스트만. GitHub 토큰은 샌드박스에 넘기지 않는다(push·PR은 밖에서 한다). 검사 명령은 키체인도 막는다. 모델 단계는 macOS 키체인을 읽을 수 있어서(모델 로그인 때문), 커밋·push 전에 바뀐 내용에서 토큰·키를 찾아 있으면 멈춘다([`SECURITY.md`](SECURITY.md) 알려진 한계).
- 외부 스킬은 단계별로 **신뢰를 켠 것만** 구현 노드에서 고를 수 있다(스킬 상세 화면).
- **Codex 읽기 전용 샌드박스는 홈 폴더 전체를 읽을 수 있다**(쓰기는 막힘). 그래서 기본 실행기는 Claude이고, 민감한 파일이 홈에 있으면 Codex를 고르지 않는다.
- git에 넘기는 GitHub 토큰은 `https` + 설정한 GitHub 호스트에만 준다. 로그·화면·단계 결과는 저장 전에 토큰 모양을 가린다.
- 위협 모델과 알려진 한계: [`SECURITY.md`](SECURITY.md).

## 개발·테스트

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.lock && .venv/bin/pip install --no-deps -e .
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/mypy
.venv/bin/pytest -q
(cd web && pnpm install --frozen-lockfile && pnpm lint && pnpm typecheck && pnpm test && pnpm build)
```

E2E(Playwright, 헤드리스 Chromium):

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
예제 흐름 v2(설계 승인 → 구현 → 리뷰 지적 → 구현 회차 2(샌드박스 밖 쓰기 시도는 막힘) → 리뷰 통과 → 검사 → 코드 PR, 회차·diff·지적·검사 결과 화면), 흐름 내보내기 → 가져오기.
`AUTOCO_E2E_KEEP=1`이면 끝난 뒤 임시 폴더(서버 로그 `run.log` 포함)를 남긴다.

**테스트(pytest·vitest·E2E)는 실제 Claude·GitHub를 부르지 않는다.**

구조: `src/autoco_agent/core`(그래프·검증·노드 등록부·상태 규칙, 순수 파이썬), `nodes`(노드 하나 = 모듈 하나),
`runtime`(실행기·프로세스 실행·작업 폴더·샌드박스·폴러), `db`(SQLModel·Alembic, 시작 때 자동 마이그레이션), `api`(FastAPI·SSE·로컬 보안·정적 화면),
`web`(Next.js 정적 내보내기), `e2e`(Playwright). 노드를 더하는 방법은 [`CONTRIBUTING.md`](CONTRIBUTING.md).

### 잠금 파일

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

### 릴리스

버전은 `pyproject.toml` 하나가 기준이다. 버전을 올려 main에 머지한 뒤 `vX.Y.Z` 태그를 push하면 `.github/workflows/release.yml`이
태그와 버전을 맞춰 보고(다르면 실패) → CI와 같은 시험 → 묶음 만들기(`scripts/package.sh`) → Node 없이 띄워 보기(`scripts/smoke-bundle.sh`) → GitHub 릴리스에 묶음과 `SHA256SUMS`를 올린다.
묶음은 커밋된 소스에 빌드한 화면(`src/autoco_agent/static`, `.web-stamp`)과 릴리스 표시 파일(`src/autoco_agent/RELEASE`)을 더한 것이다.
CI의 `bundle` 잡은 PR마다 macOS·Linux에서 묶음을 만들어 Node 없이 띄워 본다.

## 라이선스

MIT. `src/autoco_agent/nodes/skills/design/`의 설계 지침은 [obra/superpowers](https://github.com/obra/superpowers)(MIT)를 바탕으로 다시 썼다(같은 폴더 `SOURCE.md`).

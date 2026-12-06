# 설계 페이지·스킬 라이브러리 API 계약 (2026-12-06)

> 상태: 백엔드 구현과 맞춘 계약(설계 `docs/specs/2026-12-06-design-page.md` 태스크 1~3). 화면(태스크 4)은 이 문서와
> `docs/specs/2026-12-06-p0-api.md`만 보고 만든다. 바꾸면 코드·테스트와 함께 고친다.
> 서버 코드: `src/autoco_agent/api/routes_skills.py`, `routes_skill_sources.py`, `routes_design.py`, `skill_views.py`.

## 0. 공통

P0 계약 0장을 그대로 따른다: 같은 출처, JSON(camelCase), UTC ISO 8601 시각(없으면 `null`), id는 32자 소문자 16진수,
쓰기 요청(`POST`·`PUT`·`PATCH`·`DELETE`)은 세션 + `X-CSRF-Token` + `Origin`, 오류 모양 `{ "error": { "code", "message", ... } }`
(`message`는 고정 문구, 사용자 값을 되풀이하지 않는다).

### 0.1 추가 오류 코드

| HTTP | code | 언제 · 덧붙는 칸 |
|---|---|---|
| 404 | `SKILL_NOT_FOUND` | 스킬 id가 없음, 내 Claude 스킬 이름이 없음 |
| 422 | `SKILL_INVALID` | 스킬 파일 규칙 위반. `rule`(1.3) |
| 422 | `SKILL_TOO_LARGE` | 크기 상한. `rule`: `FILE_SIZE`(파일 64KB)·`SKILL_SIZE`(스킬 256KB)·`FILE_COUNT`(파일 20개)·`RUN_SIZE`(실행 한 번 추가 스킬 합계 256KB) |
| 409 | `SKILL_CONTENT_CHANGED` | 설치·업데이트 때 서버가 그 커밋으로 다시 받은 내용 해시가 요청의 `contentHash`와 다름(다시 미리 보기) |
| 422 | `SKILL_UNAVAILABLE` | 실행을 만들 때 쓸 수 없는 스킬. `nodeId`, `index`(그 노드 `skills`의 0부터 위치), `reason`: `MISSING`·`DISABLED`·`STAGE`(그 단계에 쓸 수 없음)·`UNTRUSTED`(쓰기 단계인데 외부 스킬 신뢰 없음) |
| 403 | `SKILL_BUILTIN` | 내장 스킬 고치기·지우기 |
| 409 | `SKILL_VERSION_CONFLICT` | `PATCH /api/skills/{id}`의 `version`이 다름. `currentVersion` |
| 409 | `SKILL_NOT_UPDATABLE` | GitHub·마켓플레이스 스킬이 아닌데 업데이트 확인·업데이트 |
| 404 | `SOURCE_NOT_FOUND` | 마켓플레이스 레포 id가 없음 |
| 409 | `SOURCE_EXISTS` | 이미 등록한 레포 |
| 422 | `MARKETPLACE_INVALID` | `marketplace.json`이 형식에 맞지 않음(필수 `name`·`plugins`, 512KB, JSON), 또는 그 파일이 없고 스킬 모음 배치(`skills/*/SKILL.md`·`*/SKILL.md`)도 없음 |
| 429 | `GITHUB_RATE_LIMITED` | GitHub 호출 한도. `retryAt`(다시 해도 되는 시각, 모르면 `null`) |
| 503 | `GITHUB_UNAVAILABLE` | `gh`가 없거나 로그인돼 있지 않음(화면은 "환경 점검" 안내) |
| 404 | `GITHUB_NOT_FOUND` | GitHub에 그 레포·경로·커밋이 없음 |
| 502 | `GITHUB_FAILED` | 그 밖의 GitHub 실패(시간 초과 30초 포함) |
| 422 | `DESIGN_FLOW_INVALID` | 새 설계 흐름에 `trigger.manual`·`ai.design`이 하나씩이 아님, 또는 `flowId`도 기본 흐름도 없음 |

설정 저장의 버전 충돌은 P0의 `VERSION_CONFLICT`(`currentVersion`), 본문 모양 오류는 `INVALID_REQUEST`(`fields`)다.

## 1. 스킬

### 1.1 모양

```json
// Skill (목록)
{
  "id": "3f2a...", "name": "API 점검", "description": "API 설계 점검표",
  "sourceKind": "GITHUB",            // BUILTIN · UPLOAD · LOCAL_CLAUDE · GITHUB · MARKETPLACE
  "source": { /* SkillSource */ },
  "license": "MIT",                  // SPDX 또는 null(라이선스 없음 → 화면 경고)
  "stages": ["design"],              // design · implement · test (늘 이 순서)
  "trustedStages": [],               // implement · test 중 사용자가 신뢰한 단계(stages의 부분집합)
  "contentHash": "<sha256 64자 16진수>",
  "enabled": true,
  "builtin": false,                  // sourceKind == BUILTIN
  "version": 3,                      // PATCH 낙관적 잠금
  "fileCount": 2, "totalSize": 1834, // 바이트(UTF-8)
  "createdAt": "...", "updatedAt": "..."
}

// SkillDetail = Skill + 
{ "files": [ { "path": "SKILL.md", "size": 1200, "content": "---\nname: ..." }, { "path": "refs/guide.md", "size": 634, "content": "..." } ] }
```

`SkillSource`(종류별, 칸은 늘 이것뿐):

| sourceKind | source |
|---|---|
| `BUILTIN` | `{}` |
| `UPLOAD` | `{ "uploadedAt": "..." }` |
| `LOCAL_CLAUDE` | `{ "name": "<~/.claude/skills 아래 폴더 이름>", "importedAt": "..." }` |
| `GITHUB` | `{ "repo": "octo/skills", "path": "skills/api-check/SKILL.md", "commitSha": "<40자>", "ref": null, "fetchedAt": "...", "url": "https://github.com/octo/skills/tree/<sha>/skills/api-check" }` |
| `MARKETPLACE` | `GITHUB` 칸 + `{ "sourceId": "<마켓플레이스 id>", "marketplace": "octo/market", "plugin": "design-kit" }` |

- `url`은 서버가 만든 링크다(설정한 GitHub 호스트, 기본 `https://github.com`). 화면은 다른 링크를 만들지 않는다.
- `files[].content`·`name`·`description`은 **신뢰하지 않는 글**이다. 텍스트로만 보인다(HTML·마크다운 원시 HTML 금지).
- 내용 해시: 경로 순으로 정렬한 `[[경로, 내용], ...]`을 JSON(UTF-8, 공백 없음)으로 만든 것의 sha256.

```json
// Skipped (저장하지 않은 파일, "받지 않음"으로 보인다)
{ "path": "scripts/run.sh", "reason": "NOT_MARKDOWN" }   // NOT_MARKDOWN · HIDDEN · NOT_REGULAR(링크·서브모듈 등) · TOO_DEEP · INVALID_PATH

// SaveResult (올리기·가져오기·설치·업데이트 응답)
{ "skill": SkillDetail, "skipped": [Skipped], "updated": false }   // updated: 같은 출처의 기존 스킬을 바꿨으면 true
```

### 1.2 규칙(모든 들여오기 공통)

- 파일: 스킬 폴더 기준 상대 경로(`/` 구분, 4단계까지, 200자), `..`·`.`·빈 조각·절대 경로·`\`·숨김(`.`로 시작) 금지, `.md`만 저장,
  루트에 `SKILL.md` 필수, 대소문자만 다른 중복 금지. UTF-8(BOM은 뗀다), NUL 없음.
- 크기: 파일 64KB, 스킬 256KB, 파일 20개.
- 이름·설명: `SKILL.md` 머리말(YAML, `---`로 감싼 맨 앞)의 `name`(64자)·`description`(500자). 없으면 폴더 이름·본문 첫 문단.
  줄바꿈·제어 문자는 공백으로 바꾼다.

### 1.3 `SKILL_INVALID`의 `rule`

`PATH`(경로 모양), `HIDDEN`(숨김 조각), `EXTENSION`(`.md` 아님), `DUPLICATE`(대소문자만 다른 중복), `SKILL_MD_MISSING`,
`NUL`, `ENCODING`(UTF-8 아님), `FRONTMATTER`(머리말 YAML이 틀리거나 객체가 아니거나 닫는 `---` 없음), `NAME`(이름을 정할 수 없음).

### `GET /api/skills?stage=design`
- `stage`(선택): `design`·`implement`·`test`. 주면 그 단계를 가진 스킬만.
- 200: `{ "skills": [Skill] }` — 내장이 맨 앞, 그다음 이름 순. 꺼진 스킬도 들어 있다(화면이 `enabled`로 거른다).

### `GET /api/skills/{id}`
- 200: `SkillDetail` · 404 `SKILL_NOT_FOUND`

### `PATCH /api/skills/{id}`
- 요청: `{ "version": 3, "enabled": false, "stages": ["design", "implement"], "trustedStages": ["implement"] }` (`version` 필수, 나머지 선택)
- `trustedStages`는 `implement`·`test`만, `stages`의 부분집합이어야 한다(아니면 422 `INVALID_REQUEST`, `fields: ["trustedStages"]`).
  `stages`만 바꾸면 빠진 단계의 신뢰는 함께 꺼진다. 신뢰를 켜기 전 화면은 경고 문구와 확인을 받는다(설계 7장).
- 200: `SkillDetail`(`version` + 1)
- 오류: 403 `SKILL_BUILTIN`, 404 `SKILL_NOT_FOUND`, 409 `SKILL_VERSION_CONFLICT`(`currentVersion`), 422 `INVALID_REQUEST`

### `DELETE /api/skills/{id}`
- 204. 지난 실행의 고정 사본은 남는다. 오류: 403 `SKILL_BUILTIN`, 404 `SKILL_NOT_FOUND`

### `POST /api/skills/upload`
화면이 브라우저 파일 선택으로 고른 `.md` 파일을 글로 읽어 보낸다.
- 요청: `{ "files": [ { "path": "team-rules/SKILL.md", "content": "..." }, { "path": "team-rules/refs/a.md", "content": "..." } ], "stages": ["design"] }`
  - `files` 1~60개(`path` 300자, `content` 70,000자), `stages` 선택(기본 `["design"]`).
  - 모든 경로가 같은 첫 폴더 아래면(폴더째 고름) 그 폴더를 떼고, 그 이름을 이름 후보로 쓴다.
  - `.md`가 아닌 파일은 저장하지 않고 `skipped`(`NOT_MARKDOWN`)로 돌려준다.
- 201: `SaveResult`(늘 새 스킬, `updated: false`)
- 오류: 422 `SKILL_INVALID`(`rule`)·`SKILL_TOO_LARGE`(`rule`)·`INVALID_REQUEST`

### `GET /api/skills/local`
`~/.claude/skills/<이름>/SKILL.md`(환경변수 `CLAUDE_CONFIG_DIR`가 있으면 그 아래 `skills/`)만 본다. 링크인 폴더·파일은 보이지 않는다.
- 200:
```json
{ "available": true,   // 스킬 폴더가 있는지(false면 skills는 [])
  "skills": [ { "name": "good", "title": "API 점검", "description": "...", "valid": true, "importedSkillId": null } ] }
```
- `name`은 폴더 이름(`^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$`만 보인다), `title`은 머리말 이름, `valid: false`는 머리말이 틀림,
  `importedSkillId`는 이미 가져온 스킬 id(그러면 "다시 가져오기").

### `POST /api/skills/local/import`
- 요청: `{ "name": "good", "stages": ["design"] }`
- 201: `SaveResult`(새로 가져옴) · 200: `SaveResult`(`updated: true`, 같은 이름을 다시 가져와 내용을 바꿈. 신뢰는 꺼진다)
- 링크 파일은 `skipped`(`NOT_REGULAR`), 숨김은 `HIDDEN`, `.md`가 아닌 파일은 `NOT_MARKDOWN`.
- 오류: 404 `SKILL_NOT_FOUND`(없음·링크 폴더·`SKILL.md` 없음), 422 `SKILL_INVALID`·`SKILL_TOO_LARGE`·`INVALID_REQUEST`

## 2. GitHub에서 들여오기

GitHub는 서버가 사용자의 `gh` 로그인으로 `api.github.com`(또는 설정한 GitHub Enterprise 호스트)만 부른다. 화면은 GitHub를 직접 부르지 않는다.

### `GET /api/skills/github/search?q=<검색어>&page=1`
- `q` 1~200자(앞뒤 공백 제외, 서버가 ` filename:SKILL.md`를 붙인다), `page` 1~10(한 쪽 30개).
- 200:
```json
{
  "items": [
    { "repo": "octo/skills", "path": "skills/api-check/SKILL.md", "name": "api-check",
      "url": "https://github.com/octo/skills", "stars": 42, "license": "MIT",
      "pushedAt": "2026-12-01T00:00:00Z", "description": "레포 설명(신뢰하지 않는 글)",
      "installedSkillId": null }
  ],
  "page": 1, "totalCount": 45, "hasMore": true
}
```
- `name`은 `SKILL.md` 폴더 이름(루트면 레포 이름). `stars`·`license`·`pushedAt`은 레포 정보를 못 받으면 `null`(5분 캐시).
- 오류: 422 `INVALID_REQUEST`, 429 `GITHUB_RATE_LIMITED`(코드 검색 한도는 분당 몇 번 수준), 503 `GITHUB_UNAVAILABLE`, 502 `GITHUB_FAILED`

### `GET /api/skills/github/preview?repo=octo/skills&path=skills/api-check/SKILL.md[&ref=<40자 SHA>]`
- `path`는 레포 안 `SKILL.md` 경로(숨김 폴더 `.claude/skills/...`는 된다, `..` 안 됨). `ref`가 없으면 기본 브랜치 머리 커밋으로 고정한다.
  마켓플레이스 목록(3장)의 스킬은 그 `commitSha`를 `ref`로 넘긴다.
- 폴더 안 파일을 하위 폴더까지(경로 4단계, 목록 호출 10번까지) 받는다.
- 200 `Preview`:
```json
{
  "repo": "octo/skills", "path": "skills/api-check/SKILL.md",
  "commitSha": "<40자>", "contentHash": "<64자>",
  "name": "API 점검", "description": "...", "license": "MIT", "stars": 42,
  "url": "https://github.com/octo/skills/tree/<sha>/skills/api-check",
  "files": [ { "path": "SKILL.md", "size": 120, "content": "..." } ],
  "skipped": [ { "path": "run.sh", "reason": "NOT_MARKDOWN" } ],
  "totalSize": 120,
  "existingSkillId": null      // 같은 레포·경로를 이미 설치했으면 그 id(설치하면 업데이트가 된다)
}
```
- 오류: 422 `INVALID_REQUEST`(`fields`), 422 `SKILL_INVALID`·`SKILL_TOO_LARGE`, 404 `GITHUB_NOT_FOUND`, 429·503·502

### `POST /api/skills/github/install`
- 요청: `{ "repo": "octo/skills", "path": "skills/api-check/SKILL.md", "commitSha": "<미리 보기의 값>", "contentHash": "<미리 보기의 값>", "stages": ["design"], "sourceId": null, "plugin": null }`
  - 마켓플레이스에서 고른 스킬이면 `sourceId`(마켓플레이스 id)와 `plugin`(플러그인 이름)을 넣는다 → `sourceKind: "MARKETPLACE"`.
    그 플러그인이 `marketplace.json`에서 고정한 값(`sha`, 없으면 `ref`)을 `source.ref`로 저장한다(업데이트 확인이 따른다).
    이미 검색으로 설치한 같은 레포·경로를 마켓플레이스에서 설치하면 출처 종류가 `MARKETPLACE`로 바뀐다.
- 서버가 그 커밋으로 다시 받아 해시가 다르면 409 `SKILL_CONTENT_CHANGED`(아무것도 저장하지 않는다). 늘 **미리 보기에서 본 그 내용**만 저장한다.
- 201: `SaveResult`(새 스킬) · 200: `SaveResult`(`updated: true`, 같은 레포·경로가 이미 있어 내용을 바꿈, 신뢰는 꺼진다)
- 오류: 404 `SOURCE_NOT_FOUND`, 409 `SKILL_CONTENT_CHANGED`, 422 `INVALID_REQUEST`·`SKILL_INVALID`·`SKILL_TOO_LARGE`, 404 `GITHUB_NOT_FOUND`, 429·503·502

### `POST /api/skills/{id}/check-update`
GitHub·마켓플레이스 스킬만. 저장한 `ref`(없으면 기본 브랜치)의 지금 머리 커밋으로 받아 비교한다(`ref`가 커밋 SHA면 그 커밋이라 바뀌지 않는다). 본문 없음.
- 200:
```json
{
  "skillId": "3f2a...", "changed": true,
  "current": { "commitSha": "<지금 고정한 SHA>", "contentHash": "<지금 해시>" },
  "latest": Preview,                // existingSkillId = 이 스킬 id
  "diff": [ { "path": "SKILL.md", "status": "modified", "diff": "--- a/SKILL.md\n+++ b/SKILL.md\n@@ ...\n-규칙 1\n+규칙 2\n" } ]
}
```
- `diff[].status`: `added`·`removed`·`modified`. `diff[].diff`는 unified diff 글(합계 200,000자에서 자름, 텍스트로만 보인다).
- 오류: 404 `SKILL_NOT_FOUND`, 409 `SKILL_NOT_UPDATABLE`, 422 `SKILL_INVALID`·`SKILL_TOO_LARGE`, 404·429·503·502 GitHub 오류

### `POST /api/skills/{id}/update`
- 요청: `{ "commitSha": "<latest.commitSha>", "contentHash": "<latest.contentHash>" }`
- 서버가 그 커밋으로 다시 받아 해시를 비교한다(설치와 같음). 바꾸면 `trustedStages`는 `[]`로 돌아간다.
- 200: `SaveResult`(`updated: true`)
- 오류: 404 `SKILL_NOT_FOUND`, 409 `SKILL_NOT_UPDATABLE`·`SKILL_CONTENT_CHANGED`, 422, GitHub 오류

## 3. 마켓플레이스 레포

Claude 플러그인 마켓플레이스 형식(`.claude-plugin/marketplace.json`)의 레포를 등록한다. 기본으로 등록된 마켓플레이스는 없다.

```json
// Source
{
  "id": "9c1d...", "repo": "octo/market", "name": "team-market",
  "kind": "marketplace",            // marketplace | collection(marketplace.json 없이 skills/*/SKILL.md·*/SKILL.md를 찾은 스킬 모음 레포)
  "pluginCount": 6, "skillCount": 2,
  "fetchedAt": "...", "fetchedCommit": "<40자>",
  "url": "https://github.com/octo/market",
  "createdAt": "..."
}
```

### `GET /api/skill-sources`
- 200: `{ "sources": [Source] }` (등록한 순)

### `POST /api/skill-sources`
- 요청: `{ "repo": "owner/name" }`
- 기본 브랜치 머리 커밋에서 `marketplace.json`(512KB 상한)을 읽어 검사하고 플러그인·스킬 목록을 만들어 둔다(트리 API).
- 201: `Source` · 오류: 409 `SOURCE_EXISTS`, 422 `INVALID_REQUEST`·`MARKETPLACE_INVALID`, 404 `GITHUB_NOT_FOUND`, 429·503·502

### `DELETE /api/skill-sources/{id}`
- 204(이미 설치한 스킬은 그대로) · 404 `SOURCE_NOT_FOUND`

### `POST /api/skill-sources/{id}/refresh`
- 목록 새로 읽기(사용자가 누를 때만). 200: `Source` · 오류는 등록과 같다(+404 `SOURCE_NOT_FOUND`)

### `GET /api/skill-sources/{id}/skills`
마지막으로 읽은 목록(GitHub를 부르지 않는다).
- 200:
```json
{
  "source": Source,
  "plugins": [
    { "name": "design-kit", "description": "...", "supported": true, "reason": null,
      "repo": "octo/market", "commitSha": "<40자>", "skillCount": 1 },
    { "name": "danger", "description": "", "supported": false, "reason": "COMMAND",
      "repo": null, "commitSha": null, "skillCount": 0 }
  ],
  "skills": [
    { "plugin": "design-kit", "name": "review", "repo": "octo/market",
      "path": "plugins/design-kit/skills/review/SKILL.md", "commitSha": "<40자>", "installedSkillId": null }
  ]
}
```
- 지원하는 플러그인 `source`: 상대 경로(`./...`, `metadata.pluginRoot` 기준, 같은 레포), `github`(`repo`, 선택 `ref`·`sha`),
  `git-subdir`(`url`이 GitHub `owner/repo` 줄임말일 때만, `path`).
- `reason`(지원 안 함, 목록에만 보인다): `URL`(GitHub 밖 주소), `NPM`, `PIP`, `ARCHIVE`, `COMMAND`(명령 실행 소스, 절대 실행하지 않는다),
  `UNKNOWN`, `INVALID`(모양이 틀림·레포 밖 경로), `LIMIT`(다른 레포 10개 초과), `UNREACHABLE`(그 레포를 읽지 못함).
- 플러그인 안 스킬은 표준 배치 `<플러그인 폴더>/skills/<이름>/SKILL.md`만 찾는다. 미리 보기·설치는 `skills[]`의
  `repo`·`path`·`commitSha`(→ `ref`)로 2장 API를 쓰고, 설치 때 `sourceId`·`plugin`을 넣는다.

## 4. 설계 기본값

### `GET /api/design/settings`
- 200:
```json
{ "flowId": null, "runner": "claude", "model": "", "skills": [], "language": "auto",
  "docPath": "docs/agent/issue-{number}.md", "version": 0 }
```
- `version` 0 = 아직 저장한 적 없음. `flowId`가 `null`이면 화면은 예제 흐름 등 첫 번째 설계 흐름을 기본으로 고른다.
- `language`: `auto`·`ko`·`en`. `skills`: 새 설계에 미리 체크할 스킬 id(최대 8개, 내장은 넣지 않아도 늘 들어간다).

### `PUT /api/design/settings`
- 요청: GET 모양 그대로(`version` = 불러온 버전).
- `docPath`: `{date}`(UTC `YYYY-MM-DD`)·`{number}`(이슈 번호)만 쓸 수 있는 레포 안 상대 경로 틀. 글자 `A-Za-z0-9._/{}-`, 200자,
  `/`로 시작·`..`·`.`·빈 조각·숨김 폴더 금지, `.md`로 끝나야 함. `model`: `^[A-Za-z0-9._\[\]-]{0,64}$`.
- 200: 저장한 값(`version` + 1)
- 오류: 409 `VERSION_CONFLICT`(`currentVersion`), 422 `INVALID_REQUEST`(`fields`, 없는 흐름이면 `["flowId"]`)

## 5. 새 설계·설계 기록

### `POST /api/design/runs`
- 요청:
```json
{
  "flowId": "0f3c...",               // 생략하면 기본값의 flowId
  "repo": "octo/hello", "issue": 12,  // trigger.manual 실행 입력과 같은 검사
  "design": { "runner": "claude", "model": "", "skills": ["3f2a...", "7b9e..."], "language": "ko", "extraInstructions": "..." }
}
```
  - `design`의 칸은 모두 선택: 빠진 `runner`·`model`·`skills`·`language`는 기본값, `extraInstructions`는 흐름 노드의 값.
  - `skills`는 순서대로 붙는다(최대 8개, 중복 금지). 내장 "기본 설계" id가 들어 있어도 무시한다(늘 맨 앞에 들어간다).
- 서버가 하는 일: 흐름 사본에서 `ai.design`(정확히 하나) 속성을 위 값으로 바꾸고 `typeVersion` 2로, `github.pr` 노드마다
  `docPath`를 기본값으로 넣고 `typeVersion` 2로 → 흐름 검증 → 실행 입력 검사 → 스킬 사본 고정(`run_skills`) → 실행 시작. 흐름 원본은 바뀌지 않는다.
- 201: P0 `RunDetail`(그 뒤로는 P0 실행 화면·SSE를 그대로 쓴다)
- 오류: 404 `FLOW_NOT_FOUND`, 422 `DESIGN_FLOW_INVALID`, 422 `INVALID_REQUEST`(`fields`: `design.model`, `design.skills.0` 등),
  422 `FLOW_INVALID`(`issues`), 422 `INVALID_RUN_INPUTS`(`fields`), 422 `SKILL_UNAVAILABLE`(`nodeId`·`index`·`reason`), 422 `SKILL_TOO_LARGE`(`rule: "RUN_SIZE"`)

### `GET /api/design/runs?limit=50`
`ai.design` 단계가 있는 실행(만든 시각 최근 순, `limit` 1~200).
- 200:
```json
{
  "runs": [
    {
      "...RunSummary 칸": "P0 4.1과 같다(id, flowId, flowName, flowVersion, status, inputs, cancelRequested, createdAt, startedAt, finishedAt)",
      "designTitle": "덧셈 함수 문서화",       // 설계 단계 출력 spec.title, 아직 없으면 null
      "prUrl": "https://github.com/octo/hello/pull/7",   // 설정한 GitHub 호스트 주소일 때만, 아니면 null
      "design": { "flowId": "0f3c...", "runner": "claude", "model": "", "skills": ["7b9e...", "3f2a..."],
                  "language": "ko", "extraInstructions": "..." },   // "같은 설정으로 다시"에 쓰는 실행 사본의 값
      "skills": [ { "id": "7b9e...", "name": "doc-style", "contentHash": "<64자>", "available": true } ]
    }
  ]
}
```
- `skills`는 그 실행에 고정한 사본(순서대로). `available: false`면 지금은 지워졌거나 꺼졌거나 설계 단계가 아니다
  → "같은 설정으로 다시"에서 빼고 "빠졌다"고 알린다. 옛 버전(typeVersion 1) 실행은 `design.skills: []`, `language: "auto"`.
- `designTitle`·`skills[].name`은 신뢰하지 않는 글(텍스트로만).

## 6. 노드 종류 변경(P0 계약 2장에 더함)

- `GET /api/node-types`의 노드마다 칸 둘이 더 붙는다: `"skillStage": "design" | "implement" | "test" | null`(스킬 칸이 있는 노드),
  `"deprecated": true | false`(옛 버전: 지난 흐름·실행을 그리려고 남김, **팔레트에는 보이지 않게**).
- `ai.design`: `typeVersion` 2(새 노드) — 속성 `runner`, `model`, `skills`, `language`, `extraInstructions`. 1은 `deprecated`(속성에 `skills`·`language` 없음, 실행은 `skills: []`·`language: "auto"`로).
- `github.pr`: `typeVersion` 2 — 속성 `branchPrefix`, `draft`, `docPath`(4장 규칙, 기본 `docs/agent/issue-{number}.md`). 1은 `deprecated`(기본 경로).
- 속성 스키마(P0 2.1)에 목록 칸 하나가 더해진다. 스킬 고르기만 쓴다:
```json
"skills": { "type": "array", "items": { "type": "string", "pattern": "^[0-9a-f]{32}$" }, "maxItems": 8, "default": [],
            "title": "스킬", "description": "...", "x-widget": "skill-picker", "x-skill-stage": "design" }
```
  화면은 `GET /api/skills?stage=<x-skill-stage>`의 켜진 스킬로 다중 선택·순서 바꾸기 칸을 그린다(내장은 늘 맨 앞, 뺄 수 없게 표시만).
- 단계 로그: 스킬을 붙이면 `worker` 로그 한 줄 `추가 스킬 N개를 붙입니다: <이름>(<해시 12자>), ...`(내용은 남기지 않는다).

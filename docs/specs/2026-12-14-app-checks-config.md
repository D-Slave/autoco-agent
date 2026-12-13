# 앱에 저장하는 검사 설정 (2026-12-14)

> 계기: 예제 흐름 v2를 등록한 레포에 돌렸더니 설계·승인·구현·리뷰를 다 지나 검사 단계에서 `CHECKS_NOT_CONFIGURED`로 멈췄다.
> 레포에 `.autoco-agent.yml`을 커밋해야만 검사가 돌던 것을, 앱에서 정할 수 있게 한다(사용자 결정 2026-12-14, 안 C).

## 1. 규칙

- 형식은 `.autoco-agent.yml`과 같다(`nodes/checks_config.parse_config`). 저장할 때 검사하고, 틀리면 400 `CHECKS_CONFIG_INVALID`와 이유(`detail`)를 돌려주고 쓰지 않는다.
- 저장 위치: `<데이터 폴더>/checks/<owner>/<name>.yml`(소문자, 폴더 0700·파일 0600, 임시 파일에 쓰고 바꿔 넣음). 레포 이름은 `valid_repo`로 검사해 경로를 벗어나지 않는다.
- 우선순위(검사 실행 노드): **기본 브랜치 커밋(`baseSha`)의 레포 파일 → 앱 설정 → 없음(`CHECKS_NOT_CONFIGURED`)**. 어느 것을 썼는지 단계 로그에 남긴다.
- 안전: 앱 설정은 실행 작업 폴더 밖이라 샌드박스 안의 구현·검사가 바꿀 수 없다. 검사 노드는 단계마다 파일을 다시 읽는다(실행 중 사람이 고치면 다음 검사부터 반영).
- 레포 점검(`repo_check`)의 `checksConfig` 줄: 레포 파일이 **없을 때만** 앱 설정을 본다. 통과면 `앱에 저장한 설정: setup N개, checks M개`, `setup`의 `network` 호스트도 점검 결과에 넣는다.
- 레포를 목록에서 지워도 앱 설정은 지우지 않는다(다시 등록하면 그대로).

## 2. API

| | |
|---|---|
| `GET /api/repos/{id}/checks-config` | `{repo, file, text, suggestion}`. `text`가 없을 때만 `suggestion`(기본 브랜치 `package.json` 스크립트 `lint·typecheck·type-check·tsc·test·build`와 잠금 파일로 만든 초안, 못 만들면 null) |
| `PUT /api/repos/{id}/checks-config` `{text}` | 형식 검사 후 저장. `{repo, text, summary}` |
| `DELETE /api/repos/{id}/checks-config` | 204 |
| `GET /api/repos` 등 레포 칸 | `appChecks: bool` |

## 3. 화면

- 레포 관리 표의 행마다 **검사 설정** 단추 → 창(YAML 입력, 저장·지우기, 서버 이유 표시). 저장하면 그 레포를 다시 점검한다. 앱 설정이 있으면 "앱 검사 설정" 표시.
  `/repos/manage/?checks=<id>`로 바로 연다.
- 이슈 상세: 마지막 점검이 `CHECKS_NOT_CONFIGURED`이고 앱 설정도 없으면 "검사 실행이 있는 흐름은 검사 단계에서 멈춥니다 → 검사 설정 정하기" 경고.

## 4. 하지 않은 것

- 실행 시작 전에 서버가 막기(흐름에 검사 노드가 있고 설정이 없으면 거부)는 GitHub 읽기가 실행 시작마다 늘어 이번에는 화면 경고로만 한다.

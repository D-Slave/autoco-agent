# 레포별 이슈 보드 (2026-12-14)

## 1. 문제

일의 단위는 "레포의 이슈"인데, 앱은 흐름 중심이었다. 실행하려면 흐름 목록에서 레포·이슈 번호를 직접 넣어야 했고,
어느 이슈가 어디까지 진행됐는지(설계 중인지, 승인을 기다리는지, PR이 열렸는지) 한눈에 볼 곳이 없었다.

## 2. 결정

1. **자리**: 레포 탭 안. 레포 목록에서 레포를 누르면 `/repos/detail/?id=<레포 id>`의 이슈 보드.
2. **API** `GET /api/repos/{id}/issues?state=open|closed|all`(기본 open)
   - GitHub: `repos/{repo}/issues?state=…&per_page=100&sort=updated`를 gh로 읽는다(쓰지 않음). PR 항목은 뺀다.
     이슈마다 `number, title(300자), state, url(https만), labels(10개), author, comments, updatedAt`. 본문은 보내지 않는다.
   - 이 컴퓨터의 실행: 실행 입력의 `repo`가 그 레포인 실행(대소문자 무시, 최근 1,000개)을 이슈 번호별로 묶어 이슈마다 10개까지,
     `id, flowId, flowName, status, createdAt, finishedAt, pr`(단계 출력의 마지막 PR).
   - `truncated`: GitHub가 100개를 돌려주면 true. 오류는 다른 GitHub 읽기와 같은 코드(`REPO_NOT_FOUND`, `GITHUB_*`).
3. **진행 상태**(가장 최근 실행 기준): 없음 → 안 건드림, QUEUED·RUNNING → 진행 중, WAITING_HUMAN → 승인 대기,
   SUCCEEDED → 끝남, FAILED·CANCELLED·REJECTED → 멈춤. 상태 칩으로 거른다.
4. **바로 실행**: 이슈 행의 **실행** → 흐름 고르기(유효하고 라벨 트리거가 아닌 흐름, 그 이슈에 지난번 쓴 흐름이 위)
   → 기존 실행 창에 `repo`·`issue`를 채워 연다(실행 창의 `initialValues`, 입력 칸에 있는 이름만).
5. **새로 고침**: 진행 중 이슈가 있으면 15초마다(화면이 보일 때만). 그 밖에는 새로 고침 단추.

## 3. 범위 밖(다음 후보)

- GitHub에 쓰기(이슈 만들기·라벨 달기·닫기).
- 여러 레포를 한 화면에 모은 보드, 첫 화면으로 두기.
- 100개를 넘는 이슈 페이지 넘기기, 이슈 본문 미리 보기.

"""노드가 선언하는 권한. 엔진은 선언 밖의 일을 노드 문맥에 주지 않는다."""

from enum import StrEnum


class Permission(StrEnum):
    READ_REPO = "READ_REPO"
    WRITE_REPO = "WRITE_REPO"
    GITHUB_WRITE = "GITHUB_WRITE"
    MODEL = "MODEL"
    MERGE = "MERGE"

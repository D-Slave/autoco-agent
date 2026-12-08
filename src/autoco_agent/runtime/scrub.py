"""로그·화면에 넣기 전에 글을 가린다: 비밀값 모양·알려 준 값 → `[가림]`, 작업 폴더 → `.`, 홈 → `~`."""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path

MASK = "[가림]"
TEXT_LIMIT = 2 * 1024

# 그룹 1이 있으면 그 앞부분(이름·접두어)은 남기고 값만 가린다
_PATTERNS = [
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{10,}"),
    re.compile(r"sk-[A-Za-z0-9_\-]{20,}"),
    # AWS 액세스 키 id(장기·임시)
    re.compile(r"\b(?:AKIA|ASIA|ABIA|ACCA)[0-9A-Z]{16}\b"),
    # Slack 토큰(xoxb·xoxp·xoxa·xoxo·xoxs·xoxr·xoxe, 앱 수준 xapp)
    re.compile(r"\bxox[abposre]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\bxapp-[A-Za-z0-9-]{10,}"),
    # npm 토큰
    re.compile(r"\bnpm_[A-Za-z0-9]{36}\b"),
    # JWT 모양(header.payload.signature, 앞 두 조각은 base64url JSON)
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
    re.compile(r"(?i)(authorization:\s*(?:bearer|token|basic)\s+)[^\s\"']+"),
    # 헤더 이름 없이 쓴 `Bearer <토큰>`
    re.compile(r"(?i)(\bbearer\s+)[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"(?i)(x-access-token:)[^@\s]+"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
]


# 커밋·push 전 변경 검사(`find_secret_kinds`)에 쓰는 좁은 모양. 코드에 흔한 `Bearer <변수>` 같은 모양은 빼고,
# 실제 발급 토큰의 접두어·길이가 분명한 것만 둔다(틀린 경보가 나면 구현이 실패하므로)
SECRET_KINDS: list[tuple[str, re.Pattern[str]]] = [
    ("GitHub 토큰", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}")),
    ("GitHub 토큰", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{50,}")),
    ("Anthropic 키", re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{40,}")),
    ("AWS 액세스 키", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("Slack 토큰", re.compile(r"\bxox[abposr]-[0-9]{6,}-[A-Za-z0-9-]{10,}")),
    ("npm 토큰", re.compile(r"\bnpm_[A-Za-z0-9]{36}\b")),
    ("개인 키", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |ENCRYPTED )?PRIVATE KEY-----")),
]


def find_secret_kinds(text: str, known: Iterable[str] = ()) -> list[str]:
    """글에 든 비밀값의 종류(값은 돌려주지 않는다). `known`은 이 실행이 아는 실제 비밀값(gh 토큰 등)."""
    kinds = ["이 실행의 비밀값" for value in known if len(value) >= 8 and value in text][:1]
    kinds += [name for name, pattern in SECRET_KINDS if pattern.search(text)]
    return sorted(set(kinds))


def utf8_head(text: str, limit: int) -> tuple[str, bool]:
    raw = text.encode("utf-8")
    if len(raw) <= limit:
        return text, False
    return raw[:limit].decode("utf-8", "ignore"), True


class Scrubber:
    def __init__(
        self, work_dir: Path | None = None, secrets: Iterable[str] = (), home: Path | None = None
    ) -> None:
        self._secrets = sorted({s for s in secrets if len(s) >= 8}, key=len, reverse=True)
        self._roots: list[tuple[str, str]] = []
        if work_dir is not None:
            self._add_root(work_dir, ".")
        self._add_root(home or Path.home(), "~")

    def _add_root(self, path: Path, replacement: str) -> None:
        for variant in {str(path), str(path.resolve()) if path.exists() else str(path)}:
            if variant and variant != "/":
                self._roots.append((variant.rstrip("/"), replacement))
        self._roots.sort(key=lambda item: len(item[0]), reverse=True)

    @property
    def secrets(self) -> tuple[str, ...]:
        return tuple(self._secrets)

    def add_secret(self, value: str) -> None:
        if len(value) >= 8 and value not in self._secrets:
            self._secrets.append(value)
            self._secrets.sort(key=len, reverse=True)

    def clean(self, text: str) -> str:
        for secret in self._secrets:
            text = text.replace(secret, MASK)
        for pattern in _PATTERNS:
            text = pattern.sub(lambda m: (m.group(1) if m.groups() else "") + MASK, text)
        for root, replacement in self._roots:
            text = text.replace(root + "/", replacement + "/").replace(root, replacement)
        return text

    def head(self, text: str, limit: int = TEXT_LIMIT) -> str:
        cleaned, truncated = utf8_head(self.clean(text), limit)
        return cleaned + "…" if truncated else cleaned

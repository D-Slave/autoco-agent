"""로그·화면에 넣기 전에 글을 가린다: 비밀값 모양·알려 준 값 → `[가림]`, 작업 폴더 → `.`, 홈 → `~`."""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path

MASK = "[가림]"
TEXT_LIMIT = 2 * 1024

_PATTERNS = [
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{10,}"),
    re.compile(r"sk-[A-Za-z0-9_\-]{20,}"),
    re.compile(r"(?i)(authorization:\s*(?:bearer|token|basic)\s+)[^\s\"']+"),
    re.compile(r"(?i)(x-access-token:)[^@\s]+"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
]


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

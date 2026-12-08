"""보내는 길(P2 설계 3.3·3.4). 둘 다 실패해도 실행에는 영향이 없다(부르는 쪽이 오류를 기록만 한다).

- 데스크톱: macOS `osascript`, Linux `notify-send`. 글은 인자로만 넘긴다(셸·AppleScript에 끼워 넣지 않는다).
- Slack: 들어오는 웹훅 주소에 `{"text": …}` POST. 리다이렉트는 따라가지 않는다. 주소는 오류 글에 넣지 않는다.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from autoco_agent.runtime.notify.envfile import SLACK_ENV, valid_slack_url
from autoco_agent.runtime.notify.message import Message

SEND_TIMEOUT = 10.0
DETAIL_LIMIT = 200
APPLESCRIPT = ("on run argv", "display notification (item 2 of argv) with title (item 1 of argv)", "end run")


class NotifyError(Exception):
    """보내기 실패. `detail`은 비밀값·주소가 없는 짧은 글."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail[:DETAIL_LIMIT]


@dataclass(frozen=True)
class DesktopTool:
    name: str
    path: str


def desktop_tool_name(platform: str | None = None) -> str | None:
    current = platform or sys.platform
    if current == "darwin":
        return "osascript"
    if current.startswith("linux"):
        return "notify-send"
    return None


def find_desktop_tool(search_path: str, platform: str | None = None) -> DesktopTool | None:
    name = desktop_tool_name(platform)
    if name is None:
        return None
    found = shutil.which(name, path=search_path)
    return DesktopTool(name, found) if found else None


def desktop_hint(platform: str | None = None) -> str:
    name = desktop_tool_name(platform)
    if name == "notify-send":
        return "notify-send가 없습니다. 배포판의 libnotify 꾸러미(예: libnotify-bin)를 설치하세요"
    if name == "osascript":
        return "osascript를 찾을 수 없습니다"
    return "이 OS에서는 데스크톱 알림을 보낼 수 없습니다"


def desktop_argv(tool: DesktopTool, message: Message) -> list[str]:
    if tool.name == "osascript":
        script = [part for line in APPLESCRIPT for part in ("-e", line)]
        # 제목이 늘 `autoco-agent`로 시작하므로 osascript가 옵션으로 읽지 않는다
        return [tool.path, *script, message.title, message.body]
    return [tool.path, "--app-name=autoco-agent", "--", message.title, message.body]


def _child_env(search_path: str) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key != SLACK_ENV}
    env["PATH"] = search_path
    return env


async def send_desktop(tool: DesktopTool, message: Message, search_path: str) -> None:
    try:
        process = await asyncio.create_subprocess_exec(
            *desktop_argv(tool, message),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
            env=_child_env(search_path),
        )
    except OSError as exc:
        raise NotifyError(f"{tool.name}를 실행하지 못했습니다({type(exc).__name__})") from None
    try:
        _, stderr = await asyncio.wait_for(process.communicate(), SEND_TIMEOUT)
    except TimeoutError:
        process.kill()
        await process.wait()
        raise NotifyError(f"{tool.name}가 {int(SEND_TIMEOUT)}초 안에 끝나지 않았습니다") from None
    if process.returncode != 0:
        text = stderr.decode("utf-8", "replace").strip().splitlines()
        raise NotifyError(f"{tool.name} 종료 코드 {process.returncode}" + (f": {text[-1]}" if text else ""))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def _post(url: str, payload: bytes) -> int:
    opener = urllib.request.build_opener(_NoRedirect)
    request = urllib.request.Request(  # noqa: S310 - https://hooks.slack.com/services/ 만 (valid_slack_url)
        url, data=payload, method="POST", headers={"Content-Type": "application/json; charset=utf-8"}
    )
    try:
        with opener.open(request, timeout=SEND_TIMEOUT) as response:
            return int(response.status)
    except urllib.error.HTTPError as exc:
        return int(exc.code)


async def send_slack(url: str, message: Message) -> None:
    if not valid_slack_url(url):
        raise NotifyError("Slack 웹훅 주소가 https://hooks.slack.com/services/ 로 시작하지 않습니다")
    payload = json.dumps({"text": message.slack}, ensure_ascii=False).encode()
    try:
        status = await asyncio.to_thread(_post, url, payload)
    except (OSError, ValueError) as exc:
        # URLError의 글에는 주소가 들어갈 수 있어 종류만 남긴다
        raise NotifyError(f"Slack에 연결하지 못했습니다({type(exc).__name__})") from None
    if not 200 <= status < 300:
        raise NotifyError(f"Slack 응답 HTTP {status}")

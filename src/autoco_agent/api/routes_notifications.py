"""알림 설정·시험 보내기(P2 API 2장). Slack 주소는 어떤 응답에도 넣지 않고, 이 API로 넣지도 않는다."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict

from autoco_agent.api.deps import Services, services_of
from autoco_agent.api.errors import ApiError
from autoco_agent.runtime.notify import channels
from autoco_agent.runtime.notify.envfile import env_file_path, slack_config
from autoco_agent.runtime.notify.message import test_message
from autoco_agent.runtime.notify.notifier import (
    SlackNotConfigured,
    last_failure,
    load_preferences,
    record_failure,
    save_preferences,
)

router = APIRouter()


class EventFlags(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    waitingHuman: bool | None = None
    failed: bool | None = None
    succeeded: bool | None = None
    rejectedOrCancelled: bool | None = None
    labelTriggered: bool | None = None
    budgetExceeded: bool | None = None
    budgetWarning: bool | None = None


class ChannelFlag(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    enabled: bool


class ChannelFlags(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    desktop: ChannelFlag | None = None
    slack: ChannelFlag | None = None


class SettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    events: EventFlags | None = None
    channels: ChannelFlags | None = None


class TestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    channel: Literal["desktop", "slack"]


def _home_short(path: Path) -> str:
    home = Path.home()
    try:
        return "~/" + str(path.relative_to(home))
    except ValueError:
        return str(path)


def settings_json(services: Services) -> dict[str, Any]:
    prefs = load_preferences(services.db)
    tool = channels.find_desktop_tool(services.settings.child_path)
    slack = slack_config(services.settings.data_dir)
    return {
        "events": prefs["events"],
        "channels": {
            "desktop": {
                "enabled": prefs["channels"]["desktop"],
                "available": tool is not None,
                "tool": tool.name if tool else channels.desktop_tool_name(),
                "hint": None if tool else channels.desktop_hint(),
            },
            "slack": {
                "enabled": prefs["channels"]["slack"],
                "configured": slack.url is not None,
                "source": slack.source,
                "suffix": slack.suffix,
                "problem": None if slack.problem == "missing" else slack.problem,
                "envFile": _home_short(env_file_path(services.settings.data_dir)),
            },
        },
        "lastFailure": last_failure(services.db),
    }


@router.get("/api/notifications/settings")
async def get_settings(request: Request) -> dict[str, Any]:
    return settings_json(services_of(request))


@router.put("/api/notifications/settings")
async def put_settings(body: SettingsUpdate, request: Request) -> dict[str, Any]:
    services = services_of(request)
    events = body.events.model_dump(exclude_none=True) if body.events else {}
    flags: dict[str, bool] = {}
    if body.channels:
        for name in ("desktop", "slack"):
            flag = getattr(body.channels, name)
            if flag is not None:
                flags[name] = flag.enabled
    save_preferences(services.db, events, flags)
    return settings_json(services)


@router.post("/api/notifications/test", status_code=204)
async def send_test(body: TestRequest, request: Request) -> Response:
    services = services_of(request)
    if services.notifier is None:
        raise ApiError(502, "NOTIFY_FAILED", channel=body.channel, detail="알림기가 없습니다")
    try:
        await services.notifier.send(body.channel, test_message())
    except SlackNotConfigured as missing:
        raise ApiError(409, "SLACK_NOT_CONFIGURED", reason=missing.reason) from None
    except channels.NotifyError as error:
        record_failure(services.db, body.channel, error.detail)
        raise ApiError(502, "NOTIFY_FAILED", channel=body.channel, detail=error.detail) from None
    return Response(status_code=204)

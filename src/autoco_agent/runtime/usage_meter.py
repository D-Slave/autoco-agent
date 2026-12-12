"""단계 사용량 미터(설계 P5 3.1). 모델을 부르는 동안 흐름에서 토큰을 세어, 단계가 어떻게 끝나든 쓴 만큼 남긴다.

- 모델 호출 하나가 `ModelCall`이다. Claude는 assistant 메시지 id별 마지막 usage를, Codex는 턴마다 usage를 더한다.
  끝 합계(Claude `result`, Codex 마지막 합)가 오면 `finish`로 그 값으로 바꾼다.
- 끝나지 않은 호출(시간 초과·취소·재시작)이 있으면 합계에 `partial: true`. 그때 비용은 모를 수 있다.
- 바뀌면 `interval`초에 한 번 `on_flush`로 단계 행에 적는다(서버가 갑자기 멈춰도 남게).
- `carried`: 서버 재시작으로 처음부터 다시 도는 단계가 끊긴 시도에서 쓴 값(그 위에 더한다).

단계 `usage`의 토큰 칸 뜻(Claude와 같게): `inputTokens`는 캐시 아닌 입력, `cacheReadInputTokens`·`cacheCreationInputTokens`는
캐시 읽기·쓰기, `outputTokens`는 출력.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

TOKEN_KEYS = ("inputTokens", "outputTokens", "cacheReadInputTokens", "cacheCreationInputTokens")
FLUSH_SECONDS = 5.0

UsageSink = Callable[[dict[str, Any]], None]


def _int(value: Any) -> int:
    return int(value) if isinstance(value, int | float) and not isinstance(value, bool) else 0


def claude_tokens(raw: Any) -> dict[str, int]:
    """Claude API usage(snake_case) → 단계 usage 토큰 칸."""
    usage = raw if isinstance(raw, dict) else {}
    return {
        "inputTokens": _int(usage.get("input_tokens")),
        "outputTokens": _int(usage.get("output_tokens")),
        "cacheReadInputTokens": _int(usage.get("cache_read_input_tokens")),
        "cacheCreationInputTokens": _int(usage.get("cache_creation_input_tokens")),
    }


def codex_tokens(raw: Any) -> dict[str, int]:
    """Codex `turn.completed` usage → 단계 usage 토큰 칸. Codex의 `input_tokens`는 캐시 읽기를 포함하므로 뺀다
    (codex-rs `TokenUsage::non_cached_input`). 캐시 쓰기는 입력 안에 있어 따로 적지 않는다."""
    usage = raw if isinstance(raw, dict) else {}
    cached = max(0, _int(usage.get("cached_input_tokens")))
    return {
        "inputTokens": max(0, _int(usage.get("input_tokens")) - cached),
        "outputTokens": _int(usage.get("output_tokens")),
        "cacheReadInputTokens": cached,
        "cacheCreationInputTokens": 0,
    }


class ModelCall:
    def __init__(self, meter: UsageMeter, runner: str, model: str) -> None:
        self._meter = meter
        self.runner = runner
        self.model = model or None
        self._messages: dict[str, dict[str, int]] = {}
        self._turns: dict[str, int] = dict.fromkeys(TOKEN_KEYS, 0)
        self._turn_count = 0
        self.final: dict[str, Any] | None = None

    def message(self, message_id: str, tokens: dict[str, int]) -> None:
        """Claude assistant 메시지의 usage(같은 id가 블록마다 다시 오므로 마지막 값만)."""
        if self.final is None:
            self._messages[message_id] = tokens
            self._meter.changed()

    def turn(self, tokens: dict[str, int]) -> None:
        """Codex 턴 하나의 usage(턴마다 더한다)."""
        if self.final is None:
            for key in TOKEN_KEYS:
                self._turns[key] += tokens.get(key, 0)
            self._turn_count += 1
            self._meter.changed()

    def finish(self, usage: dict[str, Any]) -> None:
        """끝 합계로 바꾼다(이후 흐름 값은 무시)."""
        self.final = usage
        self._meter.changed()

    def usage(self) -> dict[str, Any]:
        if self.final is not None:
            return {**self.final, "runner": self.runner, "model": self.model}
        totals = dict(self._turns)
        for tokens in self._messages.values():
            for key in TOKEN_KEYS:
                totals[key] += tokens.get(key, 0)
        return {
            **totals,
            "costUsd": None,
            "durationMs": 0,
            "numTurns": self._turn_count or len(self._messages),
            "runner": self.runner,
            "model": self.model,
            "partial": True,
        }


class UsageMeter:
    def __init__(
        self,
        carried: dict[str, Any] | None = None,
        on_flush: UsageSink | None = None,
        clock: Callable[[], float] = time.monotonic,
        interval: float = FLUSH_SECONDS,
    ) -> None:
        self.carried = carried if isinstance(carried, dict) else None
        self.on_flush = on_flush
        self._clock = clock
        self._interval = interval
        self._last_flush: float | None = None
        self._calls: list[ModelCall] = []

    def start(self, runner: str, model: str) -> ModelCall:
        call = ModelCall(self, runner, model)
        self._calls.append(call)
        return call

    def changed(self) -> None:
        if self.on_flush is None:
            return
        now = self._clock()
        if self._last_flush is not None and now - self._last_flush < self._interval:
            return
        snapshot = self.snapshot()
        if snapshot is not None:
            self._last_flush = now
            self.on_flush(snapshot)

    def snapshot(self) -> dict[str, Any] | None:
        """지금까지의 단계 사용량(모델을 부르지 않았고 이어받은 값도 없으면 None)."""
        parts = [call.usage() for call in self._calls]
        if self.carried is not None:
            parts.insert(0, self.carried)
        if not parts:
            return None
        if len(parts) == 1:
            return parts[0]
        return combine(parts)


def combine(parts: list[dict[str, Any]]) -> dict[str, Any]:
    """호출 여럿의 합. 비용은 모두 알 때만, 실행기·모델은 마지막 호출의 것."""
    total: dict[str, Any] = {key: sum(_int(p.get(key)) for p in parts) for key in TOKEN_KEYS}
    costs = [p.get("costUsd") for p in parts]
    known = [float(c) for c in costs if isinstance(c, int | float) and not isinstance(c, bool)]
    total["costUsd"] = round(sum(known), 6) if len(known) == len(costs) else None
    total["durationMs"] = sum(_int(p.get("durationMs")) for p in parts)
    total["numTurns"] = sum(_int(p.get("numTurns")) for p in parts)
    last = parts[-1]
    for key in ("runner", "model"):
        if key in last:
            total[key] = last[key]
    if any(p.get("partial") for p in parts):
        total["partial"] = True
    return total

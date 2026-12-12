"""단계 사용량 미터(설계 P5 3.1·3.2): 흐름에서 세기, 끝 합계로 바꾸기, 이어받기, 묶어 적기, Codex 캐시 빼기."""

from __future__ import annotations

from typing import Any

from autoco_agent.runtime.usage_meter import UsageMeter, claude_tokens, codex_tokens, combine


def tokens(i: int, o: int, read: int = 0, write: int = 0) -> dict[str, int]:
    return {
        "inputTokens": i,
        "outputTokens": o,
        "cacheReadInputTokens": read,
        "cacheCreationInputTokens": write,
    }


def test_no_model_call_means_no_usage() -> None:
    assert UsageMeter().snapshot() is None


def test_claude_messages_count_once_per_id_until_result() -> None:
    meter = UsageMeter()
    call = meter.start("claude", "opus")
    call.message("m1", claude_tokens({"input_tokens": 30, "output_tokens": 5}))
    call.message("m1", claude_tokens({"input_tokens": 30, "output_tokens": 12}))  # 같은 메시지의 다음 블록
    call.message("m2", claude_tokens({"input_tokens": 7, "output_tokens": 3, "cache_read_input_tokens": 9}))
    partial = meter.snapshot()
    assert partial is not None
    assert {k: partial[k] for k in ("inputTokens", "outputTokens", "cacheReadInputTokens")} == {
        "inputTokens": 37,
        "outputTokens": 15,
        "cacheReadInputTokens": 9,
    }
    assert (partial["partial"], partial["costUsd"], partial["runner"], partial["model"]) == (
        True,
        None,
        "claude",
        "opus",
    )

    final = {**tokens(40, 20), "costUsd": 0.02, "durationMs": 900, "numTurns": 2}
    call.finish(final)
    call.message("m3", tokens(999, 999))  # 끝난 뒤 값은 무시
    done = meter.snapshot()
    assert done == {**final, "runner": "claude", "model": "opus"}


def test_codex_input_excludes_cached_reads() -> None:
    assert codex_tokens({"input_tokens": 78913, "cached_input_tokens": 65280, "output_tokens": 10}) == tokens(
        13633, 10, 65280
    )
    assert codex_tokens({"input_tokens": 5, "cached_input_tokens": 9}) == tokens(0, 0, 9)
    meter = UsageMeter()
    call = meter.start("codex", "")
    call.turn(codex_tokens({"input_tokens": 10, "cached_input_tokens": 4, "output_tokens": 2}))
    call.turn(codex_tokens({"input_tokens": 6, "output_tokens": 1}))
    snapshot = meter.snapshot()
    assert snapshot is not None
    assert (snapshot["inputTokens"], snapshot["cacheReadInputTokens"], snapshot["numTurns"]) == (12, 4, 2)
    assert snapshot["model"] is None


def test_carried_usage_adds_to_the_new_attempt() -> None:
    carried = {**tokens(10, 5, 100), "costUsd": None, "numTurns": 1, "partial": True}
    meter = UsageMeter(carried)
    assert meter.snapshot() == carried
    call = meter.start("claude", "")
    call.finish({**tokens(20, 10), "costUsd": 0.5, "durationMs": 10, "numTurns": 2})
    total = meter.snapshot()
    assert total is not None
    assert (total["inputTokens"], total["outputTokens"], total["cacheReadInputTokens"]) == (30, 15, 100)
    # 끊긴 시도의 비용을 모르므로 합계 비용도 모른다. 일부만 센 값이 섞였으니 partial
    assert (total["costUsd"], total["partial"], total["numTurns"], total["runner"]) == (
        None,
        True,
        3,
        "claude",
    )


def test_combine_sums_costs_only_when_all_known() -> None:
    a: dict[str, Any] = {**tokens(1, 1), "costUsd": 0.1}
    b: dict[str, Any] = {**tokens(2, 2), "costUsd": 0.2}
    assert combine([a, b])["costUsd"] == 0.3
    assert "partial" not in combine([a, b])
    assert combine([a, {**tokens(1, 1), "costUsd": None}])["costUsd"] is None


def test_flushes_at_most_once_per_interval() -> None:
    now = [0.0]
    written: list[dict[str, Any]] = []
    meter = UsageMeter(on_flush=written.append, clock=lambda: now[0], interval=5)
    call = meter.start("codex", "")
    call.turn(tokens(1, 1))
    now[0] = 2
    call.turn(tokens(1, 1))
    assert [w["inputTokens"] for w in written] == [1]
    now[0] = 5
    call.turn(tokens(1, 1))
    assert [w["inputTokens"] for w in written] == [1, 3]
    assert all(w["partial"] for w in written)

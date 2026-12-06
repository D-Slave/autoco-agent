"""노드 구현(노드 하나 = 모듈 하나). `build_registry`가 모두 등록한다."""

from __future__ import annotations

from autoco_agent.core.registry import NodeRegistry


def build_registry() -> NodeRegistry:
    return NodeRegistry()

"""노드 구현(노드 하나 = 모듈 하나). `build_registry`가 모두 등록한다."""

from __future__ import annotations

from autoco_agent.core.registry import NodeRegistry
from autoco_agent.nodes import (
    ai_design,
    ai_implement,
    ai_review,
    check_run,
    github_clone,
    github_pr,
    human_approval,
    trigger_manual,
)

ALL = (trigger_manual, github_clone, ai_design, human_approval, ai_implement, ai_review, check_run, github_pr)


def build_registry() -> NodeRegistry:
    registry = NodeRegistry()
    for module in ALL:
        for definition in getattr(module, "DEFINITIONS", (module.DEFINITION,)):
            registry.register(definition)
    return registry

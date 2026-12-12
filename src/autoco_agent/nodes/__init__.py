"""노드 구현(노드 하나 = 모듈 하나). `build_registry`가 모두 등록한다."""

from __future__ import annotations

from autoco_agent.core.registry import NodeRegistry
from autoco_agent.nodes import (
    ai_design,
    ai_implement,
    ai_review,
    check_run,
    github_clone,
    github_merge,
    github_pr,
    github_pr_feedback,
    github_pr_v3,
    github_wait_ci,
    human_approval,
    runner_select,
    skill_attach,
    trigger_label,
    trigger_manual,
)

ALL = (
    trigger_manual,
    trigger_label,
    runner_select,
    skill_attach,
    github_clone,
    ai_design,
    human_approval,
    ai_implement,
    ai_review,
    check_run,
    github_pr,
    github_pr_v3,
    github_wait_ci,
    github_pr_feedback,
    github_merge,
)


def build_registry() -> NodeRegistry:
    registry = NodeRegistry()
    for module in ALL:
        for definition in getattr(module, "DEFINITIONS", (module.DEFINITION,)):
            registry.register(definition)
    return registry

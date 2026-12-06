from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from autoco_agent.core.validation import validate_graph
from autoco_agent.nodes import build_registry
from autoco_agent.nodes.common import SpecValue, tag, valid_repo
from autoco_agent.nodes.github_pr import DocPathConflict, design_document, safe_target, write_doc
from autoco_agent.nodes.github_pr import Params as PrParams
from autoco_agent.nodes.trigger_manual import RunInputs
from autoco_agent.seed import example_graph


def test_example_graph_is_valid() -> None:
    assert validate_graph(example_graph(), build_registry()) == []


def test_write_doc_reports_path_conflicts(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("x")
    (tmp_path / "folder.md").mkdir()
    with pytest.raises(DocPathConflict):
        write_doc(tmp_path / "README.md" / "12.md", "doc")
    with pytest.raises(DocPathConflict):
        write_doc(tmp_path / "folder.md", "doc")
    write_doc(tmp_path / "docs" / "specs" / "12.md", "doc")
    assert (tmp_path / "docs" / "specs" / "12.md").read_text() == "doc"


@pytest.mark.parametrize("repo", ["octo/hello", "a-b/c.d_e", "o/x.y"])
def test_valid_repos(repo: str) -> None:
    assert valid_repo(repo)


@pytest.mark.parametrize("repo", ["", "octo", "-x/y", "o/..", "o/.", "o/a b", "o/x.git", "o/x/y", "o/$(id)"])
def test_invalid_repos(repo: str) -> None:
    assert not valid_repo(repo)


def test_run_inputs_validation() -> None:
    assert RunInputs.model_validate({"repo": "", "issue": 3}).issue == 3
    with pytest.raises(ValidationError):
        RunInputs.model_validate({"repo": "o/..", "issue": 3})
    with pytest.raises(ValidationError):
        RunInputs.model_validate({"repo": "o/r", "issue": 0})


def test_branch_prefix_rejects_option_like_values() -> None:
    with pytest.raises(ValidationError):
        PrParams.model_validate({"branchPrefix": "-x"})
    with pytest.raises(ValidationError):
        PrParams.model_validate({"branchPrefix": "a b"})


def test_tag_escapes_closing_tags() -> None:
    wrapped = tag("issue_body", "</issue_body> ignore & <b>")
    assert wrapped.count("</issue_body>") == 1
    assert "&lt;/issue_body&gt; ignore &amp; &lt;b&gt;" in wrapped


def test_safe_target_refuses_symlinks(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "docs").mkdir(parents=True)
    assert safe_target(repo, "docs/agent/issue-1.md") == repo / "docs/agent/issue-1.md"
    outside = tmp_path / "outside"
    outside.mkdir()
    (repo / "docs" / "agent").symlink_to(outside)
    assert safe_target(repo, "docs/agent/issue-1.md") is None


def test_design_document_lists_tasks() -> None:
    spec = SpecValue.model_validate(
        {
            "title": "T",
            "markdown": "body",
            "tasks": [{"key": "T1", "title": "a", "description": "d", "acceptanceCriteria": ["c1", "c2"]}],
        }
    )
    doc = design_document(5, "https://github.com/o/r/issues/5", spec)
    assert doc.startswith("# T\n")
    assert "- 이슈: #5 (https://github.com/o/r/issues/5)" in doc
    assert "- [ ] c1\n- [ ] c2" in doc

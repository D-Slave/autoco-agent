"""내 컴퓨터의 레포 폴더 읽기(설계 P4 4.2·4.3, 위협 7장): git을 돌리지 않고 파일로만 읽는다."""

from __future__ import annotations

from pathlib import Path

import pytest

from autoco_agent.runtime.local_repo import (
    MAX_FOLDERS,
    LocalRepoError,
    allowed_folder,
    current_branch,
    inspect_folder,
    list_folders,
    local_config_check,
    origin_url,
    repo_from_url,
)

GITHUB = "https://github.com"
CONFIG = "version: 1\nchecks:\n  - name: test\n    run: npm test\n"


def make_repo(
    folder: Path, url: str | None = "git@github.com:octo/hello.git", head: str = "ref: refs/heads/main\n"
) -> Path:
    git = folder / ".git"
    git.mkdir(parents=True)
    lines = ["[core]", "\tbare = false"]
    if url is not None:
        lines += ['[remote "origin"]', f"\turl = {url}", "\tfetch = +refs/heads/*:refs/remotes/origin/*"]
    (git / "config").write_text("\n".join(lines) + "\n")
    (git / "HEAD").write_text(head)
    return folder


@pytest.fixture
def home(tmp_path: Path) -> Path:
    folder = tmp_path / "home"
    folder.mkdir()
    return folder.resolve()


@pytest.fixture
def data_dir(home: Path) -> Path:
    folder = home / ".autoco-agent"
    folder.mkdir()
    return folder


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://github.com/octo/hello.git", "octo/hello"),
        ("https://github.com/octo/hello", "octo/hello"),
        ("https://GitHub.com/octo/hello/", "octo/hello"),
        ("https://x-access-token@github.com/octo/hello.git", "octo/hello"),
        ("git@github.com:octo/hello.git", "octo/hello"),
        ("ssh://git@github.com/octo/hello.git", "octo/hello"),
        ("ssh://git@github.com:22/octo/hello", "octo/hello"),
        ("https://gitlab.com/octo/hello.git", None),
        ("git@gitlab.com:octo/hello.git", None),
        ("https://github.com/octo/hello/tree/main", None),
        ("https://github.com/octo", None),
        ("http://github.com/octo/hello.git", None),
        ("https://github.com.evil.example/octo/hello", None),
        ("file:///srv/octo/hello.git", None),
        ("/srv/octo/hello.git", None),
    ],
)
def test_repo_from_origin_url(url: str, expected: str | None) -> None:
    assert repo_from_url(url, GITHUB) == expected


def test_repo_from_url_with_enterprise_and_file_hosts() -> None:
    assert repo_from_url("git@ghe.example:team/app.git", "https://ghe.example") == "team/app"
    assert repo_from_url("https://github.com/octo/hello", "https://ghe.example") is None
    assert repo_from_url("file:///tmp/remotes/octo/hello.git", "file:///tmp/remotes") == "octo/hello"
    assert repo_from_url("file:///tmp/other/octo/hello.git", "file:///tmp/remotes") is None


def test_origin_url_reads_only_the_origin_section() -> None:
    config = "\n".join(
        [
            "# comment",
            '[remote "upstream"]',
            "  url = https://github.com/up/stream.git",
            '[remote "origin"]  ; trailing comment',
            '  URL = "git@github.com:octo/hello.git" # note',
            "  url = https://github.com/second/one.git",
            '[branch "main"]',
            "  remote = origin",
        ]
    )
    assert origin_url(config) == "git@github.com:octo/hello.git"
    assert origin_url('[remote "Origin"]\n url = x\n') is None  # 하위 이름은 대소문자를 가린다
    assert origin_url("[core]\n bare = false\n") is None


def test_current_branch() -> None:
    assert current_branch("ref: refs/heads/feat/x\n") == "feat/x"
    assert current_branch("0123456789abcdef0123456789abcdef01234567\n") is None


def test_inspect_folder_reads_files_only(home: Path, data_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = make_repo(home / "work" / "hello", head="ref: refs/heads/feature\n")
    found = inspect_folder(str(folder), home, data_dir, GITHUB)
    assert (found.path, found.repo, found.branch) == (folder, "octo/hello", "feature")
    # ~ 풀기, 끝의 / 허용
    monkeypatch.setenv("HOME", str(home))
    assert inspect_folder("~/work/hello/", home, data_dir, GITHUB).path == folder


def test_inspect_worktree_follows_gitdir_and_commondir(home: Path, data_dir: Path) -> None:
    main = make_repo(home / "main")
    worktree_git = main / ".git" / "worktrees" / "wt"
    worktree_git.mkdir(parents=True)
    (worktree_git / "HEAD").write_text("ref: refs/heads/wt-branch\n")
    (worktree_git / "commondir").write_text("../..\n")
    wt = home / "wt"
    wt.mkdir()
    (wt / ".git").write_text(f"gitdir: {worktree_git}\n")
    found = inspect_folder(str(wt), home, data_dir, GITHUB)
    assert (found.repo, found.branch) == ("octo/hello", "wt-branch")


def test_inspect_errors(home: Path, data_dir: Path, tmp_path: Path) -> None:
    def code(path: str) -> str:
        with pytest.raises(LocalRepoError) as info:
            inspect_folder(path, home, data_dir, GITHUB)
        return info.value.code

    outside = make_repo(tmp_path / "outside")
    assert code(str(outside)) == "PATH_NOT_ALLOWED"  # 홈 밖
    assert code("work/hello") == "PATH_NOT_ALLOWED"  # 상대 경로
    assert code(str(home)) == "PATH_NOT_ALLOWED"  # 홈 자체
    assert code(str(home / "work" / ".." / ".." / "outside")) == "PATH_NOT_ALLOWED"
    make_repo(data_dir / "runs" / "x")
    assert code(str(data_dir / "runs" / "x")) == "PATH_NOT_ALLOWED"  # 데이터 폴더(작업 폴더)
    link = home / "link"
    link.symlink_to(outside)
    assert code(str(link)) == "PATH_NOT_ALLOWED"  # 링크로 홈 밖
    assert code(str(home / "nope")) == "PATH_NOT_FOUND"
    (home / "plain").mkdir()
    assert code(str(home / "plain")) == "NOT_GIT_REPO"
    assert code(str(make_repo(home / "no-origin", url=None))) == "NOT_GITHUB_REPO"
    assert code(str(make_repo(home / "gitlab", url="https://gitlab.com/o/r.git"))) == "NOT_GITHUB_REPO"
    # 설정 파일이 링크면 읽지 않는다
    linked = make_repo(home / "linked-config")
    (linked / ".git" / "config").unlink()
    (linked / ".git" / "config").symlink_to(outside / ".git" / "config")
    assert code(str(linked)) == "NOT_GIT_REPO"
    # worktree의 gitdir이 홈 밖이면 거부
    escape = home / "escape"
    escape.mkdir()
    (escape / ".git").write_text(f"gitdir: {outside / '.git'}\n")
    assert code(str(escape)) == "NOT_GIT_REPO"


def test_list_folders(home: Path, data_dir: Path, tmp_path: Path) -> None:
    make_repo(home / "Beta")
    (home / "alpha").mkdir()
    (home / ".hidden").mkdir()
    (home / "file.txt").write_text("x")
    (home / "out").symlink_to(tmp_path)
    listing = list_folders(None, home, data_dir)
    assert listing["path"] == str(home) and listing["parent"] is None and listing["home"] == str(home)
    assert [(f["name"], f["isRepo"]) for f in listing["folders"]] == [("alpha", False), ("Beta", True)]
    assert listing["truncated"] is False
    inner = list_folders(str(home / "Beta"), home, data_dir)
    assert (inner["parent"], inner["isRepo"], inner["folders"]) == (str(home), True, [])
    with pytest.raises(LocalRepoError):
        list_folders(str(tmp_path), home, data_dir)
    with pytest.raises(LocalRepoError):
        list_folders(str(data_dir), home, data_dir)


def test_list_folders_caps_entries(home: Path, data_dir: Path) -> None:
    many = home / "many"
    many.mkdir()
    for i in range(MAX_FOLDERS + 3):
        (many / f"d{i:04d}").mkdir()
    listing = list_folders(str(many), home, data_dir)
    assert len(listing["folders"]) == MAX_FOLDERS and listing["truncated"] is True


def test_allowed_folder_accepts_home_only_when_asked(home: Path, data_dir: Path) -> None:
    assert allowed_folder(str(home), home, data_dir, allow_home=True) == home
    with pytest.raises(LocalRepoError):
        allowed_folder(str(home), home, data_dir)


def test_local_config_check_states(home: Path, tmp_path: Path) -> None:
    folder = home / "repo"
    folder.mkdir()

    def state(remote: bytes | None) -> tuple[str, bool | None]:
        check = local_config_check(folder, remote)
        assert check["key"] == "localChecksConfig"
        return check["state"], check["passed"]

    assert state(CONFIG.encode()) == ("missing", None)
    (folder / ".autoco-agent.yml").write_text(CONFIG)
    assert state(CONFIG.encode()) == ("same", True)
    assert state(CONFIG.replace("\n", "\r\n").encode()) == ("same", True)
    assert state(b"version: 1\nchecks:\n  - name: lint\n    run: npm run lint\n") == ("differs", None)
    assert state(None) == ("localOnly", None)
    (folder / ".autoco-agent.yml").write_text("version: 1\nchecks: []\n")
    assert state(None) == ("invalid", False)
    (folder / ".autoco-agent.yml").unlink()
    target = tmp_path / "elsewhere.yml"
    target.write_text(CONFIG)
    (folder / ".autoco-agent.yml").symlink_to(target)
    assert state(CONFIG.encode()) == ("invalid", False)  # 링크는 읽지 않는다
    assert local_config_check(None, None)["state"] == "unreadable"

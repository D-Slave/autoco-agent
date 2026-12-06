from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from autoco_agent.api.static import static_router


def _client(root: Path) -> TestClient:
    app = FastAPI()
    app.include_router(static_router(root))
    return TestClient(app)


def test_serves_index_and_nested_pages(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("home")
    (tmp_path / "runs").mkdir()
    (tmp_path / "runs" / "index.html").write_text("runs")
    client = _client(tmp_path)
    assert client.get("/").text == "home"
    assert client.get("/runs/").text == "runs"


def test_missing_page_uses_404_html(tmp_path: Path) -> None:
    (tmp_path / "404.html").write_text("nope")
    response = _client(tmp_path).get("/missing")
    assert response.status_code == 404
    assert response.text == "nope"


def test_rejects_dotfiles_and_traversal(tmp_path: Path) -> None:
    root = tmp_path / "static"
    root.mkdir()
    (root / ".web-stamp").write_text("hash")
    (tmp_path / "secret.txt").write_text("secret")
    client = _client(root)
    assert client.get("/.web-stamp").status_code == 404
    assert "secret" not in client.get("/..%2Fsecret.txt").text


def test_not_built_message(tmp_path: Path) -> None:
    response = _client(tmp_path / "absent").get("/")
    assert response.status_code == 200
    assert "빌드되지 않았습니다" in response.text

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from autoco_agent.api.app import create_app
from autoco_agent.config import Settings
from autoco_agent.runtime.datadir import read_key

PORT = 7357
BASE_URL = f"http://127.0.0.1:{PORT}"
ORIGIN = BASE_URL


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(data_dir=tmp_path / "data", port=PORT, seed_example_flow=False)


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings), base_url=BASE_URL) as test_client:
        yield test_client


def login(client: TestClient, settings: Settings) -> str:
    key = read_key(settings)
    assert key
    response = client.post("/api/session", json={"key": key}, headers={"Origin": ORIGIN})
    assert response.status_code == 200, response.text
    token: str = response.json()["csrfToken"]
    client.headers.update({"Origin": ORIGIN, "X-CSRF-Token": token})
    return token


@pytest.fixture
def authed(client: TestClient, settings: Settings) -> TestClient:
    login(client, settings)
    return client

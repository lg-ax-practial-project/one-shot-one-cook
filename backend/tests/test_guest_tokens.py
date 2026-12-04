from concurrent.futures import ThreadPoolExecutor
from unittest.mock import MagicMock

from app.api import main
from app.core import config
from app.repositories.db import initialize, transaction
from fastapi.testclient import TestClient


def test_guest_token_lifecycle(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA", tmp_path)
    monkeypatch.setattr(config, "GUEST_DAILY_LIMIT", 0)
    initialize()
    redis = MagicMock()
    redis.pipeline.return_value.__enter__.return_value.execute.return_value = [1, True]
    monkeypatch.setattr(main, "redis", redis)
    client = TestClient(main.app)
    url = "/v1/guest-tokens"
    assert client.post(url).status_code == 403
    monkeypatch.setattr(config, "GUEST_DAILY_LIMIT", 2)
    with ThreadPoolExecutor(max_workers=3) as pool:
        responses = list(pool.map(lambda _: client.post(url), range(3)))
    assert sorted(r.status_code for r in responses) == [201, 201, 429]
    users = []
    for response in responses:
        if response.status_code == 201:
            assert response.headers["Cache-Control"] == "no-store"
            headers = {"Authorization": "Bearer " + response.json()["access_token"]}
            users.append(client.get("/v1/me", headers=headers).json()["user_id"])
    assert len(set(users)) == 2
    with transaction() as db:
        db.execute("UPDATE guest_tokens SET expires=0")
    assert client.get("/v1/me", headers=headers).status_code == 401
    assert client.post(url).status_code == 429

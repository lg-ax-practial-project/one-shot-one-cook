import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import MagicMock
from uuid import uuid4

import jwt
import pytest
from fastapi.testclient import TestClient
from google.auth.exceptions import TransportError

from app.api import main
from app.core import config
from app.repositories.db import Failure, initialize, query, transaction
from app.services import google_login


@pytest.fixture
def auth_api(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA", tmp_path)
    monkeypatch.setattr(config, "GOOGLE_CLIENT_ID", "test.apps.googleusercontent.com")
    monkeypatch.setattr(config, "APP_JWT_SECRET", "test-only-signing-key-with-at-least-32-bytes")
    initialize()
    redis = MagicMock()
    redis.pipeline.return_value.__enter__.return_value.execute.return_value = [1, True]
    monkeypatch.setattr(main, "redis", redis)
    with TestClient(main.app) as client:
        yield client


def sign_in(client, monkeypatch, subject="account-a"):
    response = client.post("/v1/auth/google/challenge")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert "HttpOnly" in response.headers["set-cookie"]
    nonce = response.json()["nonce"]
    monkeypatch.setattr(google_login, "verify_oauth2_token",
                        lambda *args: {"sub": subject, "nonce": nonce})
    response = client.post("/v1/auth/google", json={"credential": "test-id-token", "nonce": nonce})
    assert response.status_code == 200
    return response.json()["access_token"], nonce


def test_member_returns_to_own_consent_and_accounts_do_not_merge(auth_api, monkeypatch):
    token, nonce = sign_in(auth_api, monkeypatch)
    headers = {"Authorization": "Bearer " + token}
    first = auth_api.get("/v1/me", headers=headers)
    assert first.status_code == 200
    user = first.json()["user_id"]
    assert user.startswith("user_")
    assert auth_api.post("/v1/me/consents", headers={**headers, "Idempotency-Key": str(uuid4())},
                         json={"version": "v1", "items": {"privacy": True, "history_storage": True,
                                                            "test_photo_storage": False}}).status_code == 201
    assert auth_api.post("/v1/auth/google", json={"credential": "replay", "nonce": nonce}).status_code == 401
    returning, _ = sign_in(auth_api, monkeypatch)
    me = auth_api.get("/v1/me", headers={"Authorization": "Bearer " + returning}).json()
    assert me["user_id"] == user and me["consent"]["items"]["history_storage"]
    other, _ = sign_in(auth_api, monkeypatch, "account-b")
    other_me = auth_api.get("/v1/me", headers={"Authorization": "Bearer " + other}).json()
    assert other_me["user_id"] != user and other_me["consent"] is None
    with transaction(False) as db:
        rows = query(db, "SELECT * FROM social_accounts WHERE user_id=?", (user,)).fetchall()
    assert len(rows) == 1 and rows[0]["provider"] == "google"


def test_cookie_binding_nonce_expiry_and_provider_failure(auth_api, monkeypatch):
    nonce = auth_api.post("/v1/auth/google/challenge").json()["nonce"]
    body = {"credential": "invalid-token", "nonce": nonce}
    auth_api.cookies.clear()
    assert auth_api.post("/v1/auth/google", json=body).status_code == 401
    auth_api.cookies.set("google_login_nonce", nonce)
    monkeypatch.setattr(google_login, "verify_oauth2_token", lambda *args: {"sub": "a", "nonce": "wrong"})
    assert auth_api.post("/v1/auth/google", json=body).status_code == 401
    def unavailable(*args):
        raise TransportError("test-only provider outage")
    monkeypatch.setattr(google_login, "verify_oauth2_token", unavailable)
    assert auth_api.post("/v1/auth/google", json=body).status_code == 503
    with transaction() as db:
        query(db, "UPDATE records SET data=? WHERE kind='google_nonce'", ('{"expires":0}',))
    assert auth_api.post("/v1/auth/google", json=body).status_code == 401


def test_jwt_signature_audience_expiration_and_revocation(auth_api, monkeypatch):
    token, _ = sign_in(auth_api, monkeypatch)
    claims = jwt.decode(token, config.APP_JWT_SECRET, algorithms=["HS256"],
                        issuer=google_login.ISSUER, audience=google_login.AUDIENCE)
    assert google_login.resolve(token) == claims["sub"]
    assert google_login.resolve(token + "invalid") is None
    for updates in ({"exp": int(time.time()) - 10}, {"aud": "another-app"}, {"iss": "another-server"}):
        bad = jwt.encode({**claims, **updates}, config.APP_JWT_SECRET, algorithm="HS256")
        assert google_login.resolve(bad) is None
    with transaction() as db:
        query(db, "DELETE FROM records WHERE kind='member_session' AND owner=?", (claims["sub"],))
    assert google_login.resolve(token) is None


def test_concurrent_nonce_can_only_be_used_once(auth_api, monkeypatch):
    nonce = google_login.challenge()["nonce"]
    monkeypatch.setattr(google_login, "verify_oauth2_token", lambda *args: {"sub": "a", "nonce": nonce})
    def attempt(_):
        try:
            return google_login.login("test-only", nonce)["token_type"]
        except Failure as error:
            return error.status
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, range(2)))
    assert results.count("Bearer") == 1 and results.count(401) == 1


def test_login_disabled_and_throttled(auth_api, monkeypatch):
    monkeypatch.setattr(config, "APP_JWT_SECRET", "")
    assert auth_api.post("/v1/auth/google/challenge").status_code == 503
    main.redis.pipeline.return_value.__enter__.return_value.execute.return_value = [61, True]
    assert auth_api.post("/v1/auth/google/challenge").status_code == 429


def test_logout_revokes_only_the_presented_member_session(auth_api, monkeypatch):
    first, _ = sign_in(auth_api, monkeypatch)
    second, _ = sign_in(auth_api, monkeypatch)
    headers = {"Authorization": "Bearer " + first}
    assert auth_api.post("/v1/auth/logout", headers=headers).status_code == 204
    assert auth_api.get("/v1/me", headers=headers).status_code == 401
    assert auth_api.post("/v1/auth/logout", headers=headers).status_code == 204
    assert auth_api.get("/v1/me", headers={"Authorization": "Bearer " + second}).status_code == 200
    assert auth_api.post("/v1/auth/logout").status_code == 401
    assert auth_api.post(
        "/v1/auth/logout", headers={"Authorization": "Bearer not-a-member-token"},
    ).status_code == 401

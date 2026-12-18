from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import jwt
import pytest

from app.repositories.db import Failure
from app.services import google_code_login, google_login
from tests.test_google_login import auth_api  # noqa: F401


def test_google_code_popup_reuses_member_login_and_consumes_nonce(auth_api, monkeypatch):
    monkeypatch.setattr(google_code_login.config, "GOOGLE_CLIENT_SECRET", "test-only-secret")
    monkeypatch.setattr(google_code_login.config, "GOOGLE_REDIRECT_URI", "http://localhost:8183/v1/auth/google/callback")
    state, url = google_code_login.begin()
    params = parse_qs(urlsplit(url).query)
    assert params["nonce"] == [state] and params["prompt"] == ["select_account"]
    assert params["code_challenge_method"] == ["S256"]
    claims = {"sub": "test-code-member", "nonce": state, "name": "테스트 이름"}
    credential = jwt.encode(claims, "test-only-id-token-key-at-least-32-bytes", algorithm="HS256")
    post = Mock(return_value=Mock(json=lambda: {"id_token": credential}))
    monkeypatch.setattr(google_code_login.requests, "post", post)
    monkeypatch.setattr(google_login, "verify_oauth2_token", lambda *args: claims)
    with pytest.raises(Failure):
        google_code_login.complete("code", state, "wrong-cookie")
    post.assert_not_called()
    result = google_code_login.complete("code", state, state)
    assert google_login.resolve(result["token"])
    assert result["display_name"] == "테스트 이름"
    assert post.call_args.kwargs["data"]["code_verifier"]
    with pytest.raises(Failure):
        google_code_login.complete("code", state, state)
    assert post.call_count == 1


def test_google_callback_escapes_display_name(auth_api, monkeypatch):
    monkeypatch.setattr(google_code_login, "origin", lambda: "http://localhost:8183")
    monkeypatch.setattr(google_code_login, "complete", lambda *args: {"token": "test-token", "display_name": "</script><script>test</script>"})
    response = auth_api.get("/v1/auth/google/callback?code=test&state=test")
    assert response.status_code == 200 and "</script><script>" not in response.text
    assert response.headers["cache-control"] == "no-store"


def test_app_login_hands_browser_result_to_apk_once(auth_api, monkeypatch):
    monkeypatch.setattr(google_code_login.config, "GOOGLE_CLIENT_SECRET", "test-only-secret")
    monkeypatch.setattr(google_code_login.config, "GOOGLE_REDIRECT_URI", "http://testserver/v1/auth/google/callback")
    handoff = "a" * 43
    assert auth_api.get("/v1/auth/google/start?app=bad", follow_redirects=False).status_code == 400
    start = auth_api.get("/v1/auth/google/start?app=" + handoff, follow_redirects=False)
    assert start.status_code == 302 and "google_app_handoff=" in start.headers["set-cookie"]
    pending = auth_api.post("/v1/auth/app-login", json={"handoff": handoff})
    assert pending.status_code == 202 and pending.json() == {"status": "pending"}
    monkeypatch.setattr(google_code_login, "complete", lambda *args: {"token": "test-token", "display_name": "테스트"})
    page = auth_api.get("/v1/auth/google/callback?code=test&state=test")
    assert page.status_code == 200 and "postMessage" not in page.text and "앱으로 돌아가" in page.text
    result = auth_api.post("/v1/auth/app-login", json={"handoff": handoff})
    assert result.status_code == 200
    assert result.json() == {"token": "test-token", "provider": "google", "display_name": "테스트"}
    assert auth_api.post("/v1/auth/app-login", json={"handoff": handoff}).status_code == 202


def test_web_popup_callback_is_unchanged_without_app_handoff(auth_api, monkeypatch):
    monkeypatch.setattr(google_code_login, "origin", lambda: "http://localhost:8183")
    monkeypatch.setattr(google_code_login, "complete", lambda *args: {"token": "test-token"})
    response = auth_api.get("/v1/auth/google/callback?code=test&state=test")
    assert "window.opener.postMessage" in response.text

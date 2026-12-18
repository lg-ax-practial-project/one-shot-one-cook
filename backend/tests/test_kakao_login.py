from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import pytest

from app.repositories.db import Failure, put, transaction
from app.services import google_login, kakao_login
from tests.test_google_login import auth_api  # noqa: F401
from tests.test_demo_appliances import members  # noqa: F401


def test_kakao_state_is_bound_and_single_use(auth_api, monkeypatch):
    monkeypatch.setattr(kakao_login.config, "KAKAO_REST_API_KEY", "test-key")
    monkeypatch.setattr(kakao_login.config, "KAKAO_CLIENT_SECRET", "test-secret")
    monkeypatch.setattr(kakao_login.config, "KAKAO_REDIRECT_URI", "http://localhost:8183/v1/auth/kakao/callback")
    state, _ = kakao_login.begin()
    post = Mock(return_value=Mock(json=lambda: {"access_token": "test-access"}))
    get = Mock(return_value=Mock(json=lambda: {"id": 123456}))
    monkeypatch.setattr(kakao_login.requests, "post", post)
    monkeypatch.setattr(kakao_login.requests, "get", get)
    with pytest.raises(Failure):
        kakao_login.complete("code", state, "wrong-cookie")
    post.assert_not_called()
    token = kakao_login.complete("code", state, state)
    owner = google_login.resolve(token)
    assert owner
    state2, _ = kakao_login.begin()
    assert google_login.resolve(kakao_login.complete("other-code", state2, state2)) == owner
    with pytest.raises(Failure):
        kakao_login.complete("code", state, state)
    assert post.call_count == 2


def test_nickname_scope_decline_can_retry_login_without_scope(auth_api, monkeypatch):
    monkeypatch.setattr(kakao_login.config, "KAKAO_REST_API_KEY", "test-key")
    monkeypatch.setattr(kakao_login.config, "KAKAO_CLIENT_SECRET", "test-secret")
    monkeypatch.setattr(kakao_login.config, "KAKAO_REDIRECT_URI", "http://localhost:8183/v1/auth/kakao/callback")
    state, url = kakao_login.begin()
    assert parse_qs(urlsplit(url).query)["scope"] == ["profile_nickname"]
    assert not kakao_login.decline_nickname(state, "wrong-cookie")
    assert kakao_login.decline_nickname(state, state)
    assert not kakao_login.decline_nickname(state, state)
    state, url = kakao_login.begin(request_nickname=False)
    assert "scope" not in parse_qs(urlsplit(url).query)
    assert not kakao_login.decline_nickname(state, state)


def test_decline_callback_has_no_retry_loop(auth_api, monkeypatch):
    monkeypatch.setattr(kakao_login.config, "KAKAO_REST_API_KEY", "test-key")
    monkeypatch.setattr(kakao_login.config, "KAKAO_CLIENT_SECRET", "test-secret")
    monkeypatch.setattr(kakao_login.config, "KAKAO_REDIRECT_URI", "http://localhost:8183/v1/auth/kakao/callback")
    response = auth_api.get("/v1/auth/kakao/start", follow_redirects=False)
    state = parse_qs(urlsplit(response.headers["location"]).query)["state"][0]
    response = auth_api.get("/v1/auth/kakao/callback", params={"state": state, "error": "access_denied"}, follow_redirects=False)
    assert response.status_code == 302
    params = parse_qs(urlsplit(response.headers["location"]).query)
    assert "scope" not in params
    response = auth_api.get("/v1/auth/kakao/callback", params={"state": params["state"][0], "error": "access_denied"}, follow_redirects=False)
    assert response.status_code == 200


def test_only_allowlisted_kakao_member_gets_demo(members, monkeypatch):
    from app.services import demo_appliances
    owner, other = members
    with transaction() as db:
        put(db, "demo_team_kakao", "_auth", google_login.digest("123456"), {"enabled": True})
        demo_appliances.provision_for_kakao(db, other, 999999)
        demo_appliances.provision_for_kakao(db, owner, 123456)
        demo_appliances.provision_for_kakao(db, owner, 123456)
        assert db.execute("SELECT count(*) AS n FROM oneshot.user_appliances WHERE user_id=%s", (owner,)).fetchone()["n"] == 2
        assert db.execute("SELECT count(*) AS n FROM oneshot.user_appliances WHERE user_id=%s", (other,)).fetchone()["n"] == 0


def test_all_kakao_demo_mode_is_environment_scoped_and_idempotent(members, monkeypatch):
    from app.services import demo_appliances
    owner, other = members
    monkeypatch.setattr(demo_appliances.config, "ENV", "dev")
    with transaction() as db:
        put(db, "demo_settings", "_auth", "kakao_all", {"enabled": True})
        demo_appliances.provision_for_kakao(db, owner, 888888)
        demo_appliances.provision_for_kakao(db, owner, 888888)
        assert db.execute("SELECT count(*) AS n FROM oneshot.user_appliances WHERE user_id=%s", (owner,)).fetchone()["n"] == 2
        monkeypatch.setattr(demo_appliances.config, "ENV", "production")
        demo_appliances.provision_for_kakao(db, other, 777777)
        assert db.execute("SELECT count(*) AS n FROM oneshot.user_appliances WHERE user_id=%s", (other,)).fetchone()["n"] == 0


@pytest.mark.parametrize("account,expected", [
    ({"profile": {"nickname": "  테스트 이름  "}, "profile_nickname_needs_agreement": False}, "테스트 이름"),
    ({"profile": {"nickname": "테스트"}, "profile_nickname_needs_agreement": True}, None),
    ({"profile": {"nickname": " "}}, None),
    ({}, None),
])
def test_optional_kakao_display_name(auth_api, monkeypatch, account, expected):
    monkeypatch.setattr(kakao_login.config, "KAKAO_REST_API_KEY", "test-key")
    monkeypatch.setattr(kakao_login.config, "KAKAO_CLIENT_SECRET", "test-secret")
    monkeypatch.setattr(kakao_login.config, "KAKAO_REDIRECT_URI", "http://localhost:8183/v1/auth/kakao/callback")
    monkeypatch.setattr(kakao_login.requests, "post", Mock(return_value=Mock(json=lambda: {"access_token": "test-access"})))
    monkeypatch.setattr(kakao_login.requests, "get", Mock(return_value=Mock(json=lambda: {"id": 123456, "kakao_account": account})))
    state, _ = kakao_login.begin()
    result = kakao_login.complete("code", state, state, include_profile=True)
    assert google_login.resolve(result["token"])
    if expected is None:
        assert "display_name" not in result
    else:
        assert result["display_name"] == expected


def test_callback_escapes_profile_script_content(auth_api, monkeypatch):
    monkeypatch.setattr(kakao_login, "origin", lambda: "http://localhost:8183")
    monkeypatch.setattr(kakao_login, "complete", lambda *args, **kwargs: {"token": "test-token", "display_name": "</script><script>alert(1)</script>"})
    response = auth_api.get("/v1/auth/kakao/callback?code=test&state=test")
    assert response.status_code == 200
    assert "</script><script>" not in response.text
    assert "display_name" in response.text
    assert response.headers["cache-control"] == "no-store"


def test_kakao_app_login_page_does_not_render_profile_and_hands_token_to_apk(auth_api, monkeypatch):
    monkeypatch.setattr(kakao_login.config, "KAKAO_REST_API_KEY", "test-key")
    monkeypatch.setattr(kakao_login.config, "KAKAO_CLIENT_SECRET", "test-secret")
    monkeypatch.setattr(kakao_login.config, "KAKAO_REDIRECT_URI", "http://testserver/v1/auth/kakao/callback")
    handoff = "k" * 43
    start = auth_api.get("/v1/auth/kakao/start?app=" + handoff, follow_redirects=False)
    assert start.status_code == 302 and "kakao_app_handoff=" in start.headers["set-cookie"]
    monkeypatch.setattr(kakao_login, "complete", lambda *args, **kwargs: {"token": "test-token", "display_name": "<b>이름</b>"})
    page = auth_api.get("/v1/auth/kakao/callback?code=test&state=test")
    assert page.status_code == 200 and "<b>" not in page.text and "test-token" not in page.text
    result = auth_api.post("/v1/auth/app-login", json={"handoff": handoff}).json()
    assert result == {"token": "test-token", "provider": "kakao", "display_name": "<b>이름</b>"}


def test_phone_web_login_returns_to_the_web_app_and_hands_the_token_once(auth_api, monkeypatch):
    monkeypatch.setattr(kakao_login.config, "KAKAO_REST_API_KEY", "test-key")
    monkeypatch.setattr(kakao_login.config, "KAKAO_CLIENT_SECRET", "test-secret")
    monkeypatch.setattr(kakao_login.config, "KAKAO_REDIRECT_URI", "http://testserver/v1/auth/kakao/callback")
    handoff = "w" * 43
    assert auth_api.get("/v1/auth/kakao/start?app=" + handoff + "&return=elsewhere",
                        follow_redirects=False).status_code == 422
    start = auth_api.get("/v1/auth/kakao/start?app=" + handoff + "&return=web", follow_redirects=False)
    assert start.status_code == 302
    monkeypatch.setattr(kakao_login, "complete", lambda *args, **kwargs: {"token": "test-token"})
    back = auth_api.get("/v1/auth/kakao/callback?code=test&state=test", follow_redirects=False)
    assert back.status_code == 303 and back.headers["location"] == "http://testserver/"
    assert handoff not in back.headers["location"] and "test-token" not in back.text
    assert auth_api.post("/v1/auth/app-login", json={"handoff": handoff}).json()["token"] == "test-token"
    assert auth_api.post("/v1/auth/app-login", json={"handoff": handoff}).status_code == 202

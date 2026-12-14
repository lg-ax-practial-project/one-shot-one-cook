from unittest.mock import Mock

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

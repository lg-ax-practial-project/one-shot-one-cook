from unittest.mock import Mock

import pytest

from app.core import config
from app.repositories.db import put, transaction
from app.services import demo_appliances, thinq_demo, kakao_login
from scripts.configure_demo_team import configure
from tests.test_demo_appliances import members  # noqa: F401
from tests.test_demo_team_login import login
from tests.test_google_login import auth_api  # noqa: F401


@pytest.fixture
def mode(monkeypatch):
    monkeypatch.setattr(config, "THINQ_LOGIN_SYNC_ENABLED", True)
    monkeypatch.setattr(thinq_demo, "credentials_ready", lambda: None)
    monkeypatch.setattr(config, "ENV", "local")


def test_google_login_runs_real_adapter_first_then_saves_mock(members, auth_api, mode, monkeypatch):
    configure(["test-thinq-team@gmail.com"], apply=True)
    actual = Mock(return_value=({"response": []}, {"outcome": "success", "http_status": 200, "device_count": 0}))
    monkeypatch.setattr(thinq_demo, "real_devices", actual)
    headers, me = login(auth_api, monkeypatch, "test-thinq-team@gmail.com", "test-thinq-sub")
    assert me["demo_appliance_status"] == "ready"
    assert len(me["appliance_ids"]) == 2
    _, again = login(auth_api, monkeypatch, "test-thinq-team@gmail.com", "test-thinq-sub")
    assert again["appliance_ids"] == me["appliance_ids"] and actual.call_count == 2
    _, outsider = login(auth_api, monkeypatch, "test-other@gmail.com", "test-other-sub")
    assert outsider["appliance_ids"] == [] and actual.call_count == 2
    assert all(x["is_demo"] for x in auth_api.get("/v1/user-appliances", headers=headers).json()["items"])


@pytest.mark.parametrize("response,status_code", [({"response": [{"deviceId": "test-real-device"}]}, 200), (None, 401)])
def test_thinq_errors_keep_google_login_without_fabricating_appliances(members, auth_api, mode, monkeypatch, response, status_code):
    configure(["test-thinq-team@gmail.com"], apply=True)
    monkeypatch.setattr(thinq_demo.requests, "get", Mock(return_value=Mock(status_code=status_code, json=lambda: response)))
    _, me = login(auth_api, monkeypatch, "test-thinq-team@gmail.com", "test-error-sub")
    assert me["demo_appliance_status"] == "unavailable" and me["appliance_ids"] == []


def test_kakao_login_sync_without_email_and_no_duplicate(members, auth_api, mode, monkeypatch):
    monkeypatch.setattr(config, "KAKAO_REST_API_KEY", "test-key")
    monkeypatch.setattr(config, "KAKAO_CLIENT_SECRET", "test-secret")
    monkeypatch.setattr(config, "KAKAO_REDIRECT_URI", "http://localhost:8183/v1/auth/kakao/callback")
    with transaction() as db:
        put(db, "demo_settings", "_auth", "kakao_all", {"enabled": True})
    actual = Mock(return_value=({"response": []}, {"outcome": "success", "http_status": 200, "device_count": 0}))
    monkeypatch.setattr(thinq_demo, "real_devices", actual)
    monkeypatch.setattr(kakao_login.requests, "post", Mock(return_value=Mock(json=lambda: {"access_token": "test-access"})))
    monkeypatch.setattr(kakao_login.requests, "get", Mock(return_value=Mock(json=lambda: {"id": 987654})))
    tokens = []
    for _ in range(2):
        state, _ = kakao_login.begin()
        tokens.append(kakao_login.complete("test-code", state, state))
    from app.services import google_login
    assert google_login.resolve(tokens[0]) == google_login.resolve(tokens[1])
    me = auth_api.get("/v1/me", headers={"Authorization": "Bearer " + tokens[1]}).json()
    assert me["demo_appliance_status"] == "ready" and len(me["appliance_ids"]) == 2
    assert actual.call_count == 2


def test_flag_off_skips_external_lookup(monkeypatch):
    monkeypatch.setattr(config, "THINQ_LOGIN_SYNC_ENABLED", False)
    actual = Mock()
    monkeypatch.setattr(thinq_demo, "real_devices", actual)
    assert demo_appliances.lookup_for_login("kakao", 987654) is None
    actual.assert_not_called()

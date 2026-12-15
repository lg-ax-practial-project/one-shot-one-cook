from unittest.mock import Mock

import pytest
import requests

from app.repositories.db import Failure, query, transaction
from app.services import thinq_demo
from tests.test_demo_appliances import members  # noqa: F401


@pytest.fixture
def enabled(monkeypatch):
    for name, value in {"ENV": "local", "LOCAL_THINQ_DEMO_ENABLED": True,
                        "RECORDS_BACKEND": "postgresql", "DATABASE_URL": "postgresql://localhost/test",
                        "THINQ_PAT": "test-only-pat", "THINQ_API_KEY": "test-only-key",
                        "THINQ_CLIENT_ID": "11111111-1111-4111-8111-111111111111"}.items():
        monkeypatch.setattr(thinq_demo.config, name, value)


@pytest.mark.parametrize("status", [401, 403, 400, 301])
def test_auth_and_unexpected_http_are_not_fallback(enabled, monkeypatch, status):
    monkeypatch.setattr(thinq_demo.requests, "get", Mock(return_value=Mock(status_code=status)))
    with pytest.raises(Failure):
        thinq_demo.sync("unused")


@pytest.mark.parametrize("body", [{}, {"response": {}}, {"response": [], "error": {"code": "test"}}])
def test_invalid_envelope_is_not_fallback(enabled, monkeypatch, body):
    monkeypatch.setattr(thinq_demo.requests, "get", Mock(return_value=Mock(status_code=200, json=lambda: body)))
    with pytest.raises(Failure) as error:
        thinq_demo.real_devices()
    assert error.value.code == "THINQ_INVALID_RESPONSE"


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
def test_only_documented_transient_http_is_eligible(enabled, monkeypatch, status):
    monkeypatch.setattr(thinq_demo.requests, "get", Mock(return_value=Mock(status_code=status)))
    body, observation = thinq_demo.real_devices()
    assert body is None and observation["http_status"] == status


def test_timeout_eligible_but_tls_error_is_not(enabled, monkeypatch):
    monkeypatch.setattr(thinq_demo.requests, "get", Mock(side_effect=requests.Timeout))
    assert thinq_demo.real_devices()[0] is None
    monkeypatch.setattr(thinq_demo.requests, "get", Mock(side_effect=requests.exceptions.SSLError))
    with pytest.raises(Failure) as error:
        thinq_demo.real_devices()
    assert error.value.code == "THINQ_TLS_ERROR"


def test_real_device_in_shared_pat_never_registers(enabled, monkeypatch):
    monkeypatch.setattr(thinq_demo, "real_devices", lambda: ({"response": [{"deviceId": "test-private-device"}]}, {}))
    with pytest.raises(Failure) as error:
        thinq_demo.sync("unused")
    assert error.value.code == "SHARED_PAT_HAS_REAL_DEVICES"


@pytest.mark.parametrize("env,host", [("dev", "localhost"), ("production", "localhost"), ("local", "shared.example.invalid")])
def test_local_only_guard_before_network(enabled, monkeypatch, env, host):
    monkeypatch.setattr(thinq_demo.config, "ENV", env)
    monkeypatch.setattr(thinq_demo.config, "DATABASE_URL", "postgresql://" + host + "/test")
    get = Mock()
    monkeypatch.setattr(thinq_demo.requests, "get", get)
    with pytest.raises(Failure):
        thinq_demo.sync("unused")
    get.assert_not_called()


def test_empty_fallback_registers_only_own_models_and_provenance(members, monkeypatch):
    owner, other = members
    monkeypatch.setattr(thinq_demo, "enabled", lambda **kwargs: None)
    monkeypatch.setattr(thinq_demo, "real_devices", lambda: ({"response": []}, {"outcome": "success", "http_status": 200, "device_count": 0}))
    first = thinq_demo.sync(owner)
    assert first["created"] == 2 and first["source"] == "mock"
    assert first["fallback_reason"] == "empty_device_list"
    assert len(first["thinq_response"]["response"]) == 2
    assert thinq_demo.sync(owner)["created"] == 0
    with transaction(False) as db:
        assert query(db, "SELECT count(*) AS n FROM user_appliances WHERE user_id=?", (other,)).fetchone()["n"] == 0
        saved = query(db, "SELECT data FROM records WHERE kind=? AND owner=? AND id=?", ("demo_appliance_setup", owner, "current")).fetchone()["data"]
        assert saved["source"] == "mock" and saved["physical_connection"] is False


def test_transient_fallback_and_conflict_are_distinct(members, monkeypatch):
    owner, _ = members
    monkeypatch.setattr(thinq_demo, "enabled", lambda **kwargs: None)
    monkeypatch.setattr(thinq_demo, "real_devices", lambda: (None, {"outcome": "unavailable", "reason": "network_unavailable"}))
    with transaction() as db:
        query(db, "INSERT INTO user_appliances(appliance_id,user_id,model_code,registered_via) VALUES (?,?,?,'manual')", ("test-manual-" + owner, owner, "BEF3WBQT"))
    with pytest.raises(Failure) as error:
        thinq_demo.sync(owner)
    assert error.value.code == "DEMO_MODEL_CONFLICT"
    with transaction(False) as db:
        assert query(db, "SELECT count(*) AS n FROM user_appliances WHERE user_id=?", (owner,)).fetchone()["n"] == 1

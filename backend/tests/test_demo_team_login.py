from uuid import uuid4

from app.api import main
from app.repositories.db import query, transaction
from app.services import google_login
from scripts.configure_demo_team import configure
from tests.test_demo_appliances import members  # noqa: F401
from tests.test_google_login import auth_api  # noqa: F401


def login(client, monkeypatch, email, subject, *, verified=True):
    nonce = client.post("/v1/auth/google/challenge").json()["nonce"]
    monkeypatch.setattr(google_login, "verify_oauth2_token", lambda *args: {
        "sub": subject, "nonce": nonce, "email": email, "email_verified": verified,
    })
    response = client.post("/v1/auth/google", json={"nonce": nonce, "credential": "test-only-credential"})
    assert response.status_code == 200
    headers = {"Authorization": "Bearer " + response.json()["access_token"]}
    return headers, client.get("/v1/me", headers=headers).json()


def test_first_and_returning_team_login_prepare_only_own_appliances(members, auth_api, monkeypatch):
    address = "test-team-first@gmail.com"
    assert configure([address])["applied"] is False
    assert configure([address], apply=True)["team_members"] == 1
    subject = "test-first-" + uuid4().hex
    headers, me = login(auth_api, monkeypatch, address.upper(), subject)
    assert me["demo_appliance_status"] == "ready" and len(me["appliance_ids"]) == 2
    items = auth_api.get("/v1/user-appliances", headers=headers).json()["items"]
    assert {item["model_code"] for item in items} == {"BEF3WBQT", "MLJ39KR"}
    assert all(item["is_demo"] and item["connection"] == "not_connected" for item in items)
    _, returning = login(auth_api, monkeypatch, address, subject)
    assert returning["user_id"] == me["user_id"]
    assert set(returning["appliance_ids"]) == set(me["appliance_ids"])
    outsider, other = login(auth_api, monkeypatch, "test-outsider@gmail.com", "outside-" + uuid4().hex)
    assert other["appliance_ids"] == [] and other["demo_appliance_status"] is None
    assert auth_api.get("/v1/user-appliances", headers=outsider).json() == {"items": []}
    _, unverified = login(auth_api, monkeypatch, address, "unverified-" + uuid4().hex, verified=False)
    assert unverified["appliance_ids"] == []
    with transaction(False) as db:
        rows = db.execute("SELECT id,data FROM records WHERE kind='demo_team_email'").fetchall()
    assert all(address not in str(row) for row in rows)


def test_preparation_conflict_keeps_login_working_and_preserves_manual_appliance(members, auth_api, monkeypatch):
    address = "test-team-conflict@gmail.com"
    subject = "test-conflict-" + uuid4().hex
    _, me = login(auth_api, monkeypatch, address, subject)
    with transaction() as db:
        query(db, """INSERT INTO user_appliances(appliance_id,user_id,model_code,registered_via)
                     VALUES (?,?,?,'manual')""", ("app_" + uuid4().hex, me["user_id"], "MLJ39KR"))
    configure([address], apply=True)
    headers, me = login(auth_api, monkeypatch, address, subject)
    assert me["demo_appliance_status"] == "unavailable" and len(me["appliance_ids"]) == 1
    items = auth_api.get("/v1/user-appliances", headers=headers).json()["items"]
    assert len(items) == 1 and items[0]["is_demo"] is False

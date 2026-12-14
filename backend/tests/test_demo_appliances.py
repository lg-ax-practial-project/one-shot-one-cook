from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api import main
from app.repositories.db import Failure, ensure_owner, query, transaction
from scripts.seed_demo_appliances import MODELS, prepare


def test_invalid_target_is_rejected_before_database_access():
    with pytest.raises(Failure) as error:
        prepare("user_demo_01", apply=True)
    assert error.value.code == "INVALID_DEMO_TARGET"


@pytest.fixture
def members(runtime_database):
    if not runtime_database:
        pytest.skip("Requires isolated loopback PostgreSQL via RECORDS_TEST_DATABASE_URL")
    owners = ["user_" + uuid4().hex for _ in range(2)]
    with transaction() as db:
        for owner in owners:
            ensure_owner(db, owner)
            query(db, "INSERT INTO social_accounts VALUES (?,?,?)", ("google", "test-sub-" + owner, owner))
        for model, category in MODELS.items():
            query(db, """INSERT INTO appliance_specs
                         (model_code,brand,display_name,appliance_type,capabilities,source)
                         VALUES (?,'LG',?,?, '{}','{}') ON CONFLICT DO NOTHING""",
                  (model, "LG test " + model, category))
    return owners


def test_prepare_is_explicit_atomic_idempotent_and_owner_scoped(members):
    owner, other = members
    preview = prepare(owner)
    assert not preview["applied"] and preview["created"] == 0
    with transaction(False) as db:
        assert query(db, "SELECT count(*) AS n FROM user_appliances WHERE user_id=?", (owner,)).fetchone()["n"] == 0
    assert prepare(owner, apply=True)["created"] == 2
    assert prepare(owner, apply=True)["created"] == 0
    client = TestClient(main.app)
    main.app.dependency_overrides[main.owner] = lambda: owner
    try:
        items = client.get("/v1/user-appliances").json()["items"]
        assert {item["model_code"] for item in items} == set(MODELS)
        assert all(item["is_demo"] and item["connection"] == "not_connected" for item in items)
        assert set(client.get("/v1/me").json()["appliance_ids"]) == {item["appliance_id"] for item in items}
        main.app.dependency_overrides[main.owner] = lambda: other
        assert client.get("/v1/user-appliances").json() == {"items": []}
        assert client.get("/v1/me").json()["appliance_ids"] == []
        # A member cannot request mock registration through the normal API.
        result = client.post("/v1/user-appliances", headers={"Idempotency-Key": str(uuid4())},
                             json={"model_code": "BEF3WBQT", "source": "mock"})
        assert result.status_code == 422
    finally:
        main.app.dependency_overrides.clear()
        client.close()


def test_conflicting_real_appliance_is_not_relabelled_or_partially_seeded(members):
    owner, _ = members
    with transaction() as db:
        query(db, """INSERT INTO user_appliances(appliance_id,user_id,model_code,registered_via)
                     VALUES (?,?,?,'manual')""", ("app_" + uuid4().hex, owner, "MLJ39KR"))
    with pytest.raises(Failure) as error:
        prepare(owner, apply=True)
    assert error.value.code == "DEMO_MODEL_CONFLICT"
    with transaction(False) as db:
        rows = query(db, "SELECT model_code,registered_via FROM user_appliances WHERE user_id=?", (owner,)).fetchall()
    assert len(rows) == 1 and rows[0]["registered_via"] == "manual"


def test_unknown_member_is_not_created(members):
    with pytest.raises(Failure) as error:
        prepare("user_" + uuid4().hex, apply=True)
    assert error.value.code == "INVALID_DEMO_TARGET"

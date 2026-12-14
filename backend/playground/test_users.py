"""Local test users for the Playground (development only, never written to any DB).

Selecting a user stands for "this user is signed in". The data shapes follow the existing Backend contract:

- user id: the owner string the Backend resolves from the bearer token (`app.api.main.owner`). Real members are
  `user_<32 hex>`; these fixture ids deliberately do not match that pattern, so they can never be mistaken for a
  real member or used against the Backend.
- registered appliances: the item shape of `GET /v1/user-appliances` (`app.repositories.user_appliances.list_for`):
  appliance_id, model_code, display_name, appliance_type, connection, is_demo.
- demo appliance ids use the same deterministic formula as `app.services.demo_appliances.prepare_in_connection`
  and the same demo models (`demo_appliances.MODELS`; a test keeps both lists equal).
- Planning input: `app.services.detailed_planning.run` maps each registered appliance to `catalog:<model_code>`
  for auto_generate requests. `planning_appliance_ids` applies the same mapping.

Contract differences from the real service (recorded, not hidden):
- the Backend reads registered appliances from PostgreSQL (`oneshot.user_appliances` JOIN `appliance_specs`) and
  checks ownership; here they come from this file, so no ownership query runs.
- `display_name` comes from the DB catalog in the service; here it is a local label because the catalog is not read.
- the Backend stores no per-user taste or default servings; both are entered per request, as in the app.
"""
from uuid import NAMESPACE_URL, uuid5

# Same models and categories as app.services.demo_appliances.MODELS (kept equal by a test).
DEMO_MODELS = {"BEF3WBQT": "induction", "MLJ39KR": "oven"}
LABELS = {"induction": "LG 인덕션", "oven": "LG 광파오븐"}

USERS = {
    "A": {"user_id": "user_playground_a", "name": "사용자 A · 인덕션", "models": ["BEF3WBQT"]},
    "B": {"user_id": "user_playground_b", "name": "사용자 B · 광파오븐", "models": ["MLJ39KR"]},
    "C": {"user_id": "user_playground_c", "name": "사용자 C · 인덕션 + 광파오븐", "models": ["BEF3WBQT", "MLJ39KR"]},
    "D": {"user_id": "user_playground_d", "name": "사용자 D · 등록 가전 없음", "models": []},
}


def demo_appliance_id(owner, model):
    """Same id as a demo appliance provisioned for this owner by the Backend."""
    return "app_demo_" + uuid5(NAMESPACE_URL, f"oneshotcook:{owner}:{model}").hex


def registered_appliances(key):
    """`GET /v1/user-appliances` items for this test user, in registration order."""
    user = USERS[key]
    items = []
    for model in user["models"]:
        kind = DEMO_MODELS[model]
        items.append({"appliance_id": demo_appliance_id(user["user_id"], model), "model_code": model,
                      "display_name": f"{LABELS[kind]} ({model})", "appliance_type": kind,
                      "connection": "not_connected", "is_demo": True})
    return items


def planning_appliance_ids(key):
    """The appliance ids the Backend passes to Agent Planning for an auto_generate request."""
    return list(dict.fromkeys("catalog:" + item["model_code"] for item in registered_appliances(key)))


def user_context(key):
    """Everything the Playground applies automatically when this user is selected."""
    user = USERS[key]
    return {"key": key, "user_id": user["user_id"], "name": user["name"],
            "appliances": registered_appliances(key), "planning_appliance_ids": planning_appliance_ids(key)}

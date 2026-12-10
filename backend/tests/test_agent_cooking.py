"""Detailed READY plan → Agent Cooking through the existing session endpoints.

The plan is the autogen unit fixture (fake LLM). No external API, no shared DB.
"""
import copy
from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.core import config
from app.repositories.db import Failure
from app.schemas.contracts import DetailedPlanResult
from app.services import agent_cooking, detailed_planning
from app.workers.jobs import process
from tests.test_contract import api, post  # noqa: F401  (fixture reuse)

CORE = "unit-source:safety-core-temperature"


@pytest.fixture()
def generated():
    from agent.planning.graph import run_planning
    from agent.planning.schemas import DetailedPlanningOutput
    from agent.tests.test_autogen import Repository, request, runtime

    plan, trace = run_planning(request(), repository=Repository(), runtime=runtime())
    return DetailedPlanningOutput(plan=plan, plan_status=plan.plan_status, task_drafts=[],
                                  execution_trace=trace).model_dump(mode="json")


def planned_session(api, monkeypatch, output, enabled=True):
    monkeypatch.setattr(config, "DETAILED_PLANNING_ENABLED", True)
    monkeypatch.setattr(config, "AGENT_COOKING_ENABLED", enabled)

    def run(owner, data, seconds):
        result = dict(output)
        result["start_allowed"] = agent_cooking.startable(result, session_id=data["session_id"], plan_id=data["job_id"])
        return DetailedPlanResult.model_validate(result)

    monkeypatch.setattr(detailed_planning, "run", Mock(side_effect=run))
    created = post(api, "/v1/sessions", {"guide_mode": "detailed", "auto_generate": True, "recipe_ids": ["unit-source"],
                                         "servings": 2, "appliance_ids": []}).json()
    process.run("user_demo_01", created["job_id"], 0)
    return f"/v1/sessions/{created['session_id']}"


def complete(api, path, session, **extra):
    task = session["cooking"]["current_actions"][0]["task_id"]
    return post(api, path + "/events", {"type": "task_completed", "event_id": str(uuid4()), "task_id": task,
                                        "plan_version": session["plan_version"], **extra})


def test_ready_generated_plan_cooks_through_session_endpoints(api, monkeypatch, generated):
    path = planned_session(api, monkeypatch, generated)
    session = api.get(path).json()
    assert session["state"] == "ready" and session["cooking_engine"] == "agent"
    assert session["planning_result"]["start_allowed"] is True
    assert [t["task_id"] for t in session["tasks"]] == [t["task_id"] for t in generated["plan"]["cooking_tasks"]]
    assert "_cooking" not in session
    session = post(api, path + "/start", {"plan_version": session["plan_version"]}).json()
    assert session["state"] == "cooking"
    assert [t["state"] for t in session["tasks"]].count("active") == 1
    assert session["cooking"]["current_actions"][0]["task_id"] == "unit-source:prepare-tools"
    seen = []
    while session["cooking"]["current_actions"]:
        action = session["cooking"]["current_actions"][0]
        seen.append(action["task_id"])
        needs = {c["requires"] for c in action["required_confirmations"]}
        if "SAFETY_CONFIRMATION" in needs:
            refused = complete(api, path, session)
            assert refused.status_code == 422 and refused.json()["error"]["code"] == "SAFETY_CONFIRMATION_REQUIRED"
            response = complete(api, path, session, safety_confirmed=True)
        elif "MEASUREMENT" in needs:
            missing = complete(api, path, session, safety_confirmed=True)
            assert missing.json()["error"]["code"] == "SAFETY_MEASUREMENT_REQUIRED"
            low = complete(api, path, session, measurement={"temperature_c": 70, "held_sec": 60})
            assert low.status_code == 422 and low.json()["error"]["code"] == "SAFETY_MEASUREMENT_UNMET"
            assert api.get(path).json()["plan_version"] == session["plan_version"]  # Refusal stores nothing.
            response = complete(api, path, session, measurement={"temperature_c": 78, "held_sec": 65})
        else:
            response = complete(api, path, session)
        assert response.status_code == 200, response.json()
        session = response.json()
    assert seen[-1] == "unit-source:serve" and seen.index(CORE) < seen.index("unit-source:serve")
    assert all(t["state"] == "done" for t in session["tasks"]) and session["cooking"]["session_status"] == "finished"
    session = post(api, path + "/finish", {"plan_version": session["plan_version"]}).json()
    assert session["state"] == "finished"


def test_detailed_plan_stays_view_only_when_agent_cooking_is_off(api, monkeypatch, generated):
    path = planned_session(api, monkeypatch, generated, enabled=False)
    session = api.get(path).json()
    assert session["state"] == "plan_failed" and session["planning_result"]["start_allowed"] is False
    assert post(api, path + "/start", {"plan_version": session["plan_version"]}).status_code == 409


def test_limited_plan_is_never_startable(api, monkeypatch, generated):
    limited = {**generated, "plan_status": "LIMITED",
               "plan": {**generated["plan"], "plan_status": "LIMITED", "execution_ready": False}}
    path = planned_session(api, monkeypatch, limited)
    assert api.get(path).json()["state"] == "plan_failed"


def test_agent_session_rejects_photo_and_unsupported_events(api, monkeypatch, generated):
    path = planned_session(api, monkeypatch, generated)
    session = api.get(path).json()
    session = post(api, path + "/start", {"plan_version": session["plan_version"]}).json()
    stale = complete(api, path, {**session, "plan_version": session["plan_version"] - 1})
    assert stale.status_code == 409
    other = post(api, path + "/events", {"type": "photo_result_acknowledged", "event_id": str(uuid4()),
                                         "task_id": session["tasks"][0]["task_id"], "job_id": "job_x",
                                         "plan_version": session["plan_version"]})
    assert other.json()["error"]["code"] == "EVENT_NOT_SUPPORTED"


def test_core_step_without_its_temperature_rule_cannot_start(api, monkeypatch, generated):
    # PR #129 backend review: CORE_MEASUREMENT_REQUIRED kept but the temperature rule removed must not
    # degrade into a plain hygiene confirmation. The Agent rejects it, so the session never starts.
    tampered = copy.deepcopy(generated)
    analysis = next(a for a in tampered["plan"]["recipe_analysis"]
                    if isinstance(a, dict) and a.get("kind") == "autogenerated-plan/v1")
    analysis["cooking_handoff"]["task_policies"][CORE]["safety_requirements"] = []
    analysis["tasks"][CORE]["safety_requirements"] = []
    assert analysis["cooking_handoff"]["task_policies"][CORE]["confirmation_code"] == "CORE_MEASUREMENT_REQUIRED"
    path = planned_session(api, monkeypatch, tampered)
    session = api.get(path).json()
    assert session["state"] == "plan_failed" and session["planning_result"]["start_allowed"] is False
    assert post(api, path + "/start", {"plan_version": session["plan_version"]}).status_code == 409


def test_failed_next_step_start_stores_nothing(api, monkeypatch, generated):
    # PR #130 backend review: confirm → complete → start next runs in one request; if the last call
    # fails, the earlier confirmation and completion must not be stored either.
    path = planned_session(api, monkeypatch, generated)
    session = api.get(path).json()
    session = post(api, path + "/start", {"plan_version": session["plan_version"]}).json()
    before = api.get(path).json()
    original = agent_cooking._call

    def failing(session_data, cooking, event=None):
        if event and event.get("type") == "task_started":
            raise Failure(500, "AGENT_CONTRACT_ERROR", "simulated")
        return original(session_data, cooking, event)

    monkeypatch.setattr(agent_cooking, "_call", failing)
    action = session["cooking"]["current_actions"][0]
    assert {c["requires"] for c in action["required_confirmations"]} <= {"TAP"}
    assert complete(api, path, session).status_code == 500
    after = api.get(path).json()
    assert after["plan_version"] == before["plan_version"]
    assert after["tasks"] == before["tasks"] and after["cooking"] == before["cooking"]

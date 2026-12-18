"""Detailed READY plan → Agent Cooking through the existing session endpoints.

The plan is the autogen unit fixture (fake LLM). No external API, no shared DB.
"""
import copy
from io import BytesIO
from unittest.mock import Mock
from uuid import uuid4

import pytest
from PIL import Image

from app.core import config
from app.repositories.db import Failure
from app.schemas.contracts import DetailedPlanResult, PhotoOutput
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
    started = session["cooking"]["started_at"]
    assert started and session["cooking"]["ended_at"] is None
    seen = []
    while session["cooking"]["current_actions"]:
        action = session["cooking"]["current_actions"][0]
        seen.append(action["task_id"])
        needs = {c["requires"] for c in action["required_confirmations"]}
        assert "MEASUREMENT" not in needs
        if action["task_id"] == CORE:
            assert "SAFETY_CONFIRMATION" in needs
        if "SAFETY_CONFIRMATION" in needs:
            refused = complete(api, path, session)
            assert refused.status_code == 422 and refused.json()["error"]["code"] == "SAFETY_CONFIRMATION_REQUIRED"
            response = complete(api, path, session, safety_confirmed=True)
        else:
            response = complete(api, path, session)
        assert response.status_code == 200, response.json()
        session = response.json()
    assert seen[-1] == "unit-source:serve" and seen.index(CORE) < seen.index("unit-source:serve")
    assert all(t["state"] == "done" for t in session["tasks"]) and session["cooking"]["session_status"] == "finished"
    # The app shows the total cooking time from these server times.
    assert session["cooking"]["started_at"] == started and session["cooking"]["ended_at"] >= started
    session = post(api, path + "/finish", {"plan_version": session["plan_version"]}).json()
    assert session["state"] == "finished" and session["cooking"]["ended_at"]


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


def test_agent_session_rejects_unsupported_events(api, monkeypatch, generated):
    path = planned_session(api, monkeypatch, generated)
    session = api.get(path).json()
    session = post(api, path + "/start", {"plan_version": session["plan_version"]}).json()
    stale = complete(api, path, {**session, "plan_version": session["plan_version"] - 1})
    assert stale.status_code == 409
    other = post(api, path + "/events", {"type": "answer_submitted", "event_id": str(uuid4()), "question_id": "q", "answer": "yes",
                                         "task_id": session["tasks"][0]["task_id"], "job_id": "job_x",
                                         "plan_version": session["plan_version"]})
    assert other.json()["error"]["code"] == "EVENT_NOT_SUPPORTED"


def test_core_step_without_its_doneness_rule_cannot_start(api, monkeypatch, generated):
    # Removing the required doneness check must prevent the session from starting.
    tampered = copy.deepcopy(generated)
    analysis = next(a for a in tampered["plan"]["recipe_analysis"]
                    if isinstance(a, dict) and a.get("kind") == "autogenerated-plan/v1")
    analysis["cooking_handoff"]["task_policies"][CORE]["safety_requirements"] = []
    analysis["tasks"][CORE]["safety_requirements"] = []
    assert analysis["cooking_handoff"]["task_policies"][CORE]["confirmation_code"] == "DONENESS_CONFIRMED"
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


def test_session_step_cards_keep_task_identity_and_legacy_defaults():
    from agent.planning.schemas import CookingTask
    from app.schemas.contracts import Task
    from app.services.agent_cooking import prepare

    original = CookingTask(task_id="recipe:prep", recipe_id="recipe", seq=0,
                           label="PREP", instruction="양파를 썰어요.")
    old = original.model_dump()
    assert "title" not in old and "ingredients" not in old
    ingredients = [{"name": "양파", "amount_text": "1/2개"}, {"name": "소금", "amount_text": None}]
    new = CookingTask.model_validate({
        **old, "task_id": "recipe:cook", "title": "양파 볶기", "ingredients": ingredients,
    }).model_dump()
    session = {}
    prepare(session, {"job_id": "job"}, {"plan": {"cooking_tasks": [old, new]}})
    legacy, card = [Task.model_validate(task).model_dump() for task in session["tasks"]]
    assert (legacy["title"], legacy["ingredients"]) == (None, [])
    assert (card["task_id"], card["label"], card["title"], card["ingredients"]) == (
        new["task_id"], new["instruction"], new["title"], ingredients,
    )

def test_agent_photo_observation_and_retake_leave_step_active(api, monkeypatch, generated):
    import app.workers.jobs as worker

    observe = Mock(side_effect=[
        PhotoOutput(status="completed", judgement="UNKNOWN", next_action="RETAKE",
                    unknown_reason="BLUR", message="다시 찍어 주세요."),
        PhotoOutput(status="completed", judgement="UNKNOWN", next_action="MEASURE",
                    unknown_reason="NOT_VISIBLE_IN_PHOTO", message="직접 확인해 주세요."),
    ])
    monkeypatch.setattr(worker, "check_reference_photo", observe)
    path = planned_session(api, monkeypatch, generated)
    ready = api.get(path).json()
    session = post(api, path + "/start", {"plan_version": ready["plan_version"]}).json()
    image = BytesIO()
    Image.new("RGB", (64, 64), "gray").save(image, "PNG")

    def upload(task_id, parent=None):
        data = {"task_id": task_id, "plan_version": session["plan_version"]}
        if parent:
            data["retake_of_job_id"] = parent
        return api.post(path + "/photos", data=data,
                        files={"photo": ("view.png", image.getvalue(), "image/png")},
                        headers={"Idempotency-Key": str(uuid4())})

    denied = upload(session["cooking"]["current_actions"][0]["task_id"])
    assert denied.json()["error"]["code"] == "PHOTO_CHECK_UNAVAILABLE"
    while session["cooking"]["current_actions"]:
        action = session["cooking"]["current_actions"][0]
        if action["photo_allowed"]:
            break
        session = complete(api, path, session, safety_confirmed=True).json()
    else:
        pytest.fail("No photo checkpoint in test plan")

    task_id = action["task_id"]
    parent = None
    for expected in ("RETAKE", "MEASURE"):
        accepted = upload(task_id, parent)
        assert accepted.status_code == 202, accepted.json()
        parent = accepted.json()["job_id"]
        process.run("user_demo_01", parent, 0)
        result = api.get(f"/v1/jobs/{parent}").json()
        assert result["status"] == "completed", result
        assert result["result"]["next_action"] == expected
        session = api.get(path).json()
        assert session["cooking"]["current_actions"][0]["task_id"] == task_id

    ack = post(api, path + "/events", {"type": "photo_result_acknowledged", "event_id": str(uuid4()),
                                       "task_id": task_id, "job_id": parent,
                                       "plan_version": session["plan_version"]})
    assert ack.status_code == 200, ack.json()
    assert ack.json()["cooking"]["current_actions"][0]["task_id"] == task_id
    assert parent not in ack.json()["active_jobs"]


def test_step_cards_carry_plan_time_estimate_and_taste_notes():
    plan = {"cooking_tasks": [{"task_id": "r:cook", "duration_sec": 600}, {"task_id": "r:boil", "duration_sec": None},
                              {"task_id": "r:serve"}],
            "recipe_analysis": [{"tasks": {
                "r:boil": {"time": {"min_sec": 300, "max_sec": 180},
                           "preference_notes": [{"preference": "spicy", "value": "low", "text": "고춧가루를 줄이세요."},
                                                {"preference": "sweet", "value": "x", "text": "무시"}]}}}]}
    details = agent_cooking.step_details(plan)
    assert details["r:cook"] == {"time_min_sec": 600, "time_max_sec": 600}
    assert details["r:boil"] == {"time_min_sec": 180, "time_max_sec": 300, "preference_notes": [
        {"preference": "spicy", "value": "low", "text": "고춧가루를 줄이세요."}]}
    assert "r:serve" not in details
    assert agent_cooking.step_details({"cooking_tasks": "broken"}) == {}


def test_timer_elapsed_reaches_the_agent_once_and_never_completes(api, monkeypatch, generated):
    path = planned_session(api, monkeypatch, generated)
    session = api.get(path).json()
    session = post(api, path + "/start", {"plan_version": session["plan_version"]}).json()
    task = session["cooking"]["current_actions"][0]["task_id"]

    def timer():
        return post(api, path + "/events", {"type": "timer_elapsed", "event_id": str(uuid4()), "task_id": task,
                                            "plan_version": api.get(path).json()["plan_version"]})

    first = timer()
    assert first.status_code == 200
    body = first.json()
    assert any("타이머" in n for n in body["cooking"]["notices"])
    assert body["cooking"]["current_actions"][0]["task_id"] == task
    assert next(t for t in body["tasks"] if t["task_id"] == task)["state"] == "active"
    assert timer().status_code == 200

"""P0 12/18 TASK 1: a cold dish with a ready-to-eat product (smoked salmon) is startable and cooks through the
session endpoints with no heating step, no doneness gate and no appliance. Fake LLM, no external API."""
import pytest

from tests.test_agent_cooking import complete, planned_session
from tests.test_contract import api, post  # noqa: F401  (fixture reuse)


def _output(fish, amount):
    from agent.planning.graph import run_planning
    from agent.planning.schemas import DetailedPlanningOutput
    from agent.tests.test_autogen import Provider, request, runtime
    from agent.tests.test_p0_ready_to_eat_safety import Repository, sandwich_proposal, smoked_salmon_sandwich

    plan, trace = run_planning(request(), repository=Repository(smoked_salmon_sandwich(fish, amount)),
                               runtime=runtime(Provider([sandwich_proposal()])))
    return DetailedPlanningOutput(plan=plan, plan_status=plan.plan_status, task_drafts=[],
                                  execution_trace=trace).model_dump(mode="json")


@pytest.fixture()
def smoked():
    return _output("훈제연어", "6쪽")


def test_smoked_salmon_sandwich_starts_and_finishes(api, monkeypatch, smoked):
    path = planned_session(api, monkeypatch, smoked)
    session = api.get(path).json()
    assert session["state"] == "ready" and session["planning_result"]["start_allowed"] is True
    assert session["planning_result"]["plan"]["appliance_settings"] == []
    session = post(api, path + "/start", {"plan_version": session["plan_version"]}).json()
    assert session["state"] == "cooking"
    while session["cooking"]["current_actions"]:
        action = session["cooking"]["current_actions"][0]
        assert "SAFETY_CONFIRMATION" not in {c["requires"] for c in action["required_confirmations"]}
        response = complete(api, path, session)
        assert response.status_code == 200, response.json()
        session = response.json()
    assert all(t["state"] == "done" for t in session["tasks"]) and session["cooking"]["session_status"] == "finished"


def test_raw_salmon_without_heating_stays_unstartable(api, monkeypatch):
    path = planned_session(api, monkeypatch, _output("연어", "200g"))
    session = api.get(path).json()
    assert session["state"] == "plan_failed" and session["planning_result"]["start_allowed"] is False
    assert post(api, path + "/start", {"plan_version": session["plan_version"]}).status_code == 409

"""Hotfix v4 item 2: the user confirms the bowl count on the Playground plan screen, the count reaches the Agent
context (tool_capacities), and Cooking then has the rest and the egg prep active together. Scripted LLM, no paid call."""
import pytest

from agent.planning.evaluation.snapshot import SnapshotRepository
from agent.planning.graph import run_planning
from agent.planning.runtime import BudgetLimits, RequestRuntime
from agent.planning.schemas import DetailedPlanningOutput
from agent.planning.servings import ANALYSIS_CACHE
from agent.tests.test_planning_phase2_parallel import KARAAGE, karaage_proposal
from agent.tests.test_planning_phase2_refinement import Scripted
from playground import planning_replay
from playground.cooking_adapter import CookingTestAdapter
from playground.cooking_panel import live_context
from playground.user_flow_panel import resource_questions


@pytest.fixture(autouse=True)
def fresh_cache():
    ANALYSIS_CACHE.clear()
    yield
    ANALYSIS_CACHE.clear()


def plan_with_context(tool_capacities=None):
    runtime = RequestRuntime(llm=Scripted(karaage_proposal()), limits=BudgetLimits(
        llm_calls=2, recipe_calls=2, evidence_calls=0, retries=0, search_calls=0, extract_calls=0, documents=0))
    request = {'recipe_ids': [KARAAGE], 'servings': 2, 'preferences': {}, 'appliance_ids': [], 'guide_mode': 'detailed',
               'auto_generate': True, 'base_servings': {},
               **({'context': {'tool_capacities': tool_capacities}} if tool_capacities else {})}
    plan, trace = run_planning(request, repository=SnapshotRepository(), runtime=runtime)
    return DetailedPlanningOutput(plan=plan, plan_status=plan.plan_status, task_drafts=[],
                                  execution_trace=trace).model_dump(mode='json')


def together(out):
    """Every set of two or more tasks that were active at once while the STEP 5 drive cooks the plan."""
    from agent.planning.evaluation.step5_eval import simulate
    seen, original = [], CookingTestAdapter.view

    def view(self):
        shown = original(self)
        seen.append(tuple(x['task_id'].split(':')[-1] for x in shown['current_actions']))
        return shown
    CookingTestAdapter.view = view
    try:
        result = simulate(out)
    finally:
        CookingTestAdapter.view = original
    return result.get('finished'), sorted({s for s in seen if len(s) >= 2})


def test_unconfirmed_bowls_ask_the_count_and_cook_one_at_a_time():
    out = plan_with_context()
    questions, confirmed = resource_questions(out)
    assert [(q['resource_id'], q['needed']) for q in questions] == [('tool:bowl', 3)] and confirmed == {}
    assert live_context(out)['capacities'].get('tool:bowl') is None
    finished, overlaps = together(out)
    assert finished and overlaps == []


def test_confirmed_bowls_reach_cooking_and_the_rest_runs_with_the_egg_prep():
    out = plan_with_context({'tool:bowl': 2})
    questions, confirmed = resource_questions(out)
    # Two bowls already allow the egg prep; the plan still says how many would let more steps join.
    assert confirmed == {'tool:bowl': 2} and all(q['confirmed'] == 2 for q in questions)
    assert live_context(out)['capacities']['tool:bowl'] == 2
    finished, overlaps = together(out)
    assert finished and ('t5', 't6') in overlaps


def test_all_needed_bowls_leave_no_question():
    out = plan_with_context({'tool:bowl': 3})
    questions, confirmed = resource_questions(out)
    assert questions == [] and confirmed == {'tool:bowl': 3}
    finished, overlaps = together(out)
    assert finished and overlaps and all(len(s) >= 2 for s in overlaps)


def test_short_bowl_count_stays_sequential():
    out = plan_with_context({'tool:bowl': 1})
    finished, overlaps = together(out)
    assert finished and overlaps == []


def test_request_carries_the_confirmed_count_in_the_agent_context():
    from playground.test_users import user_context
    request = planning_replay.request_for(KARAAGE, 2, user_context('A'), tool_capacities={'tool:bowl': 3})
    assert request['context']['tool_capacities'] == {'tool:bowl': 3}
    assert 'tool_capacities' not in (planning_replay.request_for(KARAAGE, 2, user_context('D')).get('context') or {})

"""Phase 2 TASK-7: D-001/D-002 safety regression, source-only preview risk terms, current policy limits."""
from agent.planning.evaluation.snapshot import SnapshotRepository
from agent.planning.graph import run_planning
from agent.planning.recovery import source_only_proposal
from agent.planning.runtime import BudgetLimits, ExternalFailure, RequestRuntime
from agent.planning.servings import ANALYSIS_CACHE
from agent.tests.test_planning_phase2_refinement import RID, Scripted, plan_with, recorded_proposal

import pytest


@pytest.fixture(autouse=True)
def fresh_cache():
    ANALYSIS_CACHE.clear()
    yield
    ANALYSIS_CACHE.clear()


def gate(plan):
    return [t for t in plan.cooking_tasks if t.task_id.endswith('safety-core-temperature')]


def test_karaage_doneness_gate_stays_a_user_confirmation_without_measurement():
    """D-001/D-002 regression after the phase 2 changes (servings, preview, in-recipe parallel, preferences)."""
    plan, analysis = plan_with(Scripted(recorded_proposal()))
    gates = gate(plan)
    assert plan.plan_status == 'READY' and len(gates) == 1
    g = gates[0]
    detail = analysis['tasks'][g.task_id]
    reqs = detail['safety_requirements']
    # D-002: a user doneness confirmation; D-001: no thermometer reading is required.
    assert reqs and all(r['kind'] == 'DONENESS_CONFIRMATION' and r['user_confirmation_required']
                        and r['measurement_required'] is False for r in reqs)
    assert '속까지' in g.instruction
    # Every heating task precedes the gate and nothing is served before it.
    cooks = [k for k, v in analysis['tasks'].items() if v.get('action') == 'COOK']
    assert set(cooks) <= set(g.depends_on) or all(any(c in t.depends_on for t in plan.cooking_tasks) for c in cooks)
    serves = [t for t in plan.cooking_tasks if analysis['tasks'].get(t.task_id, {}).get('action') == 'SERVE']
    assert all(g.task_id in t.depends_on for t in serves)


def test_source_only_preview_counts_raw_seafood_named_only_in_a_step():
    import json
    from pathlib import Path
    p = Path(__file__).resolve().parents[1] / 'planning/evaluation/data/recipes/FS-3171-v1.json'
    original = json.loads(p.read_text(encoding='utf-8'))['recipe']
    proposal = source_only_proposal(original)
    names = [x.name for x in proposal.extra_ingredients]
    assert names == ['오징어']
    assert proposal.extra_ingredients[0].amount_text is None
    assert 'extra-1' in proposal.tasks[1].ingredient_keys


def test_risk_terms_ignore_seasonings_and_other_words():
    original = {'recipe_id': 'x', 'ingredients': [{'key': 'i1', 'name': '두부'}],
                'steps': [{'instruction': '두부를 동그랗게 굴려 굴소스와 새우젓으로 간한다.'}]}
    assert source_only_proposal(original).extra_ingredients == []


def test_source_only_preview_of_a_raw_seafood_recipe_keeps_the_gate_and_cannot_start():
    runtime = RequestRuntime(llm=Scripted(ExternalFailure('LLM_TIMEOUT_OR_CONNECTION', transient=True)),
                             limits=BudgetLimits(llm_calls=2, recipe_calls=2, evidence_calls=0, retries=0,
                                                 search_calls=0, extract_calls=0, documents=0))
    request = {'recipe_ids': ['FS-3171-v1'], 'servings': 2, 'preferences': {}, 'appliance_ids': [], 'guide_mode': 'detailed',
               'auto_generate': True, 'base_servings': {}}
    plan, _ = run_planning(request, repository=SnapshotRepository(), runtime=runtime)
    assert plan.plan_status != 'READY' and not plan.execution_ready
    assert gate(plan)
    assert 'SOURCE_ONLY_PREVIEW' in {i.code for i in plan.validation_issues}


def test_eggs_are_outside_the_current_core_temperature_rule():
    """Recorded as a policy gap (report only). Changing it is a safety-policy change that needs approval."""
    from agent.planning.autogen import risk_rule
    assert risk_rule({'ingredients': [{'name': '계란'}, {'name': '우유'}]}) is None
    assert risk_rule({'ingredients': [{'name': '달걀'}]}) is None

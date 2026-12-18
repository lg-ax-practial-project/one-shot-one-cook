"""STEP 5 TASK 5: approval-gated Mock oven settings from real (replayed) generated plans.
No paid call, no DB, never a device. Users follow the playground test users A-D."""
from pathlib import Path

import pytest

from agent.planning.evaluation.recorder import ReplayProvider
from agent.planning.evaluation.snapshot import SnapshotRepository
from agent.planning.graph import run_planning
from agent.planning.runtime import BudgetLimits, RequestRuntime
from agent.planning.schemas import DetailedPlanningOutput
from agent.planning.servings import ANALYSIS_CACHE

RECORDINGS = Path(__file__).resolve().parents[1] / 'planning' / 'evaluation' / 'data' / 'recordings' / 'final-20261211.jsonl'
USERS = {'A': ['BEF3WBQT'], 'B': ['MLJ39KR'], 'C': ['BEF3WBQT', 'MLJ39KR'], 'D': []}
SALMON, BREAD, CURRY, KARAAGE = 'FS-571-v1', 'FS-3184-v1', 'MF-8-v1', 'maff-chicken-karaage-v1'


@pytest.fixture(autouse=True)
def environment(monkeypatch):
    # These recorded plans pin the official-guide-only settings; approved F16 similar rules are tested separately.
    from agent.planning.appliance import guidance
    monkeypatch.setattr(guidance, 'approved_similar_rules', lambda path=None: ())
    monkeypatch.setenv('APP_ENV', 'test')
    monkeypatch.setenv('COOKING_ENGINE', 'graph')
    ANALYSIS_CACHE.clear()
    yield
    ANALYSIS_CACHE.clear()


def registered_ids(user):
    return {'catalog:' + m: 'reg-' + m.lower() for m in USERS[user]}


def plan(rid, user, registered=True):
    ids = ['catalog:' + m for m in USERS[user]]
    request = {'recipe_ids': [rid], 'servings': 2, 'preferences': {}, 'appliance_ids': ids, 'guide_mode': 'detailed',
               'auto_generate': True}
    if registered and ids:
        request['context'] = {'registered_appliances': registered_ids(user)}
    runtime = RequestRuntime(llm=ReplayProvider([RECORDINGS], 'gpt-6.1-terra', allow_loose=True),
                             limits=BudgetLimits(llm_calls=2, recipe_calls=2, evidence_calls=0, retries=0,
                                                 search_calls=0, extract_calls=0, documents=0))
    result, trace = run_planning(request, data_mode='live', repository=SnapshotRepository(), runtime=runtime)
    return DetailedPlanningOutput(plan=result, plan_status=result.plan_status, task_drafts=[], execution_trace=trace)


@pytest.mark.parametrize('rid,task,value', [(SALMON, 't8', 200), (BREAD, 't11', 180)])
@pytest.mark.parametrize('user', ['B', 'C'])
def test_registered_oven_owner_gets_one_verified_setting_linked_to_the_oven_task(rid, task, value, user):
    out = plan(rid, user)
    assert out.plan_status == 'READY' and not out.plan.validation_issues
    [setting] = ovens(out)
    key = rid + ':' + task
    assert setting.task_ids == [key] and setting.appliance_id == 'reg-mlj39kr' and setting.model_code == 'MLJ39KR'
    assert setting.selection_origin == 'registered' and setting.validation_status == 'VERIFIED'
    assert setting.final_setting == {'temperature_c': value}  # temperature only: time/preheat are not confirmed
    assert setting.execution_type == 'manual' and setting.requires_user_approval and setting.source_refs
    assert setting.calculation_trace[0]['source_c'] == value
    linked = next(t for t in out.plan.cooking_tasks if t.task_id == key)
    assert linked.appliance_setting_ref == setting.setting_id
    assert linked.required_resources['appliance:reg-mlj39kr:device'] == 1


@pytest.mark.parametrize('rid', [SALMON, BREAD, CURRY, KARAAGE])
@pytest.mark.parametrize('user', ['A', 'D'])
def test_users_without_an_oven_never_get_an_oven_setting(rid, user):
    out = plan(rid, user)
    assert ovens(out) == []
    guidance = (out.plan.recipe_analysis[0].get('appliance_guidance') or {}).get('tasks', {})
    assert all(g.get('model_code') in (None, *USERS[user]) for g in guidance.values())


def ovens(out):
    return [s for s in out.plan.appliance_settings if 'induction-level-' not in s.setting_id]


@pytest.mark.parametrize('rid', [CURRY, KARAAGE])
def test_stovetop_ranges_stay_guidance_and_never_become_a_setting(rid):
    out = plan(rid, 'C')
    # Hotfix v4 T5: a stovetop range becomes at most the approval-gated default proposal (start of the official
    # usage range, labelled as such), never a free value.
    assert ovens(out) == []
    for setting in out.plan.appliance_settings:
        assert setting.candidate_setting['origin'] == 'OFFICIAL_RANGE_START' and setting.requires_user_approval
        assert setting.final_setting['heat_level'] == setting.source_setting['level_min']
    guidance = out.plan.recipe_analysis[0]['appliance_guidance']['tasks']
    assert guidance and all(g['kind'] == 'STOVETOP' and g['execution']['device_command'] is None for g in guidance.values())


def test_catalog_selection_without_backend_ownership_gives_guidance_only():
    out = plan(SALMON, 'B', registered=False)
    assert out.plan.appliance_settings == []
    oven = out.plan.recipe_analysis[0]['appliance_guidance']['tasks'][SALMON + ':t8']
    assert oven['kind'] == 'OVEN' and oven['temperature']['value_c'] == 200


def test_unconfirmed_temperature_is_never_turned_into_a_setting():
    from agent.planning.appliance.guidance import registered_oven_settings
    out = plan(SALMON, 'B', registered=False)
    bundle = out.plan.recipe_analysis[0]['appliance_guidance']
    oven = bundle['tasks'][SALMON + ':t8']
    oven['temperature'] = {**oven['temperature'], 'value_c': 170, 'status': 'MANUAL_GUIDANCE'}
    assert registered_oven_settings(bundle, out.plan.cooking_tasks, registered_ids('B')) == []


def test_registered_mapping_must_name_selected_appliances():
    from agent.planning.schemas import PlanningRequest
    with pytest.raises(ValueError):
        PlanningRequest.model_validate({'recipe_ids': [SALMON], 'servings': 2, 'appliance_ids': ['catalog:BEF3WBQT'],
                                        'auto_generate': True,
                                        'context': {'registered_appliances': {'catalog:MLJ39KR': 'reg-x'}}})


def cooking(out):
    from app.services.agent_cooking import agent_plan, context_for
    from playground.cooking_adapter import CookingTestAdapter
    data = agent_plan(out.model_dump(mode='json'))
    adapter = CookingTestAdapter({'session_id': 's', 'plan_id': 'p', 'plan_version': 0, 'plan': data,
                                  'context': context_for(data)})
    adapter.start()
    return adapter


def finish_until(adapter, key):
    """Complete every task before `key` (no appliance on them)."""
    while True:
        view = adapter.view()
        startable = [x['task_id'] for x in view['upcoming_steps'] if x['can_start'] and x['task_id'] != key]
        if startable:
            assert adapter.send('task_started', startable[0])['event_result']['status'] == 'ACCEPTED'
            continue
        current = view['current_actions']
        if not current:
            return
        row = current[0]
        for check in row['pending_checks']:
            if check['check_type'] != 'OPTIONAL_VISION':
                adapter.send('check_confirmed', row['task_id'], check_id=check['check_id'], user_confirmed=True)
        assert adapter.send('task_completed', row['task_id'], user_confirmed=True)['event_result']['status'] == 'ACCEPTED'


def test_cooking_sends_one_mock_command_only_after_approval_and_finishes():
    out = plan(SALMON, 'B')
    key = SALMON + ':t8'
    adapter = cooking(out)
    finish_until(adapter, key)
    assert adapter.outbox == {}  # nothing before approval
    assert adapter.send('task_started', key)['event_result']['code'] == 'SETTINGS_NOT_APPLIED'
    assert adapter.send('appliance_approved', key)['event_result']['status'] == 'ACCEPTED'
    assert len(adapter.outbox) == 1
    [item] = adapter.outbox.values()
    assert item['command']['settings']['temperature_c'] in (200, '200') and item['command']['appliance_id'] == 'reg-mlj39kr'
    assert item['command']['transport'] == 'MOCK' and item['command']['remote_start'] is False
    assert adapter.send('appliance_approved', key)['event_result']['code'] == 'APPROVAL_ALREADY_DECIDED'
    assert len(adapter.outbox) == 1  # no duplicate command
    adapter.dispatch_mock_outbox()
    command = adapter.progress(key)['appliance']['command_id']
    assert adapter.send('appliance_status', key, trusted=True, command_id=command,
                        appliance_status='settings_applied')['event_result']['status'] == 'ACCEPTED'
    assert adapter.send('task_started', key)['event_result']['status'] == 'ACCEPTED'
    assert adapter.send('appliance_started', key, user_confirmed=True)['event_result']['status'] == 'ACCEPTED'
    adapter.send('appliance_status', key, trusted=True, command_id=command, appliance_status='finished')
    for check in adapter.progress(key)['checks']:
        if check['check_status'] == 'PENDING_CONFIRMATION':
            adapter.send('check_confirmed', key, check_id=check['check_id'], user_confirmed=True)
    assert adapter.send('task_completed', key, user_confirmed=True)['event_result']['status'] == 'ACCEPTED'
    finish_until(adapter, None)
    assert adapter.state['session_status'] == 'finished' and len(adapter.outbox) == 1


def test_rejecting_the_setting_sends_nothing_and_switches_to_manual():
    out = plan(BREAD, 'C')
    key = BREAD + ':t11'
    adapter = cooking(out)
    finish_until(adapter, key)
    result = adapter.send('appliance_rejected', key)
    # Hotfix v4 U5: rejection -> manual cooking with the plan's VERIFIED setting (no Mock command).
    assert result['event_result']['code'] == 'APPLIANCE_REJECTED_MANUAL'
    assert adapter.outbox == {}
    assert adapter.send('appliance_approved', key)['event_result']['code'] == 'APPROVAL_ALREADY_DECIDED'
    assert adapter.outbox == {}

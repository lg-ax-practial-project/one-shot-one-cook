"""Hotfix v4 T4/U5: Cooking buttons always say why, and a rejected Mock setting continues as manual cooking."""
from datetime import datetime, timezone

import pytest

from agent.tests.fixtures.ready_plans.factory import build_test_case
from agent.tests.test_cooking_engine import adapter
from playground.cooking_adapter import CookingTestAdapter, TestClock
from playground.cooking_feedback import explain, feedback


@pytest.fixture(autouse=True)
def graph_environment(monkeypatch):
    monkeypatch.setenv('APP_ENV', 'test')
    monkeypatch.setenv('COOKING_ENGINE', 'graph')


def row(response, key):
    return next(r for r in response['upcoming_steps'] + response['current_actions'] if r['task_id'] == key)


def test_waiting_step_says_approval_is_needed():
    a = adapter('F2')
    key = a.state['tasks'][0]['task_id']
    r = row(a.last_response, key)
    assert r['can_start'] is False and r['blocked_by'] is None
    assert r['wait_reason'] == 'APPROVAL_REQUIRED'
    assert '승인' in explain(r['wait_reason'])[0]


def test_rejected_setting_continues_as_manual_cooking_without_commands():
    a = adapter('F2')
    key = a.state['tasks'][0]['task_id']
    rej = a.send('appliance_rejected', key)
    assert rej['event_result']['code'] == 'APPLIANCE_REJECTED_MANUAL'
    guidance = row(rej, key)['manual_guidance']
    assert guidance and '직접' in guidance
    assert row(rej, key)['can_start'] is True
    started = a.send('task_started', key)
    assert started['event_result']['status'] == 'ACCEPTED'
    assert a.progress(key)['state'] == 'active' and a.progress(key)['started_at'] is not None
    assert row(started, key)['manual_guidance'] == guidance
    assert a.outbox == {} and started['proposed_commands'] == []


def test_manual_guidance_uses_only_plan_setting_values():
    case = build_test_case('F2')
    setting = case['plan']['plan']['appliance_settings'][0]['final_setting']
    a = CookingTestAdapter(case, clock=TestClock(datetime(2026, 12, 5, tzinfo=timezone.utc)))
    a.start()
    key = a.state['tasks'][0]['task_id']
    guidance = row(a.send('appliance_rejected', key), key)['manual_guidance']
    if setting.get('temperature_c'):
        assert f"{setting['temperature_c']}℃" in guidance


def test_reviewed_policy_alternative_wins():
    case = build_test_case('F2')
    case['plan']['plan']['recipes'][0]['cooking']['task_policies']['heat-a'].update(
        manual_alternative='검증된 프라이팬 중불 5분 수동 조리로 진행하세요.', manual_alternative_verified=True)
    a = CookingTestAdapter(case, clock=TestClock(datetime(2026, 12, 5, tzinfo=timezone.utc)))
    a.start()
    key = a.state['tasks'][0]['task_id']
    assert row(a.send('appliance_rejected', key), key)['manual_guidance'].startswith('검증된 프라이팬')


def test_rejected_button_result_is_shown_next_to_the_step():
    a = adapter('F2')
    key = a.state['tasks'][0]['task_id']
    res = a.send('task_started', key)
    assert res['event_result']['status'] == 'REJECTED'
    fb = feedback(res, key)
    assert fb['level'] == 'error' and fb['task_id'] == key
    assert '설정' in fb['text']


def test_unknown_code_stays_visible():
    assert 'SOMETHING_NEW' in explain('SOMETHING_NEW')[0]
    assert feedback(None, 'k', error='DEPENDENCY_UNMET')['level'] == 'error'

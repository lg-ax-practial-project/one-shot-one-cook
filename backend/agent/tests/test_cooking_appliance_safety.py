from copy import deepcopy
from datetime import datetime, timezone
import httpx
import pytest
from pydantic import ValidationError

from agent.cooking.dialogue import answer_question
from agent.cooking.engine import code_message
from agent.cooking.schemas import Command
from agent.tests.fixtures.ready_plans.factory import build_test_case
from agent.tests.test_cooking_engine import adapter, start_task, complete_task
from playground.cooking_adapter import CookingTestAdapter, TestClock


@pytest.fixture(autouse=True)
def graph_environment(monkeypatch):
    monkeypatch.setenv('APP_ENV', 'test')
    monkeypatch.setenv('COOKING_ENGINE', 'graph')


class NoProvider:
    def ask(self, *args, **kwargs):
        raise AssertionError('LLM must not be called for fixed NEXT_STEP answers')


def ask_dialogue(a, question):
    data = {**deepcopy(a.case), 'plan_version': a.state['plan_version'],
            'state': deepcopy(a.state), 'question': question}
    result = answer_question(data, clock=a.clock, allow_test_fixture=True, provider=NoProvider())
    assert result['external_api_calls'] == 0 and result['state_changed'] is False
    return result


def ask_next(a):
    return ask_dialogue(a, '다음에는 뭐 해?')


# (1) Appliance settings from Planning are preserved unchanged by Cooking.
def test_planning_appliance_settings_preserved_unchanged():
    a = adapter('F4')
    expected = {s['setting_id']: s['final_setting'] for s in a.case['plan']['plan']['appliance_settings']}
    approvals = {p['setting_id']: p for p in a.last_response['pending_approvals']}
    assert set(approvals) == set(expected)
    for setting_id, setting in expected.items():
        assert approvals[setting_id]['setting'] == setting
        assert approvals[setting_id]['transport'] == 'MOCK'
        assert approvals[setting_id]['remote_start'] is False

    for task in a.state['tasks']:
        if task['task_id'].endswith(':heat-a'):
            ref = next(t['appliance_setting_ref'] for t in a.case['plan']['plan']['cooking_tasks']
                       if t['task_id'] == task['task_id'])
            res = a.send('appliance_approved', task['task_id'])
            assert res['event_result']['status'] == 'ACCEPTED'
            assert res['proposed_commands'][0]['type'] == 'APPLY_SETTINGS'
            assert res['proposed_commands'][0]['settings'] == expected[ref]

    tampered = adapter('F2')
    key = tampered.state['tasks'][0]['task_id']
    tampered.case['plan']['plan']['appliance_settings'][0]['final_setting']['temperature_c'] = '150'
    assert tampered.send('appliance_approved', key)['event_result']['code'] == 'PLAN_SNAPSHOT_CHANGED'


# (2) Explicit user approval is required, rejection is handled safely, and approval != heating start.
def test_explicit_approval_is_distinct_from_heating_start_and_supports_rejection():
    a = adapter('F2')
    key = a.state['tasks'][0]['task_id']
    approved = a.send('appliance_approved', key)
    assert approved['event_result']['status'] == 'ACCEPTED'
    assert a.progress(key)['appliance']['settings_status'] == 'requested'
    assert a.progress(key)['started_at'] is None

    a.dispatch_mock_outbox()
    cmd = a.progress(key)['appliance']['command_id']
    assert a.send('appliance_status', key, trusted=True, command_id=cmd,
                  appliance_status='settings_applied')['event_result']['status'] == 'ACCEPTED'
    assert a.progress(key)['started_at'] is None

    started = a.send('task_started', key)
    assert started['event_result']['status'] == 'ACCEPTED'
    assert a.progress(key)['state'] == 'active'
    assert a.progress(key)['started_at'] is None
    assert started['current_actions'][0]['awaiting_manual_start'] is True
    assert any('설정 승인은 가열 시작이 아닙니다' in n for n in started['notices'])

    unconfirmed = a.send('appliance_started', key, user_confirmed=False)
    assert unconfirmed['event_result']['status'] == 'REJECTED'
    assert unconfirmed['event_result']['code'] == 'USER_START_CONFIRMATION_REQUIRED'
    assert a.progress(key)['started_at'] is None

    confirmed = a.send('appliance_started', key, user_confirmed=True)
    assert confirmed['event_result']['status'] == 'ACCEPTED'
    assert a.progress(key)['started_at'] is not None

    b = adapter('F2')
    heat_a = b.state['tasks'][0]['task_id']
    rej = b.send('appliance_rejected', heat_a)
    assert rej['event_result']['status'] == 'ACCEPTED'
    # Hotfix v4 U5: a rejected Mock setting switches to manual cooking with the plan's VERIFIED setting.
    assert rej['event_result']['code'] == 'APPLIANCE_REJECTED_MANUAL'
    assert rej['proposed_commands'] == []
    assert any('직접 조리' in n for n in rej['notices'])
    assert b.progress(heat_a)['appliance']['approval'] == 'rejected'
    assert b.progress(heat_a)['state'] == 'pending'
    assert b.send('appliance_approved', heat_a)['event_result']['code'] == 'APPROVAL_ALREADY_DECIDED'
    manual = b.send('task_started', heat_a)
    assert manual['event_result']['status'] == 'ACCEPTED' and manual['proposed_commands'] == []
    assert b.outbox == {}

    case = build_test_case('F2')
    case['plan']['plan']['recipes'][0]['cooking']['task_policies']['heat-a'].update(
        manual_alternative='검증된 프라이팬 중불 5분 수동 조리로 진행하세요.',
        manual_alternative_verified=True,
    )
    c = CookingTestAdapter(case, clock=TestClock(datetime(2026, 12, 5, tzinfo=timezone.utc)))
    c.start()
    alt_rej = c.send('appliance_rejected', c.state['tasks'][0]['task_id'])
    assert any('프라이팬 중불 5분 수동 조리' in n for n in alt_rej['notices'])


# (3) Start requests before approval or settings application are blocked.
def test_start_requests_blocked_before_approval_and_settings_applied():
    a = adapter('F2')
    key = a.state['tasks'][0]['task_id']
    assert any(r['task_id'] == key and r['can_start'] is False for r in a.last_response['upcoming_steps'])
    assert a.send('appliance_started', key, user_confirmed=True)['event_result']['code'] == 'TASK_NOT_ACTIVE'
    assert a.send('task_started', key)['event_result']['code'] == 'SETTINGS_NOT_APPLIED'

    assert a.send('appliance_approved', key)['event_result']['status'] == 'ACCEPTED'
    assert a.progress(key)['appliance']['settings_status'] == 'requested'
    assert a.send('task_started', key)['event_result']['code'] == 'SETTINGS_NOT_APPLIED'
    assert a.progress(key)['state'] == 'pending'


# (4) Sending settings produces a Mock command only (no remote start).
def test_sending_settings_produces_mock_command_only_without_remote_start():
    a = adapter('F2')
    key = a.state['tasks'][0]['task_id']
    event = a.make_event('appliance_approved', key)
    res = a.send_event(event)
    assert res['event_result']['status'] == 'ACCEPTED'
    assert len(res['proposed_commands']) == 1
    cmd = res['proposed_commands'][0]
    assert cmd['type'] == 'APPLY_SETTINGS'
    assert cmd['transport'] == 'MOCK'
    assert cmd['remote_start'] is False

    a.dispatch_mock_outbox()
    assert len(a.outbox) == 1
    assert next(iter(a.outbox.values()))['attempts'] == 1

    dup = a.send_event(event)
    assert dup['event_result']['status'] == 'DUPLICATE'
    assert dup['proposed_commands'] == []
    assert len(a.outbox) == 1
    assert a.send('appliance_approved', key)['event_result']['code'] == 'APPROVAL_ALREADY_DECIDED'

    with pytest.raises(ValidationError):
        Command.model_validate({**cmd, 'remote_start': True})
    with pytest.raises(ValidationError):
        Command.model_validate({**cmd, 'transport': 'THINQ'})


# (5) Appliance status reporting is distinguished from real ThinQ lookup and requires no network.
def test_appliance_status_reporting_distinguished_from_thinq_and_no_network(monkeypatch):
    monkeypatch.setattr(httpx.Client, 'request', lambda *args, **kwargs: pytest.fail('No ThinQ/network call allowed'))
    a = adapter('F4')
    key = 'fixture-oven-plan:heat-a'
    start_task(a, key)
    cmd = a.progress(key)['appliance']['command_id']

    assert a.send('appliance_status', key, trusted=False, command_id=cmd,
                  appliance_status='running')['event_result']['code'] == 'DEVICE_EVENT_UNTRUSTED'
    assert a.send('appliance_status', key, trusted=True, command_id='wrong-cmd',
                  appliance_status='running')['event_result']['code'] == 'COMMAND_ID_MISMATCH'

    running = a.send('appliance_status', key, trusted=True, command_id=cmd, appliance_status='running')
    assert running['event_result']['status'] == 'ACCEPTED'
    assert a.progress(key)['appliance']['device_status'] == 'running'
    assert any('확정하지 않습니다' in n for n in running['notices'])
    assert a.progress(key)['state'] == 'active'

    finished = a.send('appliance_status', key, trusted=True, command_id=cmd, appliance_status='finished')
    assert finished['event_result']['status'] == 'ACCEPTED'
    assert a.progress(key)['appliance']['device_status'] == 'finished'
    assert any('확정하지 않습니다' in n for n in finished['notices'])
    assert a.progress(key)['state'] == 'active'
    assert a.state['session_status'] == 'cooking'


# (6a) settings_failed guides the user, shows SETTINGS_FAILED, keeps re-approval blocked, and frees shared appliance.
def test_settings_failed_blocks_task_and_guides_user():
    a = adapter('F2')
    heat_a, heat_b = [t['task_id'] for t in a.state['tasks']]
    assert a.send('appliance_approved', heat_a)['event_result']['status'] == 'ACCEPTED'
    cmd = a.progress(heat_a)['appliance']['command_id']

    failed = a.send('appliance_status', heat_a, trusted=True, command_id=cmd, appliance_status='settings_failed')
    assert failed['event_result']['status'] == 'ACCEPTED'
    assert a.progress(heat_a)['appliance']['settings_status'] == 'failed'
    assert any('적용되지 않았' in n and '가열도 시작되지 않았' in n and '재계획' in n for n in failed['notices'])

    row_a = next(r for r in failed['upcoming_steps'] if r['task_id'] == heat_a)
    assert row_a['can_start'] is False and row_a['blocked_by'] == 'SETTINGS_FAILED'
    assert not code_message('SETTINGS_FAILED').startswith('처리 결과 코드')
    assert a.send('appliance_approved', heat_a)['event_result']['code'] == 'APPROVAL_ALREADY_DECIDED'
    assert a.send('task_started', heat_a)['event_result']['code'] == 'SETTINGS_NOT_APPLIED'

    # Planning orders tasks that share an appliance, so the dependent task stays blocked and the user replans.
    row_b = next(r for r in failed['upcoming_steps'] if r['task_id'] == heat_b)
    assert row_b['blocked_by'] == 'DEPENDENCY_UNMET' and row_b['can_start'] is False
    assert a.send('task_started', heat_b)['event_result']['code'] == 'DEPENDENCY_UNMET'

    case = build_test_case('F4')
    case['plan']['plan']['recipes'][0]['cooking']['task_policies']['heat-a'].update(
        manual_alternative='오븐 대신 프라이팬 중불 5분 수동 조리를 사용하세요.',
        manual_alternative_verified=True,
    )
    b = CookingTestAdapter(case, clock=TestClock(datetime(2026, 12, 5, tzinfo=timezone.utc)))
    b.start()
    oven_a, oven_b = 'fixture-oven-plan:heat-a', 'fixture-oven-plan:heat-b'
    assert b.send('appliance_approved', oven_a)['event_result']['status'] == 'ACCEPTED'
    cmd2 = b.progress(oven_a)['appliance']['command_id']
    res2 = b.send('appliance_status', oven_a, trusted=True, command_id=cmd2, appliance_status='settings_failed')
    assert any('적용되지 않았' in n and '가열도 시작되지 않았' in n and '프라이팬 중불 5분' in n for n in res2['notices'])
    oven_b_row = next(r for r in res2['upcoming_steps'] if r['task_id'] == oven_b)
    assert oven_b_row['blocked_by'] == 'DEPENDENCY_UNMET'


# (6b) stopped emits an abnormal-stop notice and still requires user confirmation and safety rules.
def test_stopped_emits_notice_and_requires_user_confirmation_and_safety_minimum():
    a = adapter('F2')
    key = a.state['tasks'][0]['task_id']
    start_task(a, key)
    cmd = a.progress(key)['appliance']['command_id']

    stopped = a.send('appliance_status', key, trusted=True, command_id=cmd, appliance_status='stopped')
    assert stopped['event_result']['status'] == 'ACCEPTED'
    assert a.progress(key)['appliance']['device_status'] == 'stopped'
    assert any('확정하지 않습니다' in n for n in stopped['notices'])
    assert any('정지' in n and '직접 확인' in n for n in stopped['notices'])
    assert a.send('task_completed', key, user_confirmed=False)['event_result']['code'] == 'USER_COMPLETION_REQUIRED'
    assert a.send('task_completed', key, user_confirmed=True)['event_result']['status'] == 'ACCEPTED'

    case = build_test_case('F2')
    case['plan']['plan']['recipes'][0]['cooking']['task_policies']['heat-a'].update(
        min_elapsed_sec=30,
        confirmation='USER_CONFIRMATION',
        confirmation_code='TEST_DEVICE_STOP_CHECK',
        confirmation_instruction='기기 정지 후 음식 상태를 직접 확인합니다.',
    )
    b = CookingTestAdapter(case, clock=TestClock(datetime(2026, 12, 5, tzinfo=timezone.utc)))
    b.start()
    k2 = b.state['tasks'][0]['task_id']
    start_task(b, k2)
    c2 = b.progress(k2)['appliance']['command_id']
    b.send('appliance_status', k2, trusted=True, command_id=c2, appliance_status='stopped')
    assert b.send('task_completed', k2, user_confirmed=True)['event_result']['code'] == 'SAFETY_MINIMUM_UNMET'
    b.clock.advance(30)
    assert b.send('task_completed', k2, user_confirmed=True)['event_result']['code'] == 'CONFIRMATION_REQUIRED'
    chk = next(c for c in b.progress(k2)['checks'] if c['check_status'] == 'PENDING_CONFIRMATION')
    assert b.send('check_confirmed', k2, check_id=chk['check_id'], user_confirmed=True)['event_result']['status'] == 'ACCEPTED'
    assert b.send('task_completed', k2, user_confirmed=True)['event_result']['status'] == 'ACCEPTED'


# (6c) unknown emits a direct-check notice and blocks completion when finish is required.
def test_unknown_emits_notice_and_blocks_completion():
    a = adapter('F2')
    key = a.state['tasks'][0]['task_id']
    start_task(a, key)
    cmd = a.progress(key)['appliance']['command_id']
    a.send('appliance_status', key, trusted=True, command_id=cmd, appliance_status='running')

    unk = a.send('appliance_status', key, trusted=True, command_id=cmd, appliance_status='unknown')
    assert unk['event_result']['status'] == 'ACCEPTED'
    assert a.progress(key)['appliance']['device_status'] == 'unknown'
    assert any('확정하지 않습니다' in n for n in unk['notices'])
    assert any('확인할 수 없' in n and '직접 확인' in n for n in unk['notices'])
    assert a.send('task_completed', key, user_confirmed=True)['event_result']['code'] == 'APPLIANCE_END_UNCONFIRMED'

    a.send('appliance_status', key, trusted=True, command_id=cmd, appliance_status='finished')
    assert a.send('task_completed', key, user_confirmed=True)['event_result']['status'] == 'ACCEPTED'


# (7) Unmet required safety conditions block completion.
def test_unmet_required_safety_conditions_block_completion():
    a = adapter('F5')
    prep, wait = [t['task_id'] for t in a.state['tasks']]
    start_task(a, prep)
    complete_task(a, prep)
    start_task(a, wait)

    assert a.send('task_completed', wait, user_confirmed=True)['event_result']['code'] == 'SAFETY_MINIMUM_UNMET'
    a.clock.advance(30)
    assert a.send('task_completed', wait, user_confirmed=True)['event_result']['code'] == 'CONFIRMATION_REQUIRED'
    chk = next(c for c in a.progress(wait)['checks'] if c['check_type'] == 'SAFETY_REQUIRED')
    assert a.send('check_cancelled', wait, check_id=chk['check_id'])['event_result']['code'] == 'REQUIRED_CHECK_CANNOT_CANCEL'
    assert a.send('check_confirmed', wait, check_id=chk['check_id'], user_confirmed=True)['event_result']['status'] == 'ACCEPTED'
    assert a.send('task_completed', wait, user_confirmed=False)['event_result']['code'] == 'USER_COMPLETION_REQUIRED'
    assert a.send('task_completed', wait, user_confirmed=True)['event_result']['status'] == 'ACCEPTED'
    assert a.state['session_status'] == 'finished'

    b = adapter('F2')
    heat_a = b.state['tasks'][0]['task_id']
    assert b.send('appliance_approved', heat_a)['event_result']['status'] == 'ACCEPTED'
    b.dispatch_mock_outbox()
    cmd = b.progress(heat_a)['appliance']['command_id']
    assert b.send('appliance_status', heat_a, trusted=True, command_id=cmd,
                  appliance_status='settings_applied')['event_result']['status'] == 'ACCEPTED'
    assert b.send('task_started', heat_a)['event_result']['status'] == 'ACCEPTED'
    assert b.send('task_completed', heat_a, user_confirmed=True)['event_result']['code'] == 'APPLIANCE_START_UNCONFIRMED'


# (8) After an appliance task completes, the next task is guided in engine response and dialogue NEXT_STEP.
def test_next_appliance_task_guided_and_dialogue_next_wording():
    a = adapter('F2')
    heat_a, heat_b = [t['task_id'] for t in a.state['tasks']]

    initial_next = ask_next(a)
    assert initial_next['intent'] == 'NEXT_STEP' and initial_next['task_ids'] == [heat_a]
    assert '승인' in initial_next['answer'] and '먼저 끝내야' not in initial_next['answer']

    start_task(a, heat_a)
    assert a.send('appliance_approved', heat_b)['event_result']['code'] == 'DEPENDENCY_UNMET'
    b_busy = next(r for r in a.view()['upcoming_steps'] if r['task_id'] == heat_b)
    assert b_busy['blocked_by'] == 'DEPENDENCY_UNMET' and b_busy['can_start'] is False
    busy_next = ask_next(a)
    assert busy_next['task_ids'] == [heat_b] and '먼저 끝내야' in busy_next['answer']

    cmd_a = a.progress(heat_a)['appliance']['command_id']
    a.send('appliance_status', heat_a, trusted=True, command_id=cmd_a, appliance_status='finished')
    done_res = a.send('task_completed', heat_a, user_confirmed=True)
    assert done_res['event_result']['status'] == 'ACCEPTED'
    assert heat_a in done_res['completed_steps']
    b_next = next(r for r in done_res['upcoming_steps'] if r['task_id'] == heat_b)
    assert b_next['blocked_by'] is None and b_next['can_start'] is False
    assert [p['task_id'] for p in done_res['pending_approvals']] == [heat_b]

    approve_next = ask_next(a)
    assert approve_next['task_ids'] == [heat_b]
    assert '승인' in approve_next['answer'] and '먼저 끝내야' not in approve_next['answer']

    assert a.send('appliance_approved', heat_b)['event_result']['status'] == 'ACCEPTED'
    requested_next = ask_next(a)
    assert requested_next['task_ids'] == [heat_b] and '적용' in requested_next['answer']

    a.dispatch_mock_outbox()
    cmd_b = a.progress(heat_b)['appliance']['command_id']
    assert a.send('appliance_status', heat_b, trusted=True, command_id=cmd_b,
                  appliance_status='settings_applied')['event_result']['status'] == 'ACCEPTED'
    assert a.send('task_started', heat_b)['event_result']['status'] == 'ACCEPTED'
    assert a.send('appliance_started', heat_b, user_confirmed=True)['event_result']['status'] == 'ACCEPTED'
    complete_task(a, heat_b)
    assert a.state['session_status'] == 'finished'
    assert ask_next(a)['intent'] == 'SESSION_ENDED'

    b = adapter('F2')
    b_heat_a = b.state['tasks'][0]['task_id']
    assert b.send('appliance_approved', b_heat_a)['event_result']['status'] == 'ACCEPTED'
    b_cmd = b.progress(b_heat_a)['appliance']['command_id']
    assert b.send('appliance_status', b_heat_a, trusted=True, command_id=b_cmd,
                  appliance_status='settings_failed')['event_result']['status'] == 'ACCEPTED'
    failed_next = ask_next(b)
    assert failed_next['task_ids'] == [b_heat_a] and '실패' in failed_next['answer']


@pytest.mark.parametrize('end_status', ['finished', 'stopped'])
def test_done_suggestion_waits_for_required_appliance_end(end_status):
    a = adapter('F2')
    key = a.state['tasks'][0]['task_id']
    start_task(a, key)
    command = a.progress(key)['appliance']['command_id']
    for status in ['running', 'unknown', end_status]:
        event = a.send('appliance_status', key, trusted=True, command_id=command, appliance_status=status)
        assert event['event_result']['status'] == 'ACCEPTED'
        result = ask_dialogue(a, '다 했어')
        if status == end_status:
            assert result['suggested_event']['task_id'] == key
            assert a.send('task_completed', key, user_confirmed=True)['event_result']['status'] == 'ACCEPTED'
        else:
            assert result['suggested_event'] is None and '종료' in result['answer']


@pytest.mark.parametrize('rejected', [True, False])
@pytest.mark.parametrize('alternative', [None, '검증된 프라이팬 수동 조리를 사용하세요.'])
def test_next_uses_policy_alternative_or_replan(rejected, alternative):
    case = build_test_case('F2')
    if alternative:
        policy = case['plan']['plan']['recipes'][0]['cooking']['task_policies']['heat-a']
        policy.update(manual_alternative=alternative, manual_alternative_verified=True)
    a = CookingTestAdapter(case, clock=TestClock(datetime(2026, 12, 5, tzinfo=timezone.utc)))
    a.start()
    key = a.state['tasks'][0]['task_id']
    if rejected:
        event = a.send('appliance_rejected', key)
    else:
        a.send('appliance_approved', key)
        command = a.progress(key)['appliance']['command_id']
        event = a.send('appliance_status', key, trusted=True, command_id=command, appliance_status='settings_failed')
    assert event['event_result']['status'] == 'ACCEPTED'
    result = ask_next(a)
    assert result['task_ids'] == [key] and result['suggested_event'] is None
    if alternative:
        assert alternative in result['answer']
    elif rejected:
        # Hotfix v4 U5: manual cooking from the plan's VERIFIED setting, not a replan.
        assert '직접 조리' in result['answer'] and '재계획' not in result['answer']
    else:
        assert '재계획' in result['answer'] and '중단' in result['answer'] and '수동 대안' not in result['answer']

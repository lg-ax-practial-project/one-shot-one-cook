"""Final agent fixes TASK 4: whole-cooking elapsed time and each task's timer state, on a fake server clock.

Reproduces the "timer works, then does not" reports deterministically. Findings kept as tests:
- An appliance step is 'active' but no time counts until the device start is confirmed (started_at stays None).
  Before this change the only sign was elapsed_sec=None, which an app reads as a broken timer. It is now
  WAITING_APPLIANCE_START; the engine itself is unchanged.
- Steps without a source time have no timer (NO_TIMER), steps with one have a fixed duration: before, an AI
  estimate could give a timer on one run and none on the next (TASK 3).
- The session had no server elapsed time in the response; an app that counts from its own memory restarts at 0
  after reopening. session_started_at / session_elapsed_sec come from CookingState and never move.
"""
from datetime import datetime, timezone

import pytest

from agent.cooking.engine import session_clock
from agent.cooking.schemas import CookingState
from agent.tests.fixtures.ready_plans.factory import build_test_case
from playground.cooking_adapter import CookingTestAdapter, TestClock

T0 = datetime(2026, 12, 18, 3, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def graph_environment(monkeypatch):
    monkeypatch.setenv('APP_ENV', 'test'); monkeypatch.setenv('COOKING_ENGINE', 'graph')


def adapter(scenario):
    a = CookingTestAdapter(build_test_case(scenario), clock=TestClock(T0))
    a.start()
    return a


def timers(a):
    return {t['task_id']: t for t in a.last_response['task_timers']}


def ok(response):
    assert response['event_result']['status'] == 'ACCEPTED', response['event_result']
    return response


def test_session_clock_counts_from_the_server_start_and_never_resets():
    a = adapter('F1')
    first = a.last_response
    assert first['session_started_at'] == T0.isoformat() and first['session_elapsed_sec'] == 0
    assert first['session_ended_at'] is None
    a.clock.advance(90)
    ok(a.send('view_previous', 'fixture-prep-a:prep'))
    assert a.last_response['session_elapsed_sec'] == 90
    assert a.state['started_at'].startswith('2026-12-18T03:00:00')
    # reading the state again (a refresh) does not move the start
    assert a.view() and a.state['started_at'].startswith('2026-12-18T03:00:00')


def test_task_timer_states_through_a_step_with_a_source_time():
    a = adapter('F1')
    prep, wait = 'fixture-prep-a:prep', 'fixture-prep-a:wait'
    assert timers(a)[prep]['timer_status'] == 'NO_TIMER'          # no step time with a basis
    assert timers(a)[wait]['timer_status'] == 'NOT_STARTED' and timers(a)[wait]['timer_duration_sec'] == 5
    ok(a.send('task_started', prep)); a.clock.advance(20)
    ok(a.send('task_completed', prep, user_confirmed=True))
    done = timers(a)[prep]
    assert done['timer_status'] == 'DONE' and done['task_elapsed_sec'] == 20
    ok(a.send('task_started', wait))
    assert timers(a)[wait]['timer_status'] == 'RUNNING' and timers(a)[wait]['timer_remaining_sec'] == 5
    a.clock.advance(3); ok(a.send('view_previous', prep))
    assert timers(a)[wait]['timer_status'] == 'RUNNING' and timers(a)[wait]['task_elapsed_sec'] == 3
    assert timers(a)[prep]['task_elapsed_sec'] == 20              # a done task's time is frozen
    a.clock.advance(2); ok(a.send('view_previous', prep))
    assert timers(a)[wait]['timer_status'] == 'ELAPSED' and timers(a)[wait]['timer_remaining_sec'] == 0
    # the time reached is not completion: the task stays active until the user completes it
    assert a.progress(wait)['state'] == 'active'
    ok(a.send('timer_elapsed', wait))
    assert a.send('timer_elapsed', wait)['event_result']['code'] == 'TIMER_ALREADY_NOTIFIED'  # one reminder only
    assert a.progress(wait)['timer_notified'] is True


def test_duplicate_start_event_and_second_start_change_nothing():
    a = adapter('F1')
    prep = 'fixture-prep-a:prep'
    event = a.make_event('task_started', prep)
    ok(a.send_event(event)); started = a.progress(prep)['started_at']
    a.clock.advance(10)
    assert a.send_event(event)['event_result']['status'] == 'DUPLICATE'
    assert a.send('task_started', prep)['event_result']['code'] == 'TASK_ALREADY_STARTED'
    assert a.progress(prep)['started_at'] == started


def test_parallel_timers_do_not_touch_each_other():
    a = adapter('F3')
    ok(a.send('task_started', 'fixture-prep-a:prep')); a.clock.advance(5)
    ok(a.send('task_completed', 'fixture-prep-a:prep', user_confirmed=True))
    ok(a.send('task_started', 'fixture-prep-a:wait')); a.clock.advance(2)
    ok(a.send('task_started', 'fixture-prep-b:prep')); a.clock.advance(4)
    ok(a.send('view_previous', 'fixture-prep-a:prep'))
    t = timers(a)
    assert t['fixture-prep-a:wait']['task_elapsed_sec'] == 6 and t['fixture-prep-a:wait']['timer_status'] == 'ELAPSED'
    assert t['fixture-prep-b:prep']['task_elapsed_sec'] == 4 and t['fixture-prep-b:prep']['timer_status'] == 'NO_TIMER'
    ok(a.send('task_completed', 'fixture-prep-b:prep', user_confirmed=True))
    assert timers(a)['fixture-prep-a:wait']['task_elapsed_sec'] == 6   # completing one leaves the other running


def approve_and_apply(a, key):
    ok(a.send('appliance_approved', key)); a.dispatch_mock_outbox()
    command = a.progress(key)['appliance']['command_id']
    ok(a.send('appliance_status', key, trusted=True, command_id=command, appliance_status='settings_applied'))


def test_mock_appliance_step_waits_for_the_device_start_before_any_time_counts():
    a = adapter('F2')
    key = 'fixture-oven-plan:heat-a'
    approve_and_apply(a, key)
    ok(a.send('task_started', key)); a.clock.advance(60)
    ok(a.send('view_previous', key))
    t = timers(a)[key]
    assert t['timer_status'] == 'WAITING_APPLIANCE_START' and t['task_elapsed_sec'] is None
    row = next(r for r in a.last_response['current_actions'] if r['task_id'] == key)
    assert row['timer_status'] == 'WAITING_APPLIANCE_START' and row['awaiting_manual_start'] is True
    ok(a.send('appliance_started', key, user_confirmed=True)); a.clock.advance(30)
    ok(a.send('view_previous', key))
    t = timers(a)[key]
    assert t['timer_status'] == 'RUNNING' and t['task_elapsed_sec'] == 30 and t['timer_duration_sec'] == 540


def test_two_appliances_in_parallel_keep_their_own_timers():
    a = adapter('F4')
    for key in ('fixture-oven-plan:heat-a', 'test-microwave-plan:heat-a'):
        approve_and_apply(a, key); ok(a.send('task_started', key))
    ok(a.send('appliance_started', 'fixture-oven-plan:heat-a', user_confirmed=True)); a.clock.advance(100)
    ok(a.send('appliance_started', 'test-microwave-plan:heat-a', user_confirmed=True)); a.clock.advance(40)
    ok(a.send('view_previous', 'fixture-oven-plan:heat-a'))
    t = timers(a)
    assert t['fixture-oven-plan:heat-a']['task_elapsed_sec'] == 140 and t['fixture-oven-plan:heat-a']['timer_status'] == 'RUNNING'
    assert t['test-microwave-plan:heat-a']['task_elapsed_sec'] == 40 and t['test-microwave-plan:heat-a']['timer_remaining_sec'] == 90


def test_whole_session_time_stops_when_finished_or_aborted():
    a = adapter('F1')
    ok(a.send('task_started', 'fixture-prep-a:prep')); a.clock.advance(10)
    ok(a.send('task_completed', 'fixture-prep-a:prep', user_confirmed=True))
    ok(a.send('task_started', 'fixture-prep-a:wait')); a.clock.advance(30)
    ok(a.send('task_completed', 'fixture-prep-a:wait', user_confirmed=True))
    assert a.state['session_status'] == 'finished'
    assert a.last_response['session_elapsed_sec'] == 40 and a.last_response['session_ended_at']
    assert all(t['timer_status'] == 'DONE' for t in a.last_response['task_timers'])
    state = CookingState.model_validate(a.state)
    a.clock.advance(3600)
    assert session_clock(state, a.clock.now())['session_elapsed_sec'] == 40   # never grows after the end

    b = adapter('F1'); b.clock.advance(25)
    ok(b.send('abort'))
    assert b.last_response['session_elapsed_sec'] == 25
    assert session_clock(CookingState.model_validate(b.state), b.clock.now().replace(hour=9))['session_elapsed_sec'] == 25


def test_a_question_or_a_pending_photo_check_does_not_move_any_time():
    from copy import deepcopy
    from agent.cooking.dialogue import answer_question
    a = adapter('F1')
    ok(a.send('task_started', 'fixture-prep-a:prep')); a.clock.advance(7)
    before = deepcopy(a.state)
    reply = answer_question({**a.case, 'plan_version': a.state['plan_version'], 'state': a.state, 'question': '얼마나 지났어?'},
                            clock=a.clock, allow_test_fixture=True)
    assert reply['intent'] == 'ELAPSED' and reply['external_api_calls'] == 0 and a.state == before
    assert '7초' in reply['answer']
    ok(a.send('view_previous', 'fixture-prep-a:prep'))
    assert timers(a)['fixture-prep-a:prep']['task_elapsed_sec'] == 7

from copy import deepcopy
from datetime import datetime,timezone
from uuid import uuid4
import json
from decimal import Decimal
import pytest

from agent.entrypoints import start_cooking_session,handle_cooking_event
from agent.cooking.schemas import StartInput,CookingState,Command
from agent.cooking.validator import CookingContractError,CookingRejected,validate_plan,validate_proposal
from agent.cooking.engine import can_start
from agent.tests.fixtures.ready_plans.factory import build_test_case
from playground.cooking_adapter import CookingTestAdapter,TestClock,MockSettingsTransport


@pytest.fixture(autouse=True)
def graph_environment(monkeypatch):
    monkeypatch.setenv('APP_ENV','test');monkeypatch.setenv('COOKING_ENGINE','graph')


def adapter(scenario):
    result=CookingTestAdapter(build_test_case(scenario),clock=TestClock(datetime(2026,12,5,tzinfo=timezone.utc)))
    result.start();return result


def start_task(a,key):
    task=a.progress(key)
    if task['appliance']:
        assert a.send('appliance_approved',key)['event_result']['status']=='ACCEPTED'
        a.dispatch_mock_outbox();command=a.progress(key)['appliance']['command_id']
        assert a.send('appliance_status',key,trusted=True,command_id=command,appliance_status='settings_applied')['event_result']['status']=='ACCEPTED'
    assert a.send('task_started',key)['event_result']['status']=='ACCEPTED'
    if task['appliance']:assert a.send('appliance_started',key,user_confirmed=True)['event_result']['status']=='ACCEPTED'


def complete_task(a,key):
    task=a.progress(key)
    if task['appliance']:
        a.send('appliance_status',key,trusted=True,command_id=task['appliance']['command_id'],appliance_status='finished')
    for check in list(a.progress(key)['checks']):
        if check['check_status']=='PENDING_CONFIRMATION':a.send('check_confirmed',key,check_id=check['check_id'],user_confirmed=True)
    result=a.send('task_completed',key,user_confirmed=True)
    if result['event_result']['code']=='SAFETY_MINIMUM_UNMET':
        a.clock.advance(30);result=a.send('task_completed',key,user_confirmed=True)
    assert result['event_result']['status']=='ACCEPTED'


def finish(a):
    maximum=0
    for _ in range(15):
        if a.state['session_status']=='finished':break
        request=StartInput.model_validate(a.case)
        for task in list(a.state['tasks']):
            if task['state']=='pending' and can_start(request,CookingState.model_validate(a.state),task['task_id']) is None:start_task(a,task['task_id'])
        active=[t['task_id'] for t in a.state['tasks'] if t['state']=='active'];maximum=max(maximum,len(active))
        for key in active:complete_task(a,key)
    assert a.state['session_status']=='finished'
    return maximum


@pytest.mark.parametrize('scenario',['F1','F2','F3','F4','F5','F6'])
def test_actual_planning_to_graph_all_scenarios_complete(scenario):
    a=adapter(scenario);original=deepcopy(a.case['plan'])
    assert not a.last_response['event_result']['message'].startswith('처리 결과 코드')
    maximum=finish(a)
    assert not a.last_response['event_result']['message'].startswith('처리 결과 코드')
    assert a.case['plan']==original and a.last_response['external_api_calls']==0
    assert all(t['state']=='done' for t in a.state['tasks'])
    assert a.state['completion_reason']=='ALL_REQUIRED_TASKS_CONFIRMED'
    assert maximum==(2 if scenario in {'F3','F4'} else 1)
    assert all(item['delivery']=='delivered' and item['attempts']==1 for item in a.outbox.values())


@pytest.mark.parametrize('scenario',['F7','F8'])
def test_graph_rejects_actual_nonready_plan(scenario):
    a=adapter(scenario)
    assert a.state is None and a.last_response['event_result']['code']=='PLAN_NOT_READY'
    assert [x['node'] for x in a.last_response['execution_trace']]==['load_context','validate_plan','reject_request']


def test_graph_has_real_conditional_nodes_and_single_execution():
    a=adapter('F1');key=a.state['tasks'][0]['task_id']
    assert [x['node'] for x in a.last_response['execution_trace']]==['load_context','validate_plan','validate_event','initialize','compute_actions','validate_proposal','build_response']
    result=a.send('task_started',key)
    assert [x['node'] for x in result['execution_trace']]==['load_context','validate_plan','validate_event','apply_step_event','compute_actions','validate_proposal','build_response']
    assert len({x['node'] for x in result['execution_trace']})==len(result['execution_trace'])


def test_graph_duplicate_is_no_effect_with_backend_receipt():
    a=adapter('F1');key=a.state['tasks'][0]['task_id'];event=a.make_event('task_started',key)
    a.send_event(event);before=deepcopy(a.state)
    data={**a.case,'plan_version':a.state['plan_version'],'state':before,'event':event,'receipt':a.receipts[event['event_id']]}
    response=handle_cooking_event(data,clock=a.clock,allow_test_fixture=True)
    assert response['event_result']['status']=='DUPLICATE' and response['proposed_state'] is None
    assert response['execution_trace'][-1]['node']=='reject_request'
    assert a.state==before


def test_mock_outbox_and_duplicate_approval_never_send_twice():
    a=adapter('F2');key=a.state['tasks'][0]['task_id'];calls=[]
    class Transport:
        def send(self,command):calls.append(command.command_id);return {'status':'MOCK_RECORDED'}
    a.transport=Transport();event=a.make_event('appliance_approved',key)
    a.send_event(event);a.dispatch_mock_outbox();a.send_event(event);a.dispatch_mock_outbox()
    assert len(calls)==len(a.outbox)==1
    assert a.send('appliance_approved',key)['event_result']['code']=='APPROVAL_ALREADY_DECIDED'
    assert a.progress(key)['started_at'] is None


def test_test_adapter_persists_rejection_idempotency():
    a=adapter('F1');second=a.state['tasks'][1]['task_id'];event=a.make_event('task_started',second)
    assert a.send_event(event)['event_result']['code']=='DEPENDENCY_UNMET'
    first=a.state['tasks'][0]['task_id'];start_task(a,first);complete_task(a,first)
    assert a.send_event(event)['event_result']['status']=='DUPLICATE'
    assert a.progress(second)['state']=='pending'


def test_restore_keeps_start_times_receipts_and_pending_commands():
    a=adapter('F2');key=a.state['tasks'][0]['task_id'];event=a.make_event('appliance_approved',key)
    a.send_event(event)
    restored=CookingTestAdapter.restore(a.serialize())
    assert restored.state==a.state and restored.outbox==a.outbox and restored.receipts==a.receipts
    restored.dispatch_mock_outbox();restored.send_event(event);restored.dispatch_mock_outbox()
    assert len(restored.outbox)==1 and next(iter(restored.outbox.values()))['attempts']==1


def test_restore_during_safety_wait_preserves_minimum():
    a=adapter('F5');first=a.state['tasks'][0]['task_id'];wait=a.state['tasks'][1]['task_id']
    start_task(a,first);complete_task(a,first);start_task(a,wait);a.clock.advance(10)
    restored=CookingTestAdapter.restore(a.serialize())
    assert restored.progress(wait)['started_at']==a.progress(wait)['started_at']
    assert restored.send('task_completed',wait,user_confirmed=True)['event_result']['code']=='SAFETY_MINIMUM_UNMET'
    restored.clock.advance(20);complete_task(restored,wait)
    assert restored.state['session_status']=='finished'


def test_local_compare_and_swap_rejects_old_proposal():
    a=adapter('F3');key=a.state['tasks'][0]['task_id'];event=a.make_event('task_started',key)
    data={**a.case,'plan_version':a.state['plan_version'],'state':deepcopy(a.state),'event':event}
    proposal=handle_cooking_event(data,clock=a.clock,allow_test_fixture=True)
    a.send('view_previous',key)
    with pytest.raises(CookingContractError,match='TEST_CAS_CONFLICT'):a.apply(proposal)
    assert a.progress(key)['state']=='pending'


def test_snapshot_context_tampering_is_rejected():
    a=adapter('F1');raw=json.loads(a.serialize());raw['state']['plan_hash']='0'*64
    with pytest.raises(CookingRejected,match='PLAN_SNAPSHOT_CHANGED'):CookingTestAdapter.restore(json.dumps(raw))


def test_no_plan_regeneration_on_events(monkeypatch):
    a=adapter('F3')
    monkeypatch.setattr('agent.planning.run_planning',lambda *args,**kwargs:pytest.fail('Cooking must preserve the existing plan'))
    assert finish(a)==2


def test_optional_check_node_never_calls_recognition(monkeypatch):
    a=adapter('F1');key=a.state['tasks'][0]['task_id'];start_task(a,key)
    monkeypatch.setattr('agent.entrypoints.run_ingredient_recognition',lambda *args,**kwargs:pytest.fail('no Vision in Cooking P0 stage 1'))
    result=a.send('check_requested',key)
    assert result['event_result']['code']=='CHECK_NOT_AVAILABLE'
    assert 'check_placeholder' in [x['node'] for x in result['execution_trace']]
    complete_task(a,key)


def test_plan_and_resource_snapshots_are_immutable_after_start():
    a=adapter('F1');key=a.state['tasks'][0]['task_id'];before=deepcopy(a.state)
    a.case['plan']['plan']['cooking_tasks'][0]['duration_sec']=999
    assert a.send('task_started',key)['event_result']['code']=='PLAN_SNAPSHOT_CHANGED'
    assert a.state==before


def test_active_resource_collision_does_not_advance_other_task():
    a=adapter('F3');prep=a.state['tasks'][0]['task_id'];other=next(t['task_id'] for t in a.state['tasks'] if 'prep-b:prep' in t['task_id'])
    start_task(a,prep)
    result=a.send('task_started',other)
    assert result['event_result']['code'] in {'DEPENDENCY_UNMET','RESOURCE_BUSY'}
    assert a.progress(other)['state']=='pending'


def test_forged_command_settings_are_rejected():
    a=adapter('F2');key=a.state['tasks'][0]['task_id'];event=a.make_event('appliance_approved',key)
    result=handle_cooking_event({**a.case,'plan_version':a.state['plan_version'],'state':a.state,'event':event},clock=a.clock,allow_test_fixture=True)
    from agent.cooking.schemas import CookingResponse
    response=CookingResponse.model_validate(result);response.proposed_commands[0].settings.temperature_c=Decimal('999')
    request=StartInput.model_validate(a.case)
    with pytest.raises(CookingRejected,match='COMMAND_PROPOSAL_INVALID'):
        validate_proposal(request,response.proposed_state,validate_plan(request,True),a.clock.now(),response.proposed_commands)


def test_production_fixture_and_test_adapter_are_blocked(monkeypatch):
    case=build_test_case('F1');monkeypatch.setenv('APP_ENV','production')
    assert start_cooking_session(case,allow_test_fixture=True)['event_result']['code']=='TEST_FIXTURE_NOT_ALLOWED'
    with pytest.raises(CookingContractError,match='TEST_ADAPTER_NOT_ALLOWED'):CookingTestAdapter(case)


def test_live_clock_cannot_be_replaced_by_test_clock():
    case=build_test_case('F1');case['context']['data_origin']='LIVE'
    with pytest.raises(CookingContractError,match='TEST_CLOCK_REQUIRES_TEST_FIXTURE'):CookingTestAdapter(case,clock=TestClock())


def test_stage_is_not_a_global_completion_barrier():
    a=adapter('F3')
    first=next(t['task_id'] for t in a.state['tasks'] if 'prep-a:prep' in t['task_id'])
    wait=next(t['task_id'] for t in a.state['tasks'] if t['task_id'].endswith(':wait'))
    prep=next(t['task_id'] for t in a.state['tasks'] if 'prep-b:prep' in t['task_id'])
    check=next(t['task_id'] for t in a.state['tasks'] if t['task_id'].endswith(':check'))
    start_task(a,first);complete_task(a,first);start_task(a,wait);start_task(a,prep);complete_task(a,prep)
    assert a.progress(wait)['state']=='active'
    assert a.send('task_started',check)['event_result']['status']=='ACCEPTED'


def extension_row(a,key,**changes):
    progress=a.progress(key);task=next(t for t in a.case['plan']['plan']['cooking_tasks'] if t['task_id']==key)
    row={'extension_id':'ext-1','task_id':key,'task_revision':progress['task_revision'],'check_id':None,
         'planned_duration_sec':task['duration_sec'],'elapsed_sec':5,'proposed_extra_sec':60,'confirmed_extra_sec':60,
         'basis':'RECIPE_ALLOWED_RANGE','basis_ref':'TEST_FIXTURE/checkpoint','reason_code':'NOT_YET_WITHIN_RANGE',
         'status':'CONFIRMED','proposed_at':a.clock.now().isoformat(),'decided_at':a.clock.now().isoformat()}
    row.update(changes);return row


@pytest.mark.parametrize('changes',[{'basis':'NO_NUMERIC_BASIS'},{'proposed_extra_sec':None},{'basis_ref':None},
    {'confirmed_extra_sec':120},{'proposed_extra_sec':0},{'status':'PROPOSED'},{'status':'DECLINED'}])
def test_extension_record_requires_evidence_and_stays_in_range(changes):
    from agent.cooking.schemas import ExtensionRecord
    a=adapter('F1');key=a.state['tasks'][0]['task_id']
    with pytest.raises(ValueError):ExtensionRecord.model_validate(extension_row(a,key,**changes))


def test_extension_without_numeric_basis_is_allowed_without_numbers():
    from agent.cooking.schemas import ExtensionRecord
    a=adapter('F1');key=a.state['tasks'][0]['task_id']
    row=extension_row(a,key,basis='NO_NUMERIC_BASIS',proposed_extra_sec=None,confirmed_extra_sec=None,basis_ref=None,
                      status='PROPOSED',decided_at=None)
    assert ExtensionRecord.model_validate(row).proposed_extra_sec is None


def test_extension_never_relaxes_safety_minimum_or_changes_plan():
    a=adapter('F5');first=a.state['tasks'][0]['task_id'];wait=a.state['tasks'][1]['task_id']
    start_task(a,first);complete_task(a,first);start_task(a,wait);a.clock.advance(5)
    plan=deepcopy(a.case['plan'])
    for task in a.state['tasks']:
        if task['task_id']==wait:task['extensions'].append(extension_row(a,wait))
    check=next(c for c in a.progress(wait)['checks'] if c['check_status']=='PENDING_CONFIRMATION')
    a.send('check_confirmed',wait,check_id=check['check_id'],user_confirmed=True)
    assert a.send('task_completed',wait,user_confirmed=True)['event_result']['code']=='SAFETY_MINIMUM_UNMET'
    assert a.case['plan']==plan and len(a.progress(wait)['extensions'])==1


def test_extension_cannot_rewrite_planned_duration():
    a=adapter('F1');key=a.state['tasks'][0]['task_id'];start_task(a,key)
    for task in a.state['tasks']:
        if task['task_id']==key:task['extensions'].append(extension_row(a,key,planned_duration_sec=9999))
    assert a.send('task_completed',key,user_confirmed=True)['event_result']['code']=='STATE_EXTENSION_INVALID'

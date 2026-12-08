from copy import deepcopy
from datetime import datetime,timedelta,timezone
from uuid import uuid4
import os
import pytest
from pydantic import ValidationError

from agent.entrypoints import start_cooking_session,handle_cooking_event
from agent.cooking.schemas import StartInput,EventInput,CookingResponse,CookingState
from agent.cooking.validator import CookingContractError
from agent.tests.fixtures.ready_plans.factory import build_test_case


class Clock:
    def __init__(self):self.value=datetime(2026,12,5,tzinfo=timezone.utc)
    def now(self):return self.value
    def advance(self,seconds):self.value+=timedelta(seconds=seconds)


class Driver:
    """Test-only state application, never a claim about Backend transactions."""
    def __init__(self,scenario):
        self.case=build_test_case(scenario);self.clock=Clock();self.receipts={};self.commands=[]
        self.response=start_cooking_session(self.case,clock=self.clock,allow_test_fixture=True)
        self.state=self.response.get('proposed_state')

    def progress(self,key):return next(t for t in self.state['tasks'] if t['task_id']==key)
    def key(self,suffix):return next(t['task_id'] for t in self.state['tasks'] if t['task_id'].endswith(suffix))
    def make_event(self,kind,key=None,**payload):
        return {'event_id':str(uuid4()),'session_id':self.case['session_id'],'type':kind,
            'plan_version':self.state['plan_version'],'task_id':key,
            'task_revision':self.progress(key)['task_revision'] if key else None,'payload':payload}

    def send(self,kind=None,key=None,*,event=None,trusted=False,vision_provider=None,image_resolver=None,**payload):
        event=event or self.make_event(kind,key,**payload)
        data={**deepcopy(self.case),'plan_version':self.state['plan_version'],'state':deepcopy(self.state),
              'event':deepcopy(event),'receipt':deepcopy(self.receipts.get(event['event_id']))}
        response=handle_cooking_event(data,clock=self.clock,allow_test_fixture=True,trusted_appliance_event=trusted,
                                      vision_provider=vision_provider,image_resolver=image_resolver)
        CookingResponse.model_validate(response)
        if response['event_result']['status']=='ACCEPTED':
            assert response['expected_plan_version']==self.state['plan_version']
            self.state=response['proposed_state'];self.receipts[event['event_id']]=response['receipt']
            self.commands.extend(response['proposed_commands'])
        self.response=response
        return response

    def appliance_start(self,key):
        assert self.send('appliance_approved',key)['event_result']['status']=='ACCEPTED'
        command=self.progress(key)['appliance']['command_id']
        assert self.send('appliance_status',key,trusted=True,command_id=command,appliance_status='settings_applied')['event_result']['status']=='ACCEPTED'
        assert self.send('task_started',key)['event_result']['status']=='ACCEPTED'
        assert self.progress(key)['started_at'] is None
        assert self.send('appliance_started',key,user_confirmed=True)['event_result']['status']=='ACCEPTED'

    def complete(self,key):
        progress=self.progress(key)
        if progress['appliance']:
            self.send('appliance_status',key,trusted=True,command_id=progress['appliance']['command_id'],appliance_status='finished')
        for check in list(self.progress(key)['checks']):
            if check['check_status']=='PENDING_CONFIRMATION':self.send('check_confirmed',key,check_id=check['check_id'],user_confirmed=True)
        return self.send('task_completed',key,user_confirmed=True)


@pytest.fixture(autouse=True)
def mock_environment(monkeypatch):
    monkeypatch.setenv('APP_ENV','test');monkeypatch.setenv('COOKING_ENGINE','mock')


@pytest.mark.parametrize('scenario',['F1','F2','F3','F4','F5','F6'])
def test_actual_planning_produces_test_ready_without_external_calls(scenario):
    case=build_test_case(scenario)
    assert case['plan']['plan_status']=='READY' and case['plan']['plan']['execution_ready']
    assert len(case['plan']['execution_trace'])==7
    assert case['plan']['plan']['api_usage']['llm_calls']==0
    assert all('TEST_FIXTURE' in r['source']['reference'] for r in case['plan']['plan']['recipes'])
    result=start_cooking_session(case,clock=Clock(),allow_test_fixture=True)
    assert result['event_result']['status']=='ACCEPTED' and result['external_api_calls']==0
    assert result['proposed_state']['session_status']=='cooking'
    assert all(t['state']=='pending' for t in result['proposed_state']['tasks'])


@pytest.mark.parametrize('scenario,status',[('F7','LIMITED'),('F8','BLOCKED')])
def test_actual_limited_and_blocked_are_not_started(scenario,status):
    case=build_test_case(scenario);assert case['plan']['plan_status']==status
    response=start_cooking_session(case,allow_test_fixture=True)
    assert response['event_result']['code']=='PLAN_NOT_READY' and response['proposed_state'] is None


def test_fixture_requires_server_flag_and_origin(monkeypatch):
    case=build_test_case('F1')
    assert start_cooking_session(case)['event_result']['code']=='TEST_FIXTURE_NOT_ALLOWED'
    case['context']['data_origin']='LIVE'
    assert start_cooking_session(case,allow_test_fixture=True)['event_result']['code']=='TEST_FIXTURE_ORIGIN_MISMATCH'
    monkeypatch.setenv('APP_ENV','production')
    with pytest.raises(CookingContractError,match='COOKING_MOCK_NOT_ALLOWED'):
        start_cooking_session(case,allow_test_fixture=True)


def test_default_graph_and_unknown_engine(monkeypatch):
    monkeypatch.delenv('COOKING_ENGINE',raising=False)
    result=start_cooking_session(build_test_case('F1'),allow_test_fixture=True)
    assert result['engine']=='graph' and result['event_result']['status']=='ACCEPTED'
    monkeypatch.setenv('COOKING_ENGINE','unsupported')
    with pytest.raises(CookingContractError,match='COOKING_ENGINE_NOT_IMPLEMENTED'):start_cooking_session(build_test_case('F1'))


def test_full_single_manual_cooking_and_go_back_preserve_history():
    driver=Driver('F1');prep=driver.key(':prep');wait=driver.key(':wait')
    original=deepcopy(driver.case['plan'])
    assert driver.send('task_started',wait)['event_result']['code']=='DEPENDENCY_UNMET'
    driver.send('task_started',prep);driver.complete(prep)
    history=deepcopy(driver.progress(prep))
    driver.send('view_previous',prep)
    assert driver.progress(prep)==history and driver.state['display_task_id']==prep
    driver.send('task_started',wait);driver.complete(wait)
    assert driver.state['session_status']=='finished' and driver.state['completion_reason']=='ALL_REQUIRED_TASKS_CONFIRMED'
    assert driver.case['plan']==original and not driver.commands


def test_parallel_tasks_and_old_global_version_for_independent_task():
    driver=Driver('F3');prep=driver.key('prep-a:prep');wait=driver.key(':wait');other=driver.key('prep-b:prep')
    driver.send('task_started',prep);driver.complete(prep)
    old_event=driver.make_event('task_started',other)
    driver.send('task_started',wait)
    result=driver.send(event=old_event)
    assert result['event_result']['status']=='ACCEPTED'
    assert len(result['current_actions'])==2


def test_appliance_approval_and_actual_start_are_distinct():
    driver=Driver('F2');key=driver.key(':heat-a')
    assert driver.send('task_started',key)['event_result']['code']=='SETTINGS_NOT_APPLIED'
    approval=driver.make_event('appliance_approved',key)
    result=driver.send(event=approval)
    assert len(result['proposed_commands'])==1 and result['proposed_commands'][0]['transport']=='MOCK'
    assert not result['proposed_commands'][0]['remote_start'] and driver.progress(key)['started_at'] is None
    result=driver.send(event=approval)
    assert result['event_result']['status']=='DUPLICATE' and not result['proposed_commands'] and len(driver.commands)==1
    command=driver.progress(key)['appliance']['command_id']
    assert driver.send('appliance_status',key,command_id=command,appliance_status='settings_applied')['event_result']['code']=='DEVICE_EVENT_UNTRUSTED'
    driver.send('appliance_status',key,trusted=True,command_id=command,appliance_status='settings_applied')
    driver.send('task_started',key)
    assert driver.send('task_completed',key,user_confirmed=True)['event_result']['code']=='APPLIANCE_START_UNCONFIRMED'
    driver.send('appliance_started',key,user_confirmed=True)
    assert driver.progress(key)['started_at'] is not None


def test_stale_revision_and_changed_duplicate_are_rejected():
    driver=Driver('F1');key=driver.key(':prep')
    stale=driver.make_event('task_completed',key,user_confirmed=True)
    started=driver.make_event('task_started',key);driver.send(event=started)
    assert driver.send(event=stale)['event_result']['code']=='TASK_REVISION_CONFLICT'
    changed={**started,'payload':{'user_confirmed':True}}
    assert driver.send(event=changed)['event_result']['code']=='EVENT_ID_CONFLICT'


def test_safety_uses_server_clock_not_client_time_or_timer():
    driver=Driver('F5');prep=driver.key(':prep');wait=driver.key(':wait')
    driver.send('task_started',prep);driver.complete(prep);driver.send('task_started',wait)
    forged=driver.make_event('task_completed',wait,user_confirmed=True);forged['occurred_at']='2099-01-01T00:00:00Z'
    assert driver.send(event=forged)['event_result']['code']=='SAFETY_MINIMUM_UNMET'
    driver.send('timer_elapsed',wait)
    assert driver.complete(wait)['event_result']['code']=='SAFETY_MINIMUM_UNMET'
    driver.clock.advance(30)
    assert driver.complete(wait)['event_result']['status']=='ACCEPTED'
    assert driver.state['session_status']=='finished'


def test_optional_vision_placeholder_does_not_block_completion(monkeypatch):
    monkeypatch.setenv('COOKING_GENERIC_PHOTO','0')  # public contract path
    driver=Driver('F6');key=driver.key(':prep');driver.send('task_started',key)
    output=driver.send('check_requested',key)
    assert output['event_result']['code']=='CHECK_NOT_AVAILABLE' and output['external_api_calls']==0
    check=next(c for c in driver.progress(key)['checks'] if c['check_type']=='OPTIONAL_VISION')
    assert check['observation'] is None
    driver.send('check_cancelled',key,check_id=check['check_id'])
    required=next(c for c in driver.progress(key)['checks'] if c['check_type']=='USER_CONFIRMATION')
    assert driver.send('check_cancelled',key,check_id=required['check_id'])['event_result']['code']=='REQUIRED_CHECK_CANNOT_CANCEL'
    assert driver.send('task_completed',key,user_confirmed=True)['event_result']['code']=='CONFIRMATION_REQUIRED'
    driver.complete(key)
    wait=driver.key(':wait');driver.send('task_started',wait);driver.complete(wait)
    assert driver.state['session_status']=='finished'


def test_generic_photo_does_not_replace_required_confirmation(monkeypatch):
    monkeypatch.setenv('COOKING_GENERIC_PHOTO','1')
    from agent.cooking.check_flow import check_identity
    from agent.cooking.vision import MockCookingVisionProvider
    from agent.tests.test_cooking_vision import MemoryResolver,REF

    driver=Driver('F6');key=driver.key(':prep');driver.send('task_started',key)
    before=deepcopy(driver.progress(key))
    assert driver.send('check_requested',key)['event_result']['code']=='IMAGE_REQUIRED'
    event=driver.make_event('check_requested',key,image_ref=REF)
    request=EventInput.model_validate({**driver.case,'plan_version':driver.state['plan_version'],
                                      'state':driver.state,'event':event})
    output=driver.send(event=event,vision_provider=MockCookingVisionProvider('uncertain'),image_resolver=MemoryResolver())
    assert output['event_result']['code']=='CHECK_UNCERTAIN' and output['external_api_calls']==1
    assert output['check_result'] is None and driver.progress(key)==before
    assert driver.send('check_confirmed',key,check_id=check_identity(request.state,request.event),
                       user_confirmed=True,decision='ACCEPT_COMPLETION')['event_result']['code']=='CHECK_NOT_FOUND'
    required=next(c for c in driver.progress(key)['checks'] if c['check_type']=='USER_CONFIRMATION')
    assert driver.send('check_cancelled',key,check_id=required['check_id'])['event_result']['code']=='REQUIRED_CHECK_CANNOT_CANCEL'
    assert driver.send('task_completed',key,user_confirmed=True)['event_result']['code']=='CONFIRMATION_REQUIRED'
    assert driver.send('check_confirmed',key,check_id=required['check_id'],user_confirmed=True)['event_result']['status']=='ACCEPTED'
    assert driver.send('task_completed',key,user_confirmed=True)['event_result']['status']=='ACCEPTED'
    wait=driver.key(':wait');driver.send('task_started',wait);driver.complete(wait)
    assert driver.state['session_status']=='finished'


def test_abort_never_claims_device_was_stopped():
    driver=Driver('F2');key=driver.key(':heat-a');driver.appliance_start(key)
    result=driver.send('abort')
    assert driver.state['session_status']=='cancelled' and not result['proposed_commands']
    assert any('자동 정지된 것은 아닙니다' in x for x in result['notices'])
    assert driver.progress(key)['state']=='active'


def test_forged_dag_and_policy_version_are_rejected():
    case=build_test_case('F1');case['plan']['plan']['dependencies']=[]
    assert start_cooking_session(case,allow_test_fixture=True)['event_result']['code']=='PLAN_DAG_MISMATCH'
    case=build_test_case('F1');case['plan']['plan']['recipes'][0]['cooking']['recipe_version']=2
    assert start_cooking_session(case,allow_test_fixture=True)['event_result']['code']=='COOKING_POLICY_VERSION'


def test_bad_payload_raises_safe_contract_error():
    with pytest.raises(CookingContractError,match='INVALID_COOKING_INPUT') as exc:start_cooking_session({'session_id':'PRIVATE-MARKER'})
    assert 'PRIVATE' not in str(exc.value)


def test_existing_operating_photo_entrypoints_preserved():
    from agent import entrypoints
    from app.services import fixture_agent
    assert entrypoints.run_photo_check is fixture_agent.run_photo_check
    assert entrypoints.resume_photo_check is fixture_agent.resume_photo_check


def test_backend_id_mapping_preserves_policy_and_dag():
    case=build_test_case('F1');plan=case['plan']['plan']
    mapping={t['task_id']:'backend-task-'+str(i) for i,t in enumerate(plan['cooking_tasks'])}
    for task in plan['cooking_tasks']:
        task['task_id']=mapping[task['task_id']];task['depends_on']=[mapping[x] for x in task['depends_on']]
    plan['dependencies']=[[mapping[a],mapping[b]] for a,b in plan['dependencies']]
    for stage in plan['stages']:stage['task_ids']=[mapping[x] for x in stage['task_ids']]
    for tool in plan['required_tools']:
        tool['used_by']=[mapping[x] for x in tool['used_by']];tool['cleaning_tasks']=[mapping[x] for x in tool['cleaning_tasks']]
    assert start_cooking_session(case,allow_test_fixture=True)['event_result']['code']=='TASK_ID_MAPPING_REQUIRED'
    case['context']['task_source_refs']={new:old for old,new in mapping.items()}
    assert start_cooking_session(case,allow_test_fixture=True)['event_result']['status']=='ACCEPTED'


def test_changed_policy_or_resources_cannot_replace_snapshot():
    driver=Driver('F1');key=driver.key(':prep');event=driver.make_event('task_started',key)
    driver.case['context']['capacities']={'tool:board':2}
    assert driver.send(event=event)['event_result']['code']=='PLAN_SNAPSHOT_CHANGED'


def test_no_network_is_needed_even_for_multi_appliance(monkeypatch):
    import httpx
    monkeypatch.setattr(httpx.Client,'request',lambda *a,**kw:pytest.fail('Cooking must not call an external API'))
    case=build_test_case('F4')
    response=start_cooking_session(case,allow_test_fixture=True)
    assert response['external_api_calls']==0 and response['event_result']['status']=='ACCEPTED'


def test_prestart_device_end_does_not_complete_new_heat_run():
    driver=Driver('F2');key=driver.key(':heat-a')
    driver.send('appliance_approved',key);command=driver.progress(key)['appliance']['command_id']
    driver.send('appliance_status',key,trusted=True,command_id=command,appliance_status='settings_applied')
    driver.send('appliance_status',key,trusted=True,command_id=command,appliance_status='finished')
    driver.send('task_started',key);driver.send('appliance_started',key,user_confirmed=True)
    assert driver.progress(key)['appliance']['device_status']=='unknown'
    assert driver.send('task_completed',key,user_confirmed=True)['event_result']['code']=='APPLIANCE_END_UNCONFIRMED'


def test_accepted_response_requires_next_version_and_state():
    result=Driver('F1').response
    for changed in [{'proposed_state':None},{'expected_plan_version':99}]:
        with pytest.raises(ValidationError):CookingResponse.model_validate({**result,**changed})

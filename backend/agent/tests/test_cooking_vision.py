"""Cooking P0 stage 2: optional photo check contract, decision rules and Graph branch. No real API calls."""
from copy import deepcopy
from datetime import datetime,timezone
from io import BytesIO
import json
import pytest
from PIL import Image

from agent.entrypoints import handle_cooking_event
from agent.cooking.check_schemas import VisionCheckpoint,CookingCheckResult,ObservationItemSpec
from agent.cooking.check_rules import decide
from agent.cooking.vision import MockCookingVisionProvider
from agent.recognition.errors import RecognitionPermanentError
from agent.tests.fixtures.ready_plans.factory import build_test_case
from playground.cooking_adapter import CookingTestAdapter,TestClock

REF='photos/img_'+'a'*32+'.jpg'
CHECKPOINTS=json.loads(open(__file__.replace('test_cooking_vision.py','fixtures/ready_plans/vision_checkpoints.json'),encoding='utf-8').read())


@pytest.fixture(autouse=True)
def environment(monkeypatch):
    monkeypatch.setenv('APP_ENV','test');monkeypatch.setenv('COOKING_ENGINE','graph')
    monkeypatch.setenv('COOKING_GENERIC_PHOTO','1')


def png(color=(200,120,40)):
    out=BytesIO();Image.new('RGB',(64,48),color).save(out,'PNG');return out.getvalue()


class MemoryResolver:
    def __init__(self,data=None):self.data=data or png();self.calls=0
    def resolve(self,ref):
        self.calls+=1
        if ref!=REF:raise RecognitionPermanentError('IMAGE_REF_INVALID')
        return self.data


def adapter(scenario='F1',vision='expected',resolver=None,*,case=None):
    provider=MockCookingVisionProvider(vision)
    a=CookingTestAdapter(case or build_test_case(scenario),clock=TestClock(datetime(2026,12,5,tzinfo=timezone.utc)),
                         image_resolver=resolver or MemoryResolver(),vision_provider=provider)
    a.start();return a


def start_manual(a,key):
    assert a.send('task_started',key)['event_result']['status']=='ACCEPTED'


def complete(a,key):
    a.clock.advance(30)
    for c in list(a.progress(key)['checks']):
        if c['check_status']=='PENDING_CONFIRMATION' and c['check_type']!='OPTIONAL_VISION':
            a.send('check_confirmed',key,check_id=c['check_id'],user_confirmed=True)
    assert a.send('task_completed',key,user_confirmed=True)['event_result']['status']=='ACCEPTED'


def boiling(a,advance=10):
    """F1/F5: complete prep, start the checkpointed wait task (tf-boil-water)."""
    prep,wait=[t['task_id'] for t in a.state['tasks']]
    start_manual(a,prep);complete(a,prep);start_manual(a,wait);a.clock.advance(advance)
    return wait


def check(a,key,**payload):
    return a.send('check_requested',key,image_ref=REF,**payload)


def last_check(a,key):return a.progress(key)['checks'][-1]


# ---------- contract / data ----------

def test_checkpoint_data_is_test_fixture_and_validated():
    for key,raw in CHECKPOINTS.items():
        if key.startswith('_'):continue
        checkpoint=VisionCheckpoint.model_validate(raw)
        assert checkpoint.source.kind=='TEST_FIXTURE'
    with pytest.raises(ValueError):
        ObservationItemSpec(item_id='x',label='x',look_for='x',allowed_values=['A','B'],expected_values=['A'],overcook_values=['A'])
    with pytest.raises(ValueError):
        ObservationItemSpec(item_id='x',label='x',look_for='x',allowed_values=['A','B'],expected_values=['C'])


def test_checkpoints_enter_policy_snapshot_and_hash():
    a=adapter('F1');wait=a.state['tasks'][1]['task_id']
    raw=json.loads(a.serialize());raw['case']['plan']['plan']['recipes'][0]['cooking']['task_policies']['wait']['vision_checkpoint']['allowed_extension']['max_total_extra_sec']=3600
    from agent.cooking.validator import CookingRejected
    with pytest.raises(CookingRejected,match='PLAN_SNAPSHOT_CHANGED'):CookingTestAdapter.restore(json.dumps(raw))
    assert wait.endswith(':wait')


# ---------- decision branches through the real Graph ----------

@pytest.mark.parametrize('vision,assessment,action,status',[
    ('expected','EXPECTED_STATE','CONFIRM_COMPLETION','PENDING_CONFIRMATION'),
    ('not_yet','NOT_YET','EXTEND_AND_RECHECK','PENDING_CONFIRMATION'),
    ('overcooked','POSSIBLE_OVERCOOKING','REDUCE_HEAT_OR_ADJUST','ANALYZED'),
    ('blur','RETAKE_REQUIRED','RETAKE','RETAKE_REQUIRED'),
    ('steam','RETAKE_REQUIRED','RETAKE','RETAKE_REQUIRED'),
    ('dark','RETAKE_REQUIRED','RETAKE','RETAKE_REQUIRED'),
    ('glare','RETAKE_REQUIRED','RETAKE','RETAKE_REQUIRED'),
    ('occluded','RETAKE_REQUIRED','RETAKE','RETAKE_REQUIRED'),
    ('out_of_frame','RETAKE_REQUIRED','RETAKE','RETAKE_REQUIRED'),
    ('wrong_target','RETAKE_REQUIRED','RETAKE','RETAKE_REQUIRED'),
    ('not_visible','RETAKE_REQUIRED','RETAKE','RETAKE_REQUIRED'),
    ('uncertain','UNCERTAIN','ASK_USER','PENDING_CONFIRMATION'),
    ('unsure_target','UNCERTAIN','ASK_USER','PENDING_CONFIRMATION'),
])
def test_graph_branches(vision,assessment,action,status):
    a=adapter('F1',vision);wait=boiling(a);before=deepcopy(a.progress(wait))
    response=check(a,wait)
    result=response['check_result']
    assert response['event_result']['code']=='CHECK_'+assessment and response['external_api_calls']==1
    assert result['assessment']==assessment and result['recommended_action']==action
    assert result['task_id']==wait and result['task_revision']==before['task_revision']
    after=a.progress(wait)
    assert after['state']=='active' and after['task_revision']==before['task_revision']  # No auto progress.
    assert last_check(a,wait)['check_status']==status and last_check(a,wait)['observation']['check_id']==last_check(a,wait)['check_id']
    nodes=[x['node'] for x in response['execution_trace']]
    assert nodes[3:8]==['check_context','resolve_image','observe_image','decide_check','apply_check']
    assert sum(x['external_api_calls'] for x in response['execution_trace'])==1
    if assessment=='RETAKE_REQUIRED':assert result['retake_reason'] and result['retake_guidance']
    if vision=='wrong_target':assert result['retake_reason']=='WRONG_TARGET'
    if vision=='steam':assert '화상' in result['retake_guidance']  # checkpoint data overrides default tip.


def test_expected_state_confirmation_completes_with_same_gates():
    a=adapter('F1','expected');wait=boiling(a)
    check(a,wait);c=last_check(a,wait)
    assert a.send('check_confirmed',wait,check_id=c['check_id'],user_confirmed=False,decision='ACCEPT_COMPLETION')['event_result']['code']=='CONFIRMATION_REQUIRED'
    assert a.send('check_confirmed',wait,check_id=c['check_id'],user_confirmed=True,decision='ACCEPT_EXTENSION')['event_result']['code']=='CHECK_DECISION_INVALID'
    response=a.send('check_confirmed',wait,check_id=c['check_id'],user_confirmed=True,decision='ACCEPT_COMPLETION')
    assert response['event_result']['code']=='CHECK_COMPLETION_CONFIRMED'
    assert a.progress(wait)['state']=='done' and a.state['session_status']=='finished'
    assert last_check(a,wait)['user_decision']=='ACCEPT_COMPLETION'


def test_not_yet_extension_inside_recipe_range_and_plan_unchanged():
    a=adapter('F1','not_yet');wait=boiling(a);plan=deepcopy(a.case['plan'])
    result=check(a,wait)['check_result']
    proposal=result['extension_proposal']
    assert proposal['basis']=='RECIPE_ALLOWED_RANGE' and proposal['proposed_extra_sec']==60 and proposal['basis_ref'].startswith('TEST_FIXTURE')
    ext=a.progress(wait)['extensions'][-1]
    assert ext['status']=='PROPOSED' and ext['check_id']==result['check_id'] and ext['planned_duration_sec']==5
    c=last_check(a,wait);revision=a.progress(wait)['task_revision']
    assert a.send('check_confirmed',wait,check_id=c['check_id'],user_confirmed=True,decision='ACCEPT_EXTENSION',confirmed_extra_sec=61)['event_result']['code']=='EXTENSION_OUT_OF_RANGE'
    response=a.send('check_confirmed',wait,check_id=c['check_id'],user_confirmed=True,decision='ACCEPT_EXTENSION',confirmed_extra_sec=45)
    assert response['event_result']['code']=='CHECK_EXTENSION_CONFIRMED'
    ext=a.progress(wait)['extensions'][-1]
    assert ext['status']=='CONFIRMED' and ext['confirmed_extra_sec']==45 and a.progress(wait)['task_revision']==revision+1
    assert a.case['plan']==plan and a.progress(wait)['state']=='active'


def test_not_yet_beyond_allowed_range_asks_about_heat():
    a=adapter('F1','not_yet');wait=boiling(a,advance=5+181)
    result=check(a,wait)['check_result']
    assert result['recommended_action']=='CHECK_HEAT_AND_STATE' and result['extension_proposal'] is None
    assert '화력' in result['user_question'] and not a.progress(wait)['extensions']


def test_not_yet_without_recipe_range_has_no_number():
    a=adapter('F3','not_yet')
    tasks={t['task_id']:t['task_id'] for t in a.state['tasks']}
    for local in ['fixture-prep-a:prep','fixture-prep-b:prep']:start_manual(a,tasks[local]);complete(a,tasks[local])
    key=tasks['fixture-prep-b:check'];start_manual(a,key)
    proposal=check(a,key)['check_result']['extension_proposal']
    assert proposal['basis']=='NO_NUMERIC_BASIS' and proposal['proposed_extra_sec'] is None and '다시 확인' in proposal['guidance']
    c=last_check(a,key)
    assert a.send('check_confirmed',key,check_id=c['check_id'],user_confirmed=True,decision='ACCEPT_EXTENSION',confirmed_extra_sec=30)['event_result']['code']=='EXTENSION_OUT_OF_RANGE'
    assert a.send('check_confirmed',key,check_id=c['check_id'],user_confirmed=True,decision='ACCEPT_EXTENSION')['event_result']['status']=='ACCEPTED'
    assert a.progress(key)['extensions'][-1]['confirmed_extra_sec'] is None


def test_three_consecutive_retakes_switch_to_user_question(monkeypatch):
    monkeypatch.setenv('COOKING_RETAKE_LIMIT','3')
    a=adapter('F1','blur');wait=boiling(a)
    assert check(a,wait)['check_result']['consecutive_retakes']==1
    assert check(a,wait)['check_result']['consecutive_retakes']==2
    third=check(a,wait)['check_result']
    assert third['assessment']=='UNCERTAIN' and third['recommended_action']=='ASK_USER' and third['user_confirmation_required']
    c=last_check(a,wait)
    assert a.send('check_confirmed',wait,check_id=c['check_id'],user_confirmed=True,decision='ACCEPT_COMPLETION')['event_result']['status']=='ACCEPTED'


def test_safety_minimum_blocks_completion_proposal_even_when_expected():
    a=adapter('F5','expected');prep,wait=[t['task_id'] for t in a.state['tasks']]
    start_manual(a,prep);complete(a,prep);start_manual(a,wait);a.clock.advance(5)
    result=check(a,wait)['check_result']
    assert result['assessment']=='SAFETY_NOTICE' and result['recommended_action']=='KEEP_MINIMUM_TIME'
    assert not result['user_confirmation_required'] and '30초' in result['safety_notice']
    c=last_check(a,wait)
    assert a.send('check_confirmed',wait,check_id=c['check_id'],user_confirmed=True,decision='ACCEPT_COMPLETION')['event_result']['code']=='CHECK_NOT_PENDING'
    with pytest.raises(ValueError):
        CookingCheckResult.model_validate({**result,'assessment':'EXPECTED_STATE','recommended_action':'CONFIRM_COMPLETION','user_confirmation_required':True})


def test_unverifiable_safety_item_requires_explicit_confirmation_first():
    a=adapter('F5','expected');prep,wait=[t['task_id'] for t in a.state['tasks']]
    start_manual(a,prep);complete(a,prep);start_manual(a,wait);a.clock.advance(40)
    # F5 wait has SAFETY_REQUIRED; completion via photo still needs that explicit confirmation.
    c=check(a,wait)['check_result']
    assert c['assessment']=='EXPECTED_STATE'
    vision=last_check(a,wait)
    assert a.send('check_confirmed',wait,check_id=vision['check_id'],user_confirmed=True,decision='ACCEPT_COMPLETION')['event_result']['code']=='CONFIRMATION_REQUIRED'
    assert a.progress(wait)['state']=='active'


def test_oven_checkpoint_reports_photo_unverifiable_safety():
    a=adapter('F2','expected');key=a.state['tasks'][0]['task_id']
    assert a.send('appliance_approved',key)['event_result']['status']=='ACCEPTED';a.dispatch_mock_outbox()
    a.send('appliance_status',key,trusted=True,command_id=a.progress(key)['appliance']['command_id'],appliance_status='settings_applied')
    a.send('task_started',key);a.send('appliance_started',key,user_confirmed=True);a.clock.advance(60)
    result=check(a,key)['check_result']
    assert '음식 중심 온도' in result['safety_notice'] and result['assessment']=='EXPECTED_STATE'
    c=last_check(a,key)
    # Appliance end still gates completion; a photo never replaces it.
    assert a.send('check_confirmed',key,check_id=c['check_id'],user_confirmed=True,decision='ACCEPT_COMPLETION')['event_result']['code']=='APPLIANCE_END_UNCONFIRMED'


# ---------- concurrency / stale ----------

def test_confirming_result_after_task_revision_change_is_stale():
    a=adapter('F1','expected');wait=boiling(a)
    check(a,wait);c=last_check(a,wait)
    assert a.send('timer_elapsed',wait)['event_result']['status']=='ACCEPTED'  # task_revision +1
    response=a.send('check_confirmed',wait,check_id=c['check_id'],user_confirmed=True,decision='ACCEPT_COMPLETION')
    assert response['event_result']['code']=='STALE_CHECK_RESULT' and response['proposed_state'] is None
    assert a.progress(wait)['state']=='active'


def test_backend_reapplication_of_result_checks_revision_and_trust():
    a=adapter('F1','expected');wait=boiling(a)
    event=a.make_event('check_requested',wait,image_ref=REF)
    data={**a.case,'plan_version':a.state['plan_version'],'state':deepcopy(a.state),'event':event}
    first=handle_cooking_event(data,clock=a.clock,allow_test_fixture=True,image_resolver=MemoryResolver(),vision_provider=a.vision_provider)
    result=first['check_result'];assert result['task_revision']==a.progress(wait)['task_revision']
    # Meanwhile another event changed the task: Backend CAS fails and re-applies the stored result.
    a.send('timer_elapsed',wait)
    retry=deepcopy(event);retry['payload']['check_result']=result
    calls=a.vision_provider.calls
    retry['task_revision']=a.progress(wait)['task_revision'];retry['plan_version']=a.state['plan_version']
    data={**a.case,'plan_version':a.state['plan_version'],'state':deepcopy(a.state),'event':retry}
    untrusted=handle_cooking_event(data,clock=a.clock,allow_test_fixture=True)
    assert untrusted['event_result']['code']=='CHECK_RESULT_UNTRUSTED'
    stale=handle_cooking_event(data,clock=a.clock,allow_test_fixture=True,trusted_check_result=True)
    assert stale['event_result']['code']=='STALE_CHECK_RESULT' and stale['proposed_state'] is None
    assert a.vision_provider.calls==calls  # No new provider call for result processing.


def test_trusted_reapplication_with_same_revision_records_without_new_call():
    a=adapter('F1','not_yet');wait=boiling(a)
    event=a.make_event('check_requested',wait,image_ref=REF)
    data={**a.case,'plan_version':a.state['plan_version'],'state':deepcopy(a.state),'event':event}
    first=handle_cooking_event(data,clock=a.clock,allow_test_fixture=True,image_resolver=MemoryResolver(),vision_provider=a.vision_provider)
    a.send('view_previous',wait)  # Global plan_version changes, task_revision does not.
    retry=deepcopy(event);retry['payload']['check_result']=first['check_result'];retry['plan_version']=a.state['plan_version']
    calls=a.vision_provider.calls
    response=handle_cooking_event({**a.case,'plan_version':a.state['plan_version'],
        'state':deepcopy(a.state),'event':retry},clock=a.clock,allow_test_fixture=True,trusted_check_result=True)
    assert response['event_result']['code']=='CHECK_NOT_YET' and response['external_api_calls']==0
    assert 'apply_supplied_result' in [x['node'] for x in response['execution_trace']] and a.vision_provider.calls==calls
    assert response['check_result']==first['check_result']


def test_same_check_event_with_receipt_is_duplicate_without_provider_call():
    a=adapter('F1','expected');wait=boiling(a);event=a.make_event('check_requested',wait,image_ref=REF)
    a.send_event(event);calls=a.vision_provider.calls
    data={**a.case,'plan_version':a.state['plan_version'],'state':deepcopy(a.state),'event':event,'receipt':a.receipts[event['event_id']]}
    response=handle_cooking_event(data,clock=a.clock,allow_test_fixture=True,image_resolver=MemoryResolver(),vision_provider=a.vision_provider)
    assert response['event_result']['status']=='DUPLICATE' and a.vision_provider.calls==calls


def test_new_photo_supersedes_pending_proposal():
    a=adapter('F1','not_yet');wait=boiling(a)
    check(a,wait);first=last_check(a,wait)
    check(a,wait)
    old=next(c for c in a.progress(wait)['checks'] if c['check_id']==first['check_id'])
    assert old['check_status']=='CANCELLED'
    assert [e['status'] for e in a.progress(wait)['extensions']]==['DECLINED','PROPOSED']
    assert a.send('check_confirmed',wait,check_id=first['check_id'],user_confirmed=True,decision='ACCEPT_EXTENSION')['event_result']['code']=='CHECK_NOT_PENDING'


# ---------- errors: never turned into photo quality ----------

@pytest.mark.parametrize('vision,code,retryable',[('temporary_error','PROVIDER_TEMPORARY',True),
    ('permanent_error','PROVIDER_AUTHENTICATION',False),('invalid_response','PROVIDER_RESPONSE_INVALID',False)])
def test_provider_errors_are_errors_not_quality(vision,code,retryable):
    a=adapter('F1',vision);wait=boiling(a);before=deepcopy(a.state)
    response=check(a,wait)
    assert response['event_result']['status']=='REJECTED' and response['event_result']['code']==code
    assert response['event_result']['retryable'] is retryable and response['check_result'] is None
    assert '사진' not in response['event_result']['message'] or '품질 오류가 아닙니다' in response['event_result']['message'] or code!='PROVIDER_RESPONSE_INVALID'
    assert a.state==before
    assert response['external_api_calls']==(2 if vision=='temporary_error' else 1)


def test_image_errors_and_missing_photo():
    a=adapter('F1','expected',resolver=MemoryResolver(b'not an image'));wait=boiling(a)
    assert check(a,wait)['event_result']['code']=='IMAGE_CORRUPT'
    assert a.vision_provider.calls==0
    assert a.send('check_requested',wait)['event_result']['code']=='IMAGE_REQUIRED'


@pytest.mark.parametrize('engine',['graph','mock'])
@pytest.mark.parametrize('optional_vision',[True,False])
def test_started_task_without_checkpoint_requests_generic_photo(monkeypatch,engine,optional_vision):
    monkeypatch.setenv('COOKING_ENGINE',engine)
    case=build_test_case('F1')
    policies=case['plan']['plan']['recipes'][0]['cooking']['task_policies']
    step='prep' if optional_vision else 'wait'
    policies[step]['optional_vision']=optional_vision
    assert (policies[step].get('vision_checkpoint') is None) is optional_vision
    a=adapter(case=case)
    key=a.state['tasks'][0]['task_id']
    if optional_vision:
        start_manual(a,key)
    else:
        key=boiling(a)
    assert a.view()['current_actions'][0]['photo_check_available'] is optional_vision
    before=deepcopy(a.state)
    response=check(a,key)
    assert response['engine']==engine and response['event_result']['status']=='ACCEPTED'
    assert response['check_result'] is None and not response['proposed_commands']
    if optional_vision:
        assert response['event_result']['code']=='CHECK_EXPECTED_STATE' and a.vision_provider.calls==1
        assert response['event_result']['message']==response['notices'][0]
        assert response['notices'][0].startswith('일반 사진 확인 · 보이는 상태에 대한 참고 안내입니다.')
        assert '완료도 사용자가 직접 확인' in response['notices'][0]
        assert advice_free(a.state['tasks'])==before['tasks']
        assert a.state['policy_hash']==before['policy_hash'] and a.state['plan_hash']==before['plan_hash']
        assert response['expected_task_revisions']=={key:a.progress(key)['task_revision']}
        assert all(change['target']=='session' for change in response['proposed_changes'])
    else:
        assert response['event_result']['code']=='CHECK_NOT_AVAILABLE' and a.vision_provider.calls==0
        assert last_check(a,key)['check_status']=='NOT_AVAILABLE'
        if engine=='graph':
            assert 'check_placeholder' in [node['node'] for node in response['execution_trace']]
    complete(a,key)
    if optional_vision:
        wait=a.state['tasks'][1]['task_id'];start_manual(a,wait)
        assert check(a,wait)['check_result']['checkpoint_source']=='TEST_FIXTURE'


@pytest.mark.parametrize('vision,code,guidance',[
    ('expected','CHECK_EXPECTED_STATE','겉모습'),
    ('not_yet','CHECK_NOT_YET','다시 확인'),
    ('overcooked','CHECK_POSSIBLE_OVERCOOKING','실제로 타고 있다면'),
    ('blur','CHECK_RETAKE_REQUIRED','초점을'),
    ('wrong_target','CHECK_RETAKE_REQUIRED','다른 음식'),
    ('not_visible','CHECK_RETAKE_REQUIRED','음식이 보이도록'),
    ('unsure_target','CHECK_UNCERTAIN','지금 조리 중인 음식인가요?'),
    ('uncertain','CHECK_UNCERTAIN','판단하기 어렵습니다'),
    ('permanent_error','PROVIDER_AUTHENTICATION',None),
])
def test_generic_photo_maps_quality_target_progress_and_safety(vision,code,guidance):
    case=build_test_case('F5')
    policy=case['plan']['plan']['recipes'][0]['cooking']['task_policies']['wait']
    policy.pop('vision_checkpoint')
    a=adapter(vision=vision,case=case)
    key=boiling(a,advance=30)
    before=deepcopy(a.state['tasks'])
    if vision=='expected':
        safety=check(a,key)
        assert safety['event_result']['code']=='CHECK_SAFETY_NOTICE'
        assert any('필수 안전 확인' in notice for notice in safety['notices'])
        required=next(c for c in a.progress(key)['checks'] if c['check_type']=='SAFETY_REQUIRED')
        assert a.send('check_confirmed',key,check_id=required['check_id'],user_confirmed=True)['event_result']['status']=='ACCEPTED'
        before=deepcopy(a.state['tasks'])
    response=check(a,key)
    assert response['event_result']['code']==code and response['external_api_calls']==1
    assert advice_free(a.state['tasks'])==before and response['check_result'] is None and not response['proposed_commands']
    if guidance:
        assert response['event_result']['status']=='ACCEPTED'
        assert guidance in response['notices'][0]
        if vision=='not_yet':
            assert not any(char.isdigit() for char in response['notices'][0])
    else:
        assert response['event_result']['status']=='REJECTED' and not response['notices']


def test_generic_photo_preserves_safety_minimum():
    case=build_test_case('F5')
    case['plan']['plan']['recipes'][0]['cooking']['task_policies']['wait'].pop('vision_checkpoint')
    a=adapter(case=case);key=boiling(a,advance=5)
    response=check(a,key)
    assert response['event_result']['code']=='CHECK_SAFETY_NOTICE'
    assert any('30초' in notice for notice in response['notices'])
    assert a.send('task_completed',key,user_confirmed=True)['event_result']['code']=='SAFETY_MINIMUM_UNMET'


def test_generic_photo_requires_started_current_task_and_image(monkeypatch):
    a=adapter('F3')
    prep,wait,other=[next(t['task_id'] for t in a.state['tasks'] if t['task_id'].endswith(suffix))
                     for suffix in ('prep-a:prep',':wait','prep-b:prep')]
    assert not next(row for row in a.view()['upcoming_steps'] if row['task_id']==prep)['photo_check_available']
    assert check(a,prep)['event_result']['code']=='TASK_NOT_STARTED'
    start_manual(a,prep);complete(a,prep)
    assert check(a,prep)['event_result']['code']=='TASK_NOT_STARTED'
    start_manual(a,wait);start_manual(a,other)
    assert len(a.view()['current_actions'])==2
    assert a.send('check_requested',other)['event_result']['code']=='IMAGE_REQUIRED'
    assert a.vision_provider.calls==a.image_resolver.calls==0

    seen=[]
    observe=a.vision_provider.observe
    def record(image,checkpoint,*,timeout):
        seen.append(checkpoint)
        return observe(image,checkpoint,timeout=timeout)
    monkeypatch.setattr(a.vision_provider,'observe',record)
    event=a.make_event('check_requested',other,image_ref=REF)
    response=a.send_event(event)
    assert response['event_result']['code']=='CHECK_EXPECTED_STATE' and len(seen)==1
    task=next(t for t in a.case['plan']['plan']['cooking_tasks'] if t['task_id']==other)
    assert seen[0].target==task['label'] and seen[0].step_goal==task['instruction'][:200]
    assert response['expected_task_revisions']=={other:a.progress(other)['task_revision']}

    stale=a.make_event('check_requested',other,image_ref=REF)
    assert a.send('timer_elapsed',other)['event_result']['status']=='ACCEPTED'
    assert a.send_event(stale)['event_result']['code']=='TASK_REVISION_CONFLICT'
    replay={**a.case,'plan_version':a.state['plan_version'],'state':deepcopy(a.state),
            'event':event,'receipt':a.receipts[event['event_id']]}
    duplicate=handle_cooking_event(replay,clock=a.clock,allow_test_fixture=True,
                                   image_resolver=a.image_resolver,vision_provider=a.vision_provider)
    assert duplicate['event_result']['status']=='DUPLICATE' and a.vision_provider.calls==a.image_resolver.calls==1


def test_generic_photo_rejects_supplied_structured_result_without_analysis():
    a=adapter('F1');wait=boiling(a)
    reviewed=check(a,wait)['check_result']
    case=build_test_case('F1')
    case['plan']['plan']['recipes'][0]['cooking']['task_policies']['wait'].pop('vision_checkpoint')
    generic=adapter(case=case);key=boiling(generic)
    event=generic.make_event('check_requested',key,image_ref=REF,check_result=reviewed)
    data={**generic.case,'plan_version':generic.state['plan_version'],'state':deepcopy(generic.state),'event':event}
    for trusted,code in [(False,'CHECK_RESULT_UNTRUSTED'),(True,'CHECK_RESULT_MISMATCH')]:
        response=handle_cooking_event(data,clock=generic.clock,allow_test_fixture=True,trusted_check_result=trusted,
                                      image_resolver=generic.image_resolver,vision_provider=generic.vision_provider)
        assert response['event_result']['code']==code and response['proposed_state'] is None
    assert generic.vision_provider.calls==generic.image_resolver.calls==0


def test_generic_photo_is_unavailable_until_appliance_manual_start():
    case=build_test_case('F2')
    case['plan']['plan']['recipes'][0]['cooking']['task_policies']['heat-a'].pop('vision_checkpoint')
    a=adapter(case=case);key=a.state['tasks'][0]['task_id']
    assert a.send('appliance_approved',key)['event_result']['status']=='ACCEPTED'
    command=a.progress(key)['appliance']['command_id']
    assert a.send('appliance_status',key,trusted=True,command_id=command,
                  appliance_status='settings_applied')['event_result']['status']=='ACCEPTED'
    start_manual(a,key)
    row=a.view()['current_actions'][0]
    assert row['awaiting_manual_start'] and not row['photo_check_available']
    assert check(a,key)['event_result']['code']=='TASK_NOT_STARTED' and a.vision_provider.calls==0
    assert a.send('appliance_started',key,user_confirmed=True)['event_result']['status']=='ACCEPTED'
    assert a.view()['current_actions'][0]['photo_check_available']


def test_photo_is_optional_for_normal_progress():
    a=adapter('F1','expected');wait=boiling(a);complete(a,wait)
    assert a.state['session_status']=='finished' and a.vision_provider.calls==0


def test_mock_provider_is_blocked_outside_test_env(monkeypatch):
    monkeypatch.setenv('APP_ENV','production')
    with pytest.raises(RecognitionPermanentError,match='MOCK_NOT_ALLOWED'):MockCookingVisionProvider('expected')


def test_mock_engine_runs_same_check_flow(monkeypatch):
    monkeypatch.setenv('COOKING_ENGINE','mock')
    a=adapter('F1','not_yet');wait=boiling(a)
    response=check(a,wait)
    assert response['engine']=='mock' and response['check_result']['assessment']=='NOT_YET'


def test_rules_never_use_model_confidence_and_are_deterministic():
    checkpoint=VisionCheckpoint.model_validate(CHECKPOINTS['fixture-prep-a:wait'])
    observation={'quality_issues':[],'quality_usable':True,'target_visible':True,'target_matches_step':'YES',
                 'items':[{'item_id':'bubbles','value':'ROLLING_BOIL','uncertain':False},{'item_id':'water_level','value':'NORMAL','uncertain':False}]}
    context={'session_id':'s','plan_version':1,'task_id':'t','task_revision':1,'check_id':'c','image_ref':REF,'image_hash':'0'*64,
             'provider':{'provider':'mock','model':'m','calls':1,'elapsed_ms':0}}
    args=dict(checkpoint=checkpoint,observation=observation,context=context,elapsed_sec=10,min_elapsed_sec=0,planned_duration_sec=5,
              confirmed_extra_sec=0,prior_consecutive_retakes=0,safety_confirmation_pending=False)
    assert decide(**args)==decide(**args)
    with pytest.raises(ValueError):decide(**{**args,'observation':{**observation,'confidence':0.99}})


def test_generic_photo_stays_off_without_local_flag(monkeypatch):
    from agent.cooking.check_flow import generic_photo_enabled
    for env in ['production','dev','development']:  # dev is the deployed server
        monkeypatch.setenv('APP_ENV',env)
        assert not generic_photo_enabled()  # the flag alone never opens it outside local/test
    monkeypatch.setenv('APP_ENV','test');monkeypatch.setenv('COOKING_GENERIC_PHOTO','0')
    a=adapter();key=a.state['tasks'][0]['task_id'];start_manual(a,key)
    assert not a.view()['current_actions'][0]['photo_check_available']
    response=check(a,key)
    assert response['event_result']['code']=='CHECK_NOT_AVAILABLE' and a.vision_provider.calls==0


def advice_free(tasks):
    """Hotfix v4 T7: tasks without the light generic-photo records (code GENERIC_*), which only count retakes."""
    return [{**t, 'checks': [c for c in t['checks'] if not str(c.get('code', '')).startswith('GENERIC_')]} for t in tasks]

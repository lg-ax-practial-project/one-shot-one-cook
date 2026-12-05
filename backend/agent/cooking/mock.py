"""Deterministic development contract double. No DB, transport, LLM or timer loop."""
from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid5,NAMESPACE_URL

from agent.planning.scheduler import compatible
from .schemas import (CookingState,TaskProgress,ApplianceProgress,TaskCheck,CookingResponse,EventResult,
                      EventReceipt,ProposedChange,Command)
from .validator import (CookingRejected,fingerprint,plan_hash,policy_hash,capacities_for,
                        validate_plan,validate_state,validate_event)


def code_message(code):
    return {
      'PLAN_NOT_READY':'검증된 READY 계획만 시작할 수 있습니다.',
      'SAFETY_MINIMUM_UNMET':'서버 시각 기준 안전 최소 시간이 아직 지나지 않았습니다.',
      'CHECK_NOT_AVAILABLE':'Cooking Vision은 P0 2단계에서 제공됩니다. 사진 분석은 실행하지 않았습니다.',
      'CONFIRMATION_REQUIRED':'필수 확인 항목을 명시적으로 확인해 주세요.',
      'TASK_REVISION_CONFLICT':'이 작업의 최신 상태를 다시 불러와 주세요.',
      'DEPENDENCY_UNMET':'선행 작업을 먼저 완료해 주세요.',
      'RESOURCE_BUSY':'해당 가전·도구·작업 자원이 사용 중입니다.',
      'SETTINGS_NOT_APPLIED':'설정 승인과 전송 결과 확인이 필요합니다.',
      'APPLIANCE_START_UNCONFIRMED':'기기 앞에서 직접 시작한 뒤 시작을 확인해 주세요.',
      'ABORTED':'조리를 중단했습니다. 작동 중인 가전은 직접 확인하고 꺼 주세요.',
      'DUPLICATE_EVENT':'이미 처리된 이벤트입니다. 새 변경이나 전송은 제안하지 않습니다.',
    }.get(code,'처리 결과 코드: '+code)


def tasks_by_id(request):return {t.task_id:t for t in request.plan.plan.cooking_tasks}
def setting_for(request,task):return next((s for s in request.plan.plan.appliance_settings if s.setting_id==task.appliance_setting_ref),None)


def can_start(request,state,key):
    task=tasks_by_id(request)[key]
    progress={p.task_id:p for p in state.tasks}
    if any(progress[p].state!='done' for p in task.depends_on):return 'DEPENDENCY_UNMET'
    active=[tasks_by_id(request)[p.task_id] for p in state.tasks if p.state=='active' and p.task_id!=key]
    if not compatible(active+[task],capacities_for(request)):return 'RESOURCE_BUSY'
    desired={(r,slot) for r,slots in task.resource_assignments.items() for slot in slots}
    for other in state.tasks:
        reserved=other.state=='active' or (other.appliance and other.appliance.approval=='approved' and other.state!='done')
        if other.task_id==key or not reserved:continue
        candidate=tasks_by_id(request)[other.task_id]
        occupied={(r,slot) for r,slots in candidate.resource_assignments.items() for slot in slots
                  if other.state=='active' or r.startswith('appliance:')}
        if desired & occupied:return 'RESOURCE_BUSY'
    return None


def required_check(state,task,policy):
    if policy.confirmation=='NONE':return
    if any(c.check_type==policy.confirmation for c in task.checks):return
    identity=str(uuid5(NAMESPACE_URL,f'{state.session_id}:{task.task_id}:required:{policy.confirmation_code}'))
    task.checks.append(TaskCheck(check_id=identity,task_id=task.task_id,task_revision=task.task_revision,
        check_type=policy.confirmation,check_status='PENDING_CONFIRMATION',code=policy.confirmation_code,
        instruction=policy.confirmation_instruction))


def initialize(request,policies,now):
    state=CookingState(session_id=request.session_id,plan_id=request.plan_id,plan_version=request.plan_version+1,
        plan_hash=plan_hash(request),policy_hash=policy_hash(policies),data_origin=request.context.data_origin,
        context_hash=fingerprint(request.context),
        started_at=now,tasks=[TaskProgress(task_id=t.task_id,appliance=ApplianceProgress() if t.appliance_setting_ref else None)
                             for t in request.plan.plan.cooking_tasks])
    return state,[],'SESSION_STARTED',[]


def apply_event(request,policies,now,*,trusted_appliance_event=False):
    state=request.state.model_copy(deep=True);event=request.event;kind=event.type;payload=event.payload
    if state.session_status!='cooking':raise CookingRejected('SESSION_NOT_COOKING')
    current=next((p for p in state.tasks if p.task_id==event.task_id),None)
    task=tasks_by_id(request).get(event.task_id)
    commands=[];notices=[];code='EVENT_ACCEPTED'
    if kind=='abort':
        state.session_status='cancelled';state.ended_at=now;state.completion_reason='USER_ABORT'
        return state,commands,'ABORTED',['작동 중인 가전이 자동 정지된 것은 아닙니다. 기기를 직접 확인하고 꺼 주세요.']
    if kind=='view_previous':
        state.display_task_id=current.task_id
        return state,commands,'GUIDANCE_ONLY',[task.instruction]
    if current.state=='done':raise CookingRejected('TASK_ALREADY_DONE')
    policy=policies[current.task_id]
    if kind=='task_started':
        if current.state!='pending':raise CookingRejected('TASK_ALREADY_STARTED')
        blocked=can_start(request,state,current.task_id)
        if blocked:raise CookingRejected(blocked)
        if current.appliance and (current.appliance.approval!='approved' or current.appliance.settings_status!='applied'):
            raise CookingRejected('SETTINGS_NOT_APPLIED')
        current.state='active';current.task_revision+=1
        if current.appliance:
            notices.append('설정 승인은 가열 시작이 아닙니다. 기기를 직접 시작한 뒤 확인해 주세요.')
        else:
            current.started_at=now;required_check(state,current,policy)
    elif kind=='task_completed':
        if current.state!='active':raise CookingRejected('TASK_NOT_ACTIVE')
        if current.started_at is None:raise CookingRejected('APPLIANCE_START_UNCONFIRMED')
        if not payload.user_confirmed:raise CookingRejected('USER_COMPLETION_REQUIRED')
        if (now-current.started_at).total_seconds()<policy.min_elapsed_sec:raise CookingRejected('SAFETY_MINIMUM_UNMET')
        if policy.confirmation!='NONE' and not any(c.check_type==policy.confirmation and c.check_status=='CONFIRMED' for c in current.checks):
            raise CookingRejected('CONFIRMATION_REQUIRED')
        if current.appliance and policy.appliance_finish_required and current.appliance.device_status not in {'finished','stopped'}:
            raise CookingRejected('APPLIANCE_END_UNCONFIRMED')
        current.state='done';current.completed_at=now;current.user_completed=True;current.task_revision+=1
    elif kind in {'appliance_approved','appliance_rejected'}:
        if current.appliance is None:raise CookingRejected('TASK_HAS_NO_APPLIANCE')
        if current.state!='pending' or current.appliance.approval!='pending':raise CookingRejected('APPROVAL_ALREADY_DECIDED')
        blocked=can_start(request,state,current.task_id)
        if blocked:raise CookingRejected(blocked)
        current.task_revision+=1
        if kind=='appliance_rejected':
            current.appliance.approval='rejected'
            current.appliance.rejected_at=now
            notices.append(policy.manual_alternative or '검증된 수동 대안이 없습니다. 재계획하거나 중단해 주세요.')
            code='APPLIANCE_REJECTED_REPLAN_REQUIRED'
        else:
            setting=setting_for(request,task)
            if not setting or not setting.final_setting or setting.validation_status!='VERIFIED':raise CookingRejected('SETTING_UNVERIFIED')
            command_id='cmd_'+fingerprint([state.session_id,state.plan_id,str(event.event_id),setting.setting_id])[:32]
            current.appliance.approval='approved';current.appliance.approved_at=now
            current.appliance.settings_status='requested';current.appliance.command_id=command_id
            commands.append(Command(command_id=command_id,session_id=state.session_id,plan_id=state.plan_id,
                task_id=task.task_id,task_revision=current.task_revision,appliance_id=setting.appliance_id,
                setting_id=setting.setting_id,settings=setting.final_setting))
    elif kind=='appliance_started':
        if current.appliance is None or current.state!='active':raise CookingRejected('TASK_NOT_ACTIVE')
        if current.appliance.approval!='approved' or current.appliance.settings_status!='applied':raise CookingRejected('SETTINGS_NOT_APPLIED')
        if current.started_at is not None:raise CookingRejected('APPLIANCE_ALREADY_STARTED')
        if not payload.user_confirmed:raise CookingRejected('USER_START_CONFIRMATION_REQUIRED')
        current.started_at=now;current.appliance.confirmed_started_at=now;current.task_revision+=1
        current.appliance.device_status='unknown'  # A pre-start device report cannot complete this run.
        required_check(state,current,policy)
    elif kind=='appliance_status':
        if not trusted_appliance_event:raise CookingRejected('DEVICE_EVENT_UNTRUSTED')
        if current.appliance is None or not payload.command_id or payload.command_id!=current.appliance.command_id:
            raise CookingRejected('COMMAND_ID_MISMATCH')
        if current.appliance.approval!='approved':raise CookingRejected('APPROVAL_REQUIRED')
        if payload.appliance_status in {'settings_applied','settings_failed'}:
            if current.appliance.settings_status!='requested':raise CookingRejected('SETTINGS_RESULT_ALREADY_RECORDED')
            current.appliance.settings_status='applied' if payload.appliance_status=='settings_applied' else 'failed'
            if current.appliance.settings_status=='applied':current.appliance.settings_applied_at=now
        elif payload.appliance_status in {'running','stopped','finished','unknown'}:
            if current.appliance.settings_status!='applied':raise CookingRejected('SETTINGS_NOT_APPLIED')
            current.appliance.device_status=payload.appliance_status
            notices.append('가전 상태만으로 음식의 내부 온도·안전성·조리 완료를 확정하지 않습니다.')
        else:raise CookingRejected('DEVICE_STATUS_INVALID')
        current.appliance.last_status_at=now;current.task_revision+=1
    elif kind=='timer_elapsed':
        if current.state!='active' or current.started_at is None:raise CookingRejected('TASK_NOT_STARTED')
        if current.timer_notified:raise CookingRejected('TIMER_ALREADY_NOTIFIED')
        current.timer_notified=True;current.task_revision+=1
        notices.append('타이머 알림은 실제 조리 완료 또는 안전 조건 충족을 의미하지 않습니다.')
    elif kind=='check_requested':
        if current.state!='active' or current.started_at is None:raise CookingRejected('TASK_NOT_STARTED')
        identity=str(uuid5(NAMESPACE_URL,f'{state.session_id}:{event.event_id}:optional-vision'))
        current.checks.append(TaskCheck(check_id=identity,task_id=current.task_id,task_revision=current.task_revision,
            check_type='OPTIONAL_VISION',check_status='NOT_AVAILABLE',code='CHECK_NOT_AVAILABLE',
            instruction='P0 2단계에서 사용자 요청 기반 Vision을 연결합니다.',image_ref=payload.image_ref))
        code='CHECK_NOT_AVAILABLE'
    elif kind in {'check_cancelled','check_confirmed'}:
        check=next((c for c in current.checks if c.check_id==payload.check_id),None)
        if check is None:raise CookingRejected('CHECK_NOT_FOUND')
        if kind=='check_cancelled':
            if check.check_type!='OPTIONAL_VISION':raise CookingRejected('REQUIRED_CHECK_CANNOT_CANCEL')
            if check.check_status=='CANCELLED':raise CookingRejected('CHECK_ALREADY_CANCELLED')
            check.check_status='CANCELLED'
        else:
            if check.check_type=='OPTIONAL_VISION':raise CookingRejected('CHECK_NOT_AVAILABLE')
            if check.check_status!='PENDING_CONFIRMATION':raise CookingRejected('CHECK_ALREADY_CONFIRMED')
            if not payload.user_confirmed:raise CookingRejected('CONFIRMATION_REQUIRED')
            if current.state!='active' or current.started_at is None:raise CookingRejected('TASK_NOT_STARTED')
            check.check_status='CONFIRMED';check.confirmed_at=now;current.task_revision+=1
    else:raise CookingRejected('EVENT_NOT_SUPPORTED')
    if all(p.state=='done' for p in state.tasks):
        state.session_status='finished';state.ended_at=now;state.completion_reason='ALL_REQUIRED_TASKS_CONFIRMED'
    return state,commands,code,notices


def compute_actions(request,state,policies,now):
    actions=[];approvals=[];upcoming=[];completed=[]
    for current in state.tasks:
        task=tasks_by_id(request)[current.task_id]
        row={'task_id':task.task_id,'recipe_id':task.recipe_id,'instruction':task.instruction,'state':current.state,
            'task_revision':current.task_revision,'task_type':task.task_type,
            'elapsed_sec':max(0,(now-current.started_at).total_seconds()) if current.started_at else None,
            'started_at':current.started_at.isoformat() if current.started_at else None,
            'pending_checks':[c.model_dump(mode='json') for c in current.checks if c.check_status=='PENDING_CONFIRMATION']}
        if current.state=='done':completed.append(current.task_id);continue
        if state.session_status!='cooking':continue
        if current.state=='active':
            row['awaiting_manual_start']=bool(current.appliance and current.started_at is None)
            actions.append(row)
        else:
            blocked=can_start(request,state,current.task_id)
            row['blocked_by']=blocked;row['can_start']=not blocked and (current.appliance is None or current.appliance.settings_status=='applied')
            upcoming.append(row)
            if current.appliance and current.appliance.approval=='pending' and not blocked:
                setting=setting_for(request,task)
                approvals.append({'task_id':task.task_id,'setting_id':task.appliance_setting_ref,
                    'appliance_id':setting.appliance_id,'setting':setting.final_setting,'transport':'MOCK','remote_start':False})
    return {'current_actions':actions,'pending_approvals':approvals,'upcoming_steps':upcoming,'completed_steps':completed}


def build_response(request,old,state,policies,now,commands,code,notices,engine):
    view=compute_actions(request,state,policies,now)
    changes=[];expected={}
    old_tasks={t.task_id:t for t in old.tasks} if old else {}
    for task in state.tasks:
        before=old_tasks.get(task.task_id)
        if before is None or before.model_dump()!=task.model_dump():
            if before:expected[task.task_id]=before.task_revision
            changes.append(ProposedChange(target='task',target_id=task.task_id,before=before.model_dump(mode='json') if before else None,after=task.model_dump(mode='json')))
    changes.append(ProposedChange(target='session',target_id=state.session_id,
        before={'session_status':old.session_status,'plan_version':old.plan_version,'display_task_id':old.display_task_id} if old else None,
        after={'session_status':state.session_status,'plan_version':state.plan_version,'display_task_id':state.display_task_id}))
    event=getattr(request,'event',None)
    receipt=EventReceipt(event_id=event.event_id,session_id=state.session_id,event_hash=fingerprint(event),
        applied_plan_version=state.plan_version,code=code) if event else None
    return CookingResponse(session_id=request.session_id,plan_id=request.plan_id,data_origin=request.context.data_origin,
        engine=engine,expected_plan_version=request.plan_version,expected_task_revisions=expected,
        event_result=EventResult(event_id=str(event.event_id) if event else None,status='ACCEPTED',code=code,message=code_message(code)),
        proposed_state=state,proposed_changes=changes,proposed_commands=commands,receipt=receipt,
        notices=notices,next_expected_events=['task_started','task_completed','appliance_approved','appliance_started','abort'] if state.session_status=='cooking' else [],**view)


def reject_response(request,code,engine,status='REJECTED'):
    event=getattr(request,'event',None)
    return CookingResponse(session_id=request.session_id,plan_id=request.plan_id,data_origin=request.context.data_origin,
        engine=engine,expected_plan_version=request.plan_version,
        event_result=EventResult(event_id=str(event.event_id) if event else None,status=status,code=code,message=code_message(code)))


def execute(request,now,*,allow_test_fixture=False,trusted_appliance_event=False,engine='mock'):
    try:
        policies=validate_plan(request,allow_test_fixture)
        old=getattr(request,'state',None)
        if old is not None:
            validate_state(request,policies,now)
            event=request.event
            if request.receipt:
                receipt=request.receipt
                if receipt.event_id!=event.event_id or receipt.session_id!=request.session_id or receipt.event_hash!=fingerprint(event):
                    raise CookingRejected('EVENT_ID_CONFLICT')
                if receipt.applied_plan_version>old.plan_version:raise CookingRejected('RECEIPT_STATE_MISMATCH')
                return reject_response(request,'DUPLICATE_EVENT',engine,'DUPLICATE')
            validate_event(request)
            state,commands,code,notices=apply_event(request,policies,now,trusted_appliance_event=trusted_appliance_event)
            state.plan_version=old.plan_version+1
        else:state,commands,code,notices=initialize(request,policies,now)
        state=CookingState.model_validate(state.model_dump(mode='json'))
        candidate=SimpleNamespace(**{'plan':request.plan,'context':request.context,'session_id':request.session_id,
            'plan_id':request.plan_id,'plan_version':state.plan_version,'state':state})
        validate_state(candidate,policies,now)
        return build_response(request,old,state,policies,now,commands,code,notices,engine)
    except CookingRejected as exc:return reject_response(request,exc.code,engine)

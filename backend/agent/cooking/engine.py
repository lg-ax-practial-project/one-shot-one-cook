"""Pure progression rules shared by Graph and Mock; no schedule regeneration."""
from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid5,NAMESPACE_URL

from agent.planning.scheduler import compatible
from .schemas import (CookingState,TaskProgress,ApplianceProgress,TaskCheck,CookingResponse,EventResult,
                      EventReceipt,ProposedChange,Command)
from .validator import (CookingRejected,fingerprint,plan_hash,policy_hash,capacities_for,measurement_satisfies,
                        validate_plan,validate_state,validate_event,validate_proposal)
from .events import validate_snapshot_event
from .checks import required_check
from . import check_flow
from .check_flow import message as recognition_message


def code_message(code):
    return {
      'SESSION_STARTED':'조리를 시작했습니다. 시작할 수 있는 단계부터 진행해 주세요.',
      'EVENT_ACCEPTED':'요청을 반영했습니다. 현재 단계와 다음 단계를 확인해 주세요.',
      'PLAN_NOT_READY':'검증된 READY 계획만 시작할 수 있습니다.',
      'SAFETY_MINIMUM_UNMET':'서버 시각 기준 안전 최소 시간이 아직 지나지 않았습니다.',
      'CHECK_NOT_AVAILABLE':'이 단계에는 검수된 사진 확인 기준이 없어 사진 분석을 실행하지 않았습니다. 일반 진행은 그대로 가능합니다.',
      'CHECK_RETAKE_REQUIRED':'사진을 다시 찍어 주세요. 안내에 따라 촬영하면 다시 확인합니다.',
      'CHECK_EXPECTED_STATE':'기대 상태로 보입니다. 직접 확인한 뒤 완료를 선택해 주세요.',
      'CHECK_NOT_YET':'아직 기대 상태가 아닙니다. 안내를 확인해 주세요.',
      'CHECK_POSSIBLE_OVERCOOKING':'과조리 신호가 보입니다. 불을 줄이거나 끄는 등 안내를 확인해 주세요.',
      'CHECK_UNCERTAIN':'사진만으로 판단하기 어렵습니다. 직접 확인해 주세요.',
      'CHECK_SAFETY_NOTICE':'안전 조건을 먼저 지켜 주세요. 완료를 제안하지 않았습니다.',
      'STALE_CHECK_RESULT':'사진을 찍은 뒤 작업 상태가 바뀌었습니다. 최신 상태에서 다시 확인해 주세요.',
      'CHECK_RESULT_UNTRUSTED':'신뢰한 서버만 사진 확인 결과를 다시 적용할 수 있습니다.',
      'CHECK_RESULT_MISMATCH':'사진 확인 결과가 현재 요청과 맞지 않습니다.',
      'CHECK_NOT_PENDING':'확인을 기다리는 사진 결과가 아닙니다.',
      'CHECK_DECISION_INVALID':'이 사진 결과에 맞는 응답을 선택해 주세요.',
      'IMAGE_REQUIRED':'확인할 사진을 첨부해 주세요.',
      'EXTENSION_OUT_OF_RANGE':'제안된 범위를 넘는 추가 시간은 적용할 수 없습니다.',
      'CONFIRMATION_REQUIRED':'필수 확인 항목을 명시적으로 확인해 주세요.',
      'TASK_REVISION_CONFLICT':'이 작업의 최신 상태를 다시 불러와 주세요.',
      'DEPENDENCY_UNMET':'선행 작업을 먼저 완료해 주세요.',
      'RESOURCE_BUSY':'해당 가전·도구·작업 자원이 사용 중입니다.',
      'SETTINGS_NOT_APPLIED':'설정 승인과 전송 결과 확인이 필요합니다.',
      'SETTINGS_FAILED':'가전 설정 적용에 실패했습니다. 가열은 시작되지 않았으니 검증된 수동 대안을 사용하거나 조리 계획으로 돌아가 주세요.',
      'APPLIANCE_START_UNCONFIRMED':'기기 앞에서 직접 시작한 뒤 시작을 확인해 주세요.',
      'ABORTED':'조리를 중단했습니다. 작동 중인 가전은 직접 확인하고 꺼 주세요.',
      'DUPLICATE_EVENT':'이미 처리된 이벤트입니다. 새 변경이나 전송은 제안하지 않습니다.',
      'APPLIANCE_END_UNCONFIRMED':'가전 종료 상태가 아직 확인되지 않았습니다. 기기 상태를 확인해 주세요.',
      'STATE_EXTENSION_INVALID':'추가 조리 기록이 계획·작업 상태와 맞지 않습니다.',
      'SAFETY_MEASUREMENT_REQUIRED':'식품용 온도계로 잰 중심온도와 그 온도를 유지한 시간을 입력해 주세요. 확인 버튼만으로는 완료할 수 없습니다.',
      'SAFETY_MEASUREMENT_UNMET':'중심온도나 유지 시간이 기준에 못 미칩니다. 계속 가열한 뒤 다시 재 주세요.',
      'MEASUREMENT_NOT_EXPECTED':'이 확인 항목에는 온도 측정값을 받지 않습니다.',
      'GENERATED_POLICY_INVALID':'자동 생성 계획의 조리 진행 규칙을 확인할 수 없습니다.',
      'GENERATED_POLICY_UNVALIDATED':'코드 검증을 통과하지 않은 자동 생성 계획은 조리를 시작할 수 없습니다.',
      'GENERATED_POLICY_RULES_CHANGED':'안전 기준이 바뀌었습니다. 조리 계획을 다시 만들어 주세요.',
      'GENERATED_POLICY_MISMATCH':'자동 생성 계획의 확인 규칙이 작업과 맞지 않습니다.',
      'GENERATED_SAFETY_RULE_INVALID':'자동 생성 계획의 안전 측정 기준이 고정 기준보다 약합니다.',
    }.get(code) or recognition_message(code) or '처리 결과 코드: '+code


def tasks_by_id(request):return {t.task_id:t for t in request.plan.plan.cooking_tasks}
def setting_for(request,task):return next((s for s in request.plan.plan.appliance_settings if s.setting_id==task.appliance_setting_ref),None)


def _number(value):
    value=float(value);return str(int(value)) if value==int(value) else str(value)


def manual_guidance(request,task,policy):
    """U5 (Hotfix v4): what the user does by hand after rejecting the Mock settings, or None (then replan).

    A reviewed manual alternative wins. Otherwise only the plan's own VERIFIED setting values are restated, so no
    new temperature, time or level is created; safety confirmations are unchanged."""
    if policy.manual_alternative:return policy.manual_alternative
    setting=setting_for(request,task)
    if not setting or setting.validation_status!='VERIFIED' or not setting.final_setting:return None
    values=setting.final_setting;parts=[]
    if values.get('heat_level') is not None:parts.append(f"{values['heat_level']}단")
    if values.get('temperature_c') is not None:parts.append(_number(values['temperature_c'])+'℃')
    if values.get('power_w') is not None:parts.append(_number(values['power_w'])+'W')
    if values.get('duration_sec') is not None:
        sec=int(float(values['duration_sec']));parts.append(f"{sec//60}분"+(f" {sec%60}초" if sec%60 else ''))
    if not parts:return None
    return ('가전 연동 없이 직접 조리합니다. 기기를 '+' · '.join(parts)+'(으)로 직접 맞추고 시작한 뒤, '
            '익힘과 안전 확인은 평소처럼 진행하세요.')


def appliance_status_text(setting,progress):
    """G03 TASK 3.3: the appliance line of a task by its real state, or None without a setting.

    The value is the plan's own display_text (== final_setting, the value the Mock command carries). A decided value is
    never shown as sent, a sent value never as heating: heating starts only when the user starts the device."""
    setting=setting.model_dump() if hasattr(setting,'model_dump') else (setting or {})
    shown=setting.get('display_text')
    if not shown:return None
    progress=progress.model_dump() if hasattr(progress,'model_dump') else (progress or {})
    approval=progress.get('approval','pending');sent=progress.get('settings_status','not_requested')
    if approval=='rejected':return f'{shown} · 설정 거절 · 기기를 직접 맞춰 조리하세요'
    if approval!='approved':return f'{shown} · 자동 설정값 · 승인하면 Mock으로 전송합니다'
    if sent=='failed':return f'{shown} · 설정 전송 실패(Mock) · 기기를 직접 맞춰 조리하세요'
    if sent!='applied':return f'{shown} · 설정 전송 중(Mock)'
    if not progress.get('confirmed_started_at'):return f'{shown} · 설정 전송 완료(Mock) · 기기에서 직접 가열을 시작하세요'
    return f'{shown} · 설정 전송 완료(Mock) · 기기 시작 확인됨'


def manual_mode(request,current,policy):
    task=tasks_by_id(request)[current.task_id]
    return bool(current.appliance and current.appliance.approval=='rejected' and manual_guidance(request,task,policy))


def can_start(request,state,key):
    task=tasks_by_id(request)[key]
    progress={p.task_id:p for p in state.tasks}
    if any(progress[p].state!='done' for p in task.depends_on):return 'DEPENDENCY_UNMET'
    active=[tasks_by_id(request)[p.task_id] for p in state.tasks if p.state=='active' and p.task_id!=key]
    if not compatible(active+[task],capacities_for(request)):return 'RESOURCE_BUSY'
    desired={(r,slot) for r,slots in task.resource_assignments.items() for slot in slots}
    for other in state.tasks:
        # Release the shared appliance reservation once settings delivery fails so later tasks do not deadlock.
        reserved=other.state=='active' or (other.appliance and other.appliance.approval=='approved' and other.appliance.settings_status!='failed' and other.state!='done')
        if other.task_id==key or not reserved:continue
        candidate=tasks_by_id(request)[other.task_id]
        occupied={(r,slot) for r,slots in candidate.resource_assignments.items() for slot in slots
                  if other.state=='active' or r.startswith('appliance:')}
        if desired & occupied:return 'RESOURCE_BUSY'
    return None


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
        manual=manual_mode(request,current,policy)
        if current.appliance and not manual and (current.appliance.approval!='approved' or current.appliance.settings_status!='applied'):
            raise CookingRejected('SETTINGS_NOT_APPLIED' if current.appliance.approval!='rejected' else 'APPLIANCE_REJECTED_REPLAN_REQUIRED')
        current.state='active';current.task_revision+=1
        if manual:
            # Hand-operated: the user starts the heat themselves, so the step timer starts now (no device report).
            notices.append(manual_guidance(request,task,policy))
            current.started_at=now;current.appliance.confirmed_started_at=now;required_check(state,current,policy)
        elif current.appliance:
            notices.append('설정 승인은 가열 시작이 아닙니다. 기기를 직접 시작한 뒤 확인해 주세요.')
        else:
            current.started_at=now;required_check(state,current,policy)
    elif kind=='task_completed':
        if not payload.user_confirmed:raise CookingRejected('USER_COMPLETION_REQUIRED')
        complete(current,policy,now)
    elif kind in {'appliance_approved','appliance_rejected'}:
        if current.appliance is None:raise CookingRejected('TASK_HAS_NO_APPLIANCE')
        if current.state!='pending' or current.appliance.approval!='pending':raise CookingRejected('APPROVAL_ALREADY_DECIDED')
        blocked=can_start(request,state,current.task_id)
        if blocked:raise CookingRejected(blocked)
        current.task_revision+=1
        if kind=='appliance_rejected':
            current.appliance.approval='rejected'
            current.appliance.rejected_at=now
            guidance=manual_guidance(request,task,policy)
            notices.append(guidance or '검증된 수동 대안이 없습니다. 재계획하거나 중단해 주세요.')
            code='APPLIANCE_REJECTED_MANUAL' if guidance else 'APPLIANCE_REJECTED_REPLAN_REQUIRED'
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
            else:
                alternative=policy.manual_alternative or '검증된 수동 대안이 없으니 조리 계획으로 돌아가 재계획하거나 중단해 주세요.'
                notices.append(f'가전 설정이 적용되지 않았고 가열도 시작되지 않았습니다. {alternative}')
        elif payload.appliance_status in {'running','stopped','finished','unknown'}:
            if current.appliance.settings_status!='applied':raise CookingRejected('SETTINGS_NOT_APPLIED')
            current.appliance.device_status=payload.appliance_status
            notices.append('가전 상태만으로 음식의 내부 온도·안전성·조리 완료를 확정하지 않습니다.')
            if payload.appliance_status=='stopped':
                notices.append('가전이 정지했습니다. 기기 정지가 음식 완료를 뜻하지 않으므로 완료하기 전에 음식과 기기를 직접 확인해 주세요.')
            elif payload.appliance_status=='unknown':
                notices.append('가전 상태를 확인할 수 없습니다. 기기를 직접 확인해 주세요.')
        else:raise CookingRejected('DEVICE_STATUS_INVALID')
        current.appliance.last_status_at=now;current.task_revision+=1
    elif kind=='timer_elapsed':
        if current.state!='active' or current.started_at is None:raise CookingRejected('TASK_NOT_STARTED')
        if current.timer_notified:raise CookingRejected('TIMER_ALREADY_NOTIFIED')
        current.timer_notified=True;current.task_revision+=1
        notices.append('타이머 알림은 실제 조리 완료 또는 안전 조건 충족을 의미하지 않습니다.')
    elif kind=='check_requested':
        raise CookingRejected('EVENT_NOT_SUPPORTED')  # Routed to check_flow by execute()/Graph.
    elif kind in {'check_cancelled','check_confirmed'}:
        check=next((c for c in current.checks if c.check_id==payload.check_id),None)
        if check is None:raise CookingRejected('CHECK_NOT_FOUND')
        if kind=='check_cancelled':
            if check.check_type!='OPTIONAL_VISION':raise CookingRejected('REQUIRED_CHECK_CANNOT_CANCEL')
            if check.check_status in {'CANCELLED','CONFIRMED'}:raise CookingRejected('CHECK_ALREADY_CANCELLED')
            check.check_status='CANCELLED'
            for extension in current.extensions:
                if extension.check_id==check.check_id and extension.status=='PROPOSED':extension.status='DECLINED';extension.decided_at=now
        elif check.check_type=='OPTIONAL_VISION':
            code=confirm_vision(current,check,policy,payload,now)
        else:
            if check.check_status!='PENDING_CONFIRMATION':raise CookingRejected('CHECK_ALREADY_CONFIRMED')
            if not payload.user_confirmed:raise CookingRejected('CONFIRMATION_REQUIRED')
            if current.state!='active' or current.started_at is None:raise CookingRejected('TASK_NOT_STARTED')
            if check.check_type=='SAFETY_REQUIRED' and policy.safety_requirements:
                # A tap is not a measurement: the fixed minimum temperature and holding time must both be met.
                if payload.measurement is None:raise CookingRejected('SAFETY_MEASUREMENT_REQUIRED')
                if not measurement_satisfies(policy,payload.measurement):raise CookingRejected('SAFETY_MEASUREMENT_UNMET')
                check.measurement=payload.measurement
            elif payload.measurement is not None:raise CookingRejected('MEASUREMENT_NOT_EXPECTED')
            check.check_status='CONFIRMED';check.confirmed_at=now;current.task_revision+=1
    else:raise CookingRejected('EVENT_NOT_SUPPORTED')
    if all(p.state=='done' for p in state.tasks):
        state.session_status='finished';state.ended_at=now;state.completion_reason='ALL_REQUIRED_TASKS_CONFIRMED'
    return state,commands,code,notices


def complete(current,policy,now):
    if current.state!='active':raise CookingRejected('TASK_NOT_ACTIVE')
    if current.started_at is None:raise CookingRejected('APPLIANCE_START_UNCONFIRMED')
    if (now-current.started_at).total_seconds()<policy.min_elapsed_sec:raise CookingRejected('SAFETY_MINIMUM_UNMET')
    if policy.confirmation!='NONE' and not any(c.check_type==policy.confirmation and c.check_status=='CONFIRMED' for c in current.checks):
        raise CookingRejected('CONFIRMATION_REQUIRED')
    if (current.appliance and current.appliance.approval!='rejected' and policy.appliance_finish_required
            and current.appliance.device_status not in {'finished','stopped'}):
        raise CookingRejected('APPLIANCE_END_UNCONFIRMED')
    current.state='done';current.completed_at=now;current.user_completed=True;current.task_revision+=1


def confirm_vision(current,check,policy,payload,now):
    """CONFIRM_CHECK: the user's answer turns a photo proposal into completion or a confirmed extension."""
    if check.check_status!='PENDING_CONFIRMATION' or check.observation is None:raise CookingRejected('CHECK_NOT_PENDING')
    if check.task_revision!=current.task_revision:raise CookingRejected('STALE_CHECK_RESULT')
    if not payload.user_confirmed or payload.decision is None:raise CookingRejected('CONFIRMATION_REQUIRED')
    action=check.observation.recommended_action;decision=payload.decision
    extension=next((e for e in current.extensions if e.check_id==check.check_id and e.status=='PROPOSED'),None)
    if decision=='ACCEPT_COMPLETION':
        if action not in {'CONFIRM_COMPLETION','ASK_USER','CHECK_HEAT_AND_STATE'} or payload.confirmed_extra_sec is not None:
            raise CookingRejected('CHECK_DECISION_INVALID')
        check.check_status='CONFIRMED';check.user_decision=decision;check.confirmed_at=now
        complete(current,policy,now)  # Same safety minimum/required confirmation/appliance end gates.
        code='CHECK_COMPLETION_CONFIRMED'
    elif decision=='ACCEPT_EXTENSION':
        if action!='EXTEND_AND_RECHECK' or extension is None:raise CookingRejected('CHECK_DECISION_INVALID')
        extra=payload.confirmed_extra_sec
        if extension.proposed_extra_sec is None:
            if extra is not None:raise CookingRejected('EXTENSION_OUT_OF_RANGE')
        else:
            extra=extension.proposed_extra_sec if extra is None else extra
            if extra>extension.proposed_extra_sec:raise CookingRejected('EXTENSION_OUT_OF_RANGE')
        extension.status='CONFIRMED';extension.confirmed_extra_sec=extra;extension.decided_at=now
        check.check_status='CONFIRMED';check.user_decision=decision;check.confirmed_at=now
        current.task_revision+=1
        code='CHECK_EXTENSION_CONFIRMED'
    else:
        if payload.confirmed_extra_sec is not None:raise CookingRejected('CHECK_DECISION_INVALID')
        if extension:extension.status='DECLINED';extension.decided_at=now
        check.check_status='CONFIRMED';check.user_decision=decision;check.confirmed_at=now
        code='CHECK_DECLINED'
    return code


TIMER_STATUSES=('NOT_STARTED','WAITING_APPLIANCE_START','RUNNING','ELAPSED','NO_TIMER','DONE')


def _seconds(start,end):
    return int(max(0,(end-start).total_seconds()))


def session_clock(state,now):
    """Whole-cooking elapsed time on the server clock (final agent fixes TASK 4.1).

    Reuses CookingState.started_at/ended_at only: reading the state never moves the start, and once the session
    is finished or cancelled the elapsed time stops at ended_at."""
    if state is None:
        return {'session_started_at':None,'session_ended_at':None,'session_elapsed_sec':0}
    end=state.ended_at if state.session_status!='cooking' and state.ended_at else now
    return {'session_started_at':state.started_at.isoformat(),
            'session_ended_at':state.ended_at.isoformat() if state.ended_at else None,
            'session_elapsed_sec':_seconds(state.started_at,end)}


def task_timer(request,current,now):
    """One task's step timer, read from the existing task and appliance state (no new state machine).

    - task_elapsed_sec: time since the task really started (device start confirmed for an appliance step); it
      stops at completion.
    - timer_duration_sec: the plan's step time (a source time or a verified appliance setting; AI estimates are
      never a timer) plus extra time the user confirmed after a photo check.
    - timer_status: NOT_STARTED, WAITING_APPLIANCE_START (settings approved / step opened, device start not yet
      confirmed: no time counts), RUNNING, ELAPSED (time reached: not doneness, not completion), NO_TIMER (no step
      time with a basis), DONE.
    """
    task=tasks_by_id(request)[current.task_id]
    extra=sum(e.confirmed_extra_sec or 0 for e in current.extensions if e.status=='CONFIRMED')
    duration=task.duration_sec+extra if task.duration_sec else None
    end=current.completed_at if current.state=='done' and current.completed_at else now
    elapsed=_seconds(current.started_at,end) if current.started_at else None
    if current.state=='done':status='DONE'
    elif current.state=='active' and current.started_at is None:status='WAITING_APPLIANCE_START'
    elif duration is None:status='NO_TIMER'
    elif current.state=='pending':status='NOT_STARTED'
    elif elapsed>=duration:status='ELAPSED'
    else:status='RUNNING'
    return {'task_id':current.task_id,'task_state':current.state,'timer_status':status,
            'timer_duration_sec':duration,'task_elapsed_sec':elapsed,
            'timer_remaining_sec':max(0,duration-elapsed) if duration is not None and elapsed is not None and status!='DONE' else None,
            'timer_started_at':current.started_at.isoformat() if current.started_at else None,
            'timer_notified':current.timer_notified}


def compute_actions(request,state,policies,now):
    actions=[];approvals=[];upcoming=[];completed=[]
    for current in state.tasks:
        task=tasks_by_id(request)[current.task_id]
        row={'task_id':task.task_id,'recipe_id':task.recipe_id,'instruction':task.instruction,'state':current.state,
            'task_revision':current.task_revision,'task_type':task.task_type,
            'elapsed_sec':max(0,(now-current.started_at).total_seconds()) if current.started_at else None,
            'started_at':current.started_at.isoformat() if current.started_at else None,
            'pending_checks':[c.model_dump(mode='json') for c in current.checks if c.check_status=='PENDING_CONFIRMATION'],
            'photo_check_available':check_flow.photo_check_available(current,policies[current.task_id])}
        timer=task_timer(request,current,now)
        row.update({k:timer[k] for k in ('timer_status','timer_duration_sec','timer_remaining_sec')})
        if current.state=='done':completed.append(current.task_id);continue
        if state.session_status!='cooking':continue
        if current.state=='active':
            row['awaiting_manual_start']=bool(current.appliance and current.started_at is None)
            if manual_mode(request,current,policies[current.task_id]):
                row['manual_guidance']=manual_guidance(request,task,policies[current.task_id])
            actions.append(row)
        else:
            blocked=can_start(request,state,current.task_id)
            if not blocked and current.appliance and current.appliance.settings_status=='failed':blocked='SETTINGS_FAILED'
            manual=manual_mode(request,current,policies[current.task_id])
            row['blocked_by']=blocked;row['can_start']=not blocked and (current.appliance is None or manual or current.appliance.settings_status=='applied')
            # Hotfix v4: why a step that is not blocked by order/resources still cannot start (shown to the user).
            row['wait_reason']=blocked or (None if row['can_start'] else
                'APPROVAL_REQUIRED' if current.appliance.approval=='pending' else
                'APPLIANCE_REJECTED_REPLAN_REQUIRED' if current.appliance.approval=='rejected' else 'SETTINGS_APPLY_PENDING')
            if manual:row['manual_guidance']=manual_guidance(request,task,policies[current.task_id])
            upcoming.append(row)
            if current.appliance and current.appliance.approval=='pending' and not blocked:
                setting=setting_for(request,task)
                approvals.append({'task_id':task.task_id,'setting_id':task.appliance_setting_ref,
                    'appliance_id':setting.appliance_id,'setting':setting.final_setting,'transport':'MOCK','remote_start':False})
    return {'current_actions':actions,'pending_approvals':approvals,'upcoming_steps':upcoming,'completed_steps':completed}


def build_response(request,old,state,policies,now,commands,code,notices,engine,check_result=None,external_calls=0):
    view=compute_actions(request,state,policies,now)
    view.update(session_clock(state,now))
    view['task_timers']=[task_timer(request,t,now) for t in state.tasks]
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
    message=code_message(code)
    if event and event.type=='check_requested' and check_result is None and code!='CHECK_NOT_AVAILABLE':
        expected[event.task_id]=old_tasks[event.task_id].task_revision
        message=notices[0]
    receipt=EventReceipt(event_id=event.event_id,session_id=state.session_id,event_hash=fingerprint(event),
        applied_plan_version=state.plan_version,code=code) if event else None
    return CookingResponse(session_id=request.session_id,plan_id=request.plan_id,data_origin=request.context.data_origin,
        engine=engine,expected_plan_version=request.plan_version,expected_task_revisions=expected,
        event_result=EventResult(event_id=str(event.event_id) if event else None,status='ACCEPTED',code=code,message=message),
        proposed_state=state,proposed_changes=changes,proposed_commands=commands,receipt=receipt,
        notices=notices,check_result=check_result,external_api_calls=external_calls,next_expected_events=['task_started','task_completed','appliance_approved','appliance_started','abort'] if state.session_status=='cooking' else [],**view)


def reject_response(request,code,engine,status='REJECTED',*,retryable=False,external_calls=0):
    event=getattr(request,'event',None)
    return CookingResponse(session_id=request.session_id,plan_id=request.plan_id,data_origin=request.context.data_origin,
        engine=engine,expected_plan_version=request.plan_version,external_api_calls=external_calls,
        event_result=EventResult(event_id=str(event.event_id) if event else None,status=status,code=code,
                                 message=code_message(code),retryable=retryable))


def execute(request,now,*,allow_test_fixture=False,trusted_appliance_event=False,engine='mock',services=None):
    services=services or check_flow.CheckServices();result=None;calls=0
    try:
        policies=validate_plan(request,allow_test_fixture)
        old=getattr(request,'state',None)
        if old is not None:
            if validate_snapshot_event(request,policies,now):
                return reject_response(request,'DUPLICATE_EVENT',engine,'DUPLICATE')
            if request.state.session_status!='cooking':raise CookingRejected('SESSION_NOT_COOKING')
            if request.event.type=='check_requested':
                state,commands,code,notices,result,calls=check_flow.run(request,policies,now,services)
            else:
                state,commands,code,notices=apply_event(request,policies,now,trusted_appliance_event=trusted_appliance_event)
            state.plan_version=old.plan_version+1
        else:state,commands,code,notices=initialize(request,policies,now)
        state=validate_proposal(request,state,policies,now,commands)
        return build_response(request,old,state,policies,now,commands,code,notices,engine,result,calls)
    except CookingRejected as exc:
        return reject_response(request,exc.code,engine,retryable=getattr(exc,'retryable',False),external_calls=getattr(exc,'external_calls',calls))

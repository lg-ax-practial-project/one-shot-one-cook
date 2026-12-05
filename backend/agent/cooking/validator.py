"""Reuse Planning invariants; never relax READY to make Cooking executable."""
import hashlib,json,os
from types import SimpleNamespace
from pydantic import Field,model_validator
from agent.planning.schemas import Source
from agent.planning.validator import validate_structure,validate_appliance_plan
from agent.planning.scheduler import compatible
from .schemas import Model,TaskPolicy,CookingState
from agent.planning.appliance.models import SettingValues

TEST_ENVS={'local','dev','development','test'}


class CookingRejected(Exception):
    def __init__(self,code):self.code=code;super().__init__(code)


class CookingContractError(RuntimeError):
    def __init__(self,code):
        self.code=code;self.message='Cooking 호출 계약과 서버 실행 설정을 확인해 주세요.'
        super().__init__(code)


def fingerprint(value):
    if hasattr(value,'model_dump'):value=value.model_dump(mode='json')
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()


class PolicyVerification(Model):
    verified: bool=False


class RecipeCookingPolicy(Model):
    schema_version: str=Field(pattern=r'^cooking-policy/v1$')
    recipe_version: int=Field(ge=1,strict=True)
    source: Source
    verification: PolicyVerification
    task_policies: dict[str,TaskPolicy]


def policy_bundle(plan,task_source_refs=None):
    policies={}
    raw_by_id={r.get('recipe_id'):r for r in plan.recipes}
    for task in plan.cooking_tasks:
        recipe=raw_by_id.get(task.recipe_id)
        if not recipe or 'cooking' not in recipe:raise CookingRejected('COOKING_POLICY_MISSING')
        try:bundle=RecipeCookingPolicy.model_validate(recipe['cooking'])
        except ValueError:raise CookingRejected('COOKING_POLICY_INVALID') from None
        if bundle.recipe_version!=recipe.get('recipe_version',recipe.get('version')):raise CookingRejected('COOKING_POLICY_VERSION')
        source=bundle.source
        if not bundle.verification.verified or source.kind not in {'team_curated','manufacturer','db'} or not all([source.reference,source.checked_on,source.checked_by]):
            raise CookingRejected('COOKING_POLICY_UNVERIFIED')
        prefix=task.recipe_id+':'
        source_id=(task_source_refs or {}).get(task.task_id,task.task_id)
        if not source_id.startswith(prefix):raise CookingRejected('TASK_ID_MAPPING_REQUIRED')
        local=source_id[len(prefix):]
        if local not in bundle.task_policies:raise CookingRejected('COOKING_POLICY_MISSING')
        policies[task.task_id]=bundle.task_policies[local]
    return policies


def capacities_for(request):
    caps=dict(request.context.capacities)
    for setting in request.plan.plan.appliance_settings:
        for resource,count in setting.resource_capacities.items():caps[resource]=min(caps.get(resource,count),count)
    caps['human']=1
    return caps


def validate_plan(request,allow_test_fixture):
    plan=request.plan.plan
    origin=request.context.data_origin
    markers=[str(r.get('source',{}).get('reference',''))+' '+str(r.get('verification',{})) for r in plan.recipes]
    marked=any('TEST_FIXTURE' in x or 'synthetic' in x.lower() for x in markers)
    if origin=='TEST_FIXTURE' and (not allow_test_fixture or os.getenv('APP_ENV','local') not in TEST_ENVS):
        raise CookingRejected('TEST_FIXTURE_NOT_ALLOWED')
    if origin=='LIVE' and (marked or any(s.kind=='fixture' for s in plan.sources)):
        raise CookingRejected('TEST_FIXTURE_ORIGIN_MISMATCH')
    if plan.plan_status!='READY' or not plan.execution_ready or plan.data_mode!='live' or plan.validation_issues:
        raise CookingRejected('PLAN_NOT_READY')
    if request.plan.task_drafts:raise CookingRejected('UNEXPECTED_C0_DRAFTS')
    order={r.get('recipe_id'):i for i,r in enumerate(plan.recipes)}
    if any(t.recipe_id not in order for t in plan.cooking_tasks):raise CookingRejected('PLAN_RECIPE_REFERENCE')
    actual={(dep,t.task_id) for t in plan.cooking_tasks for dep in t.depends_on}
    if set(plan.dependencies)!=actual or len(plan.dependencies)!=len(actual):raise CookingRejected('PLAN_DAG_MISMATCH')
    if validate_structure(plan.cooking_tasks,plan.stages,capacities_for(request),order) or validate_appliance_plan(plan.appliance_settings,plan.cooking_tasks,plan.data_mode):
        raise CookingRejected('PLAN_STRUCTURE_INVALID')
    if any(s.selection_origin!='registered' for s in plan.appliance_settings):raise CookingRejected('REGISTERED_APPLIANCE_REQUIRED')
    keys={t.task_id for t in plan.cooking_tasks}
    refs=request.context.task_source_refs
    if set(refs)-keys or len(set(refs.get(k,k) for k in keys))!=len(keys):raise CookingRejected('TASK_ID_MAPPING_INVALID')
    policies=policy_bundle(plan,refs)
    return policies


def plan_hash(request):return fingerprint(request.plan.plan)
def policy_hash(policies):return fingerprint({k:v.model_dump(mode='json') for k,v in policies.items()})


def validate_state(request,policies,now):
    state=request.state
    if (state.session_id!=request.session_id or state.plan_id!=request.plan_id or state.plan_version!=request.plan_version
        or state.data_origin!=request.context.data_origin):raise CookingRejected('STATE_CONTEXT_MISMATCH')
    if state.plan_hash!=plan_hash(request) or state.policy_hash!=policy_hash(policies) or state.context_hash!=fingerprint(request.context):
        raise CookingRejected('PLAN_SNAPSHOT_CHANGED')
    tasks={t.task_id:t for t in request.plan.plan.cooking_tasks}
    progress={t.task_id:t for t in state.tasks}
    if set(tasks)!=set(progress) or len(state.tasks)!=len(progress):raise CookingRejected('STATE_TASK_REFERENCE')
    if now<state.started_at:raise CookingRejected('SERVER_CLOCK_INVALID')
    if state.session_status!='cooking' and (state.ended_at is None or not state.started_at<=state.ended_at<=now):raise CookingRejected('STATE_TIME_INVALID')
    if (state.session_status=='finished')!=(all(t.state=='done' for t in state.tasks)) and state.session_status!='cancelled':
        raise CookingRejected('STATE_COMPLETION_INVALID')
    for key,current in progress.items():
        task=tasks[key]
        if bool(current.appliance)!=bool(task.appliance_setting_ref):raise CookingRejected('STATE_APPLIANCE_MISMATCH')
        if current.state=='pending' and (current.started_at or current.completed_at):raise CookingRejected('STATE_TIME_INVALID')
        if current.state in {'active','done'} and any(progress[p].state!='done' for p in task.depends_on):raise CookingRejected('STATE_DEPENDENCY_INVALID')
        if current.started_at and not state.started_at<=current.started_at<=now:raise CookingRejected('STATE_TIME_INVALID')
        if current.state=='active' and current.started_at is None and current.appliance is None:raise CookingRejected('STATE_TIME_INVALID')
        if current.state=='done':
            if not current.started_at or not current.completed_at or not current.user_completed or not current.started_at<=current.completed_at<=now:
                raise CookingRejected('STATE_TIME_INVALID')
            if (current.completed_at-current.started_at).total_seconds()<policies[key].min_elapsed_sec:raise CookingRejected('SAFETY_MINIMUM_UNMET')
            if policies[key].confirmation!='NONE' and not any(c.check_type==policies[key].confirmation and c.check_status=='CONFIRMED' for c in current.checks):
                raise CookingRejected('STATE_CONFIRMATION_MISSING')
        if current.appliance:
            device=current.appliance
            if device.approval=='approved' and (not device.approved_at or not device.command_id or device.settings_status=='not_requested'):
                raise CookingRejected('STATE_APPROVAL_INVALID')
            if device.settings_status=='applied' and not device.settings_applied_at:raise CookingRejected('STATE_APPROVAL_INVALID')
            if current.state in {'active','done'} and (device.approval!='approved' or device.settings_status!='applied'):
                raise CookingRejected('STATE_APPROVAL_INVALID')
            if current.started_at and device.confirmed_started_at!=current.started_at:raise CookingRejected('STATE_TIME_INVALID')
            if current.state=='done' and policies[key].appliance_finish_required and device.device_status not in {'finished','stopped'}:
                raise CookingRejected('STATE_APPLIANCE_END_INVALID')
            times=[device.approved_at,device.rejected_at,device.settings_applied_at,device.confirmed_started_at,device.last_status_at]
            if any(t is not None and not state.started_at<=t<=now for t in times):raise CookingRejected('STATE_TIME_INVALID')
        for check in current.checks:
            if check.task_id!=key or check.task_revision>current.task_revision:raise CookingRejected('STATE_CHECK_REFERENCE')
            if check.check_status=='CONFIRMED' and (not check.confirmed_at or not state.started_at<=check.confirmed_at<=now):
                raise CookingRejected('STATE_CHECK_REFERENCE')
            result=check.observation
            if result is not None and (check.check_type!='OPTIONAL_VISION' or result.check_id!=check.check_id or result.task_id!=key
                or result.task_revision!=check.task_revision or result.image_ref!=check.image_ref or result.session_id!=state.session_id):
                raise CookingRejected('STATE_CHECK_REFERENCE')
            if check.check_status in {'ANALYZED','RETAKE_REQUIRED'} and result is None:raise CookingRejected('STATE_CHECK_REFERENCE')
            if check.user_decision is not None and (result is None or check.check_status!='CONFIRMED'):raise CookingRejected('STATE_CHECK_REFERENCE')
        check_ids={c.check_id for c in current.checks}
        for extension in current.extensions:
            planned=task.duration_sec
            if (extension.task_id!=key or extension.task_revision>current.task_revision or extension.planned_duration_sec!=planned
                or (extension.check_id is not None and extension.check_id not in check_ids)
                or not state.started_at<=extension.proposed_at<=now
                or (extension.decided_at and not extension.proposed_at<=extension.decided_at<=now)):
                raise CookingRejected('STATE_EXTENSION_INVALID')
    occupied=[tasks[t.task_id] for t in state.tasks if t.state=='active']
    if not compatible(occupied,capacities_for(request)):raise CookingRejected('STATE_RESOURCE_CONFLICT')
    return state


def validate_event(request):
    event=request.event;state=request.state
    if event.session_id!=state.session_id:raise CookingRejected('EVENT_SESSION_MISMATCH')
    if event.plan_version>state.plan_version:raise CookingRejected('FUTURE_VERSION')
    if event.type=='abort':
        if event.plan_version!=state.plan_version:raise CookingRejected('VERSION_CONFLICT')
        return None
    target=next((t for t in state.tasks if t.task_id==event.task_id),None)
    if target is None:raise CookingRejected('TASK_NOT_FOUND')
    if event.task_revision!=target.task_revision:raise CookingRejected('TASK_REVISION_CONFLICT')
    return target


def validate_proposal(request,state,policies,now,commands):
    state=CookingState.model_validate(state.model_dump(mode='json'))
    candidate=SimpleNamespace(plan=request.plan,context=request.context,session_id=request.session_id,
        plan_id=request.plan_id,plan_version=state.plan_version,state=state)
    validate_state(candidate,policies,now)
    tasks={p.task_id:p for p in state.tasks}
    definitions={t.task_id:t for t in request.plan.plan.cooking_tasks}
    settings={s.setting_id:s for s in request.plan.plan.appliance_settings}
    if len({c.command_id for c in commands})!=len(commands):raise CookingRejected('DUPLICATE_COMMAND')
    for command in commands:
        progress=tasks.get(command.task_id);task=definitions.get(command.task_id)
        setting=settings.get(command.setting_id)
        if (progress is None or progress.appliance is None or task is None or setting is None
            or command.session_id!=state.session_id or command.plan_id!=state.plan_id
            or task.appliance_setting_ref!=command.setting_id or setting.appliance_id!=command.appliance_id
            or progress.appliance.approval!='approved' or progress.appliance.settings_status!='requested'
            or progress.appliance.command_id!=command.command_id or progress.task_revision!=command.task_revision
            or command.settings.model_dump()!=SettingValues.model_validate(setting.final_setting).model_dump()):
            raise CookingRejected('COMMAND_PROPOSAL_INVALID')
    return state

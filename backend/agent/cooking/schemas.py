from typing import Literal
from pydantic import BaseModel,ConfigDict,Field,UUID4,AwareDatetime,StrictInt,model_validator
from agent.planning.schemas import DetailedPlanningOutput
from agent.planning.appliance.models import SettingValues
from .check_schemas import VisionCheckpoint,CookingCheckResult,CheckDecision


class Model(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False,str_strip_whitespace=True)


Origin=Literal['LIVE','TEST_FIXTURE']
TaskStateName=Literal['pending','active','done']
CheckKind=Literal['OPTIONAL_VISION','USER_CONFIRMATION','SAFETY_REQUIRED']


class CookingContext(Model):
    data_origin: Origin
    capacities: dict[str,StrictInt]=Field(default_factory=dict)
    task_source_refs: dict[str,str]=Field(default_factory=dict)

    @model_validator(mode='after')
    def nonnegative(self):
        if any(type(n) is not int or n<0 for n in self.capacities.values()):raise ValueError('invalid capacities')
        return self


class SafetyRequirement(Model):
    """Fixed measured safety gate (e.g. core temperature held for a duration). Never satisfied by a photo or a plan."""
    kind: Literal['CORE_TEMPERATURE']
    minimum_c: float=Field(gt=0,le=300)
    hold_sec: int=Field(ge=1,le=3600,strict=True)


class SafetyMeasurement(Model):
    """User-entered thermometer reading. Recorded as reported; the rule compares it to the fixed minimum."""
    temperature_c: float=Field(ge=-50,le=300)
    held_sec: int=Field(ge=0,le=7200,strict=True)
    method: Literal['FOOD_THERMOMETER']


class TaskPolicy(Model):
    origin: Literal['REVIEWED','GENERATED']='REVIEWED'  # GENERATED: code-validated generated plan, not human reviewed.
    safety_requirements: list[SafetyRequirement]=Field(default_factory=list,max_length=4)
    min_elapsed_sec: int=Field(default=0,ge=0,strict=True)
    confirmation: Literal['NONE','USER_CONFIRMATION','SAFETY_REQUIRED']='NONE'
    confirmation_code: str|None=Field(default=None,min_length=1,max_length=100)
    confirmation_instruction: str|None=Field(default=None,min_length=1,max_length=400)
    optional_vision: bool=True
    appliance_finish_required: bool=True
    manual_alternative: str|None=Field(default=None,min_length=1,max_length=500)
    manual_alternative_verified: bool=False
    vision_checkpoint: VisionCheckpoint|None=None  # Reviewed observable completion data; TEST_FIXTURE in P0.

    @model_validator(mode='after')
    def consistency(self):
        if self.confirmation!='NONE' and (not self.confirmation_code or not self.confirmation_instruction):
            raise ValueError('required confirmation needs verified instructions')
        if self.manual_alternative and not self.manual_alternative_verified:raise ValueError('unverified alternative')
        if self.safety_requirements and (self.confirmation!='SAFETY_REQUIRED' or self.confirmation_code!='CORE_MEASUREMENT_REQUIRED'):
            raise ValueError('measured safety requirements need a required measurement confirmation')
        if self.origin=='GENERATED' and self.vision_checkpoint is not None:raise ValueError('generated observation is not a reviewed checkpoint')
        return self


class TaskCheck(Model):
    check_id: str
    task_id: str
    task_revision: int=Field(ge=0,strict=True)
    check_type: CheckKind
    check_status: Literal['PENDING_CONFIRMATION','NOT_AVAILABLE','ANALYZED','RETAKE_REQUIRED','CONFIRMED','CANCELLED']
    code: str
    instruction: str
    image_ref: str|None=Field(default=None,pattern=r'^photos/img_[a-f0-9]{32}\.(jpg|png|webp)$')
    observation: CookingCheckResult|None=None  # Agent decision result of an OPTIONAL_VISION check only.
    measurement: SafetyMeasurement|None=None  # Required-measurement confirmation record only.
    user_decision: CheckDecision|None=None
    confirmed_at: AwareDatetime|None=None


class ExtensionRecord(Model):
    """Separate extra-cooking record. Never edits plan duration, timeline or the safety minimum."""
    extension_id: str=Field(min_length=1,max_length=120)
    task_id: str
    task_revision: int=Field(ge=0,strict=True)  # task_revision when proposed (request time).
    check_id: str|None=None
    planned_duration_sec: int|None=Field(default=None,ge=0,strict=True)  # Original plan estimate, copied unchanged.
    elapsed_sec: int=Field(ge=0,strict=True)  # Server clock elapsed since started_at at proposal time.
    proposed_extra_sec: int|None=Field(default=None,gt=0,strict=True)  # Only with a recipe allowed range.
    confirmed_extra_sec: int|None=Field(default=None,gt=0,strict=True)  # User confirmed extra time.
    basis: Literal['RECIPE_ALLOWED_RANGE','NO_NUMERIC_BASIS']
    basis_ref: str|None=Field(default=None,min_length=1,max_length=300)
    reason_code: str=Field(min_length=1,max_length=100)
    status: Literal['PROPOSED','CONFIRMED','DECLINED']='PROPOSED'
    proposed_at: AwareDatetime
    decided_at: AwareDatetime|None=None

    @model_validator(mode='after')
    def evidence_bound(self):
        numeric=self.basis=='RECIPE_ALLOWED_RANGE'
        if numeric!=(self.proposed_extra_sec is not None) or numeric!=bool(self.basis_ref):
            raise ValueError('numeric extension requires a recipe allowed range reference')
        if self.confirmed_extra_sec is not None and (self.status!='CONFIRMED' or not numeric or self.confirmed_extra_sec>self.proposed_extra_sec):
            raise ValueError('confirmed extension must stay inside the proposed range')
        if (self.status=='PROPOSED')!=(self.decided_at is None):raise ValueError('extension decision time mismatch')
        return self


class ApplianceProgress(Model):
    approval: Literal['pending','approved','rejected']='pending'
    command_id: str|None=None
    settings_status: Literal['not_requested','requested','applied','failed']='not_requested'
    device_status: Literal['unknown','running','stopped','finished']='unknown'
    approved_at: AwareDatetime|None=None
    rejected_at: AwareDatetime|None=None
    settings_applied_at: AwareDatetime|None=None
    confirmed_started_at: AwareDatetime|None=None
    last_status_at: AwareDatetime|None=None


class TaskProgress(Model):
    task_id: str
    state: TaskStateName='pending'
    task_revision: int=Field(default=0,ge=0,strict=True)
    started_at: AwareDatetime|None=None
    completed_at: AwareDatetime|None=None
    user_completed: bool=False
    timer_notified: bool=False
    appliance: ApplianceProgress|None=None
    checks: list[TaskCheck]=Field(default_factory=list)
    extensions: list[ExtensionRecord]=Field(default_factory=list)


class CookingState(Model):
    schema_version: Literal['cooking-state/v1']='cooking-state/v1'
    session_id: str=Field(min_length=1,max_length=120)
    plan_id: str=Field(min_length=1,max_length=120)
    plan_version: int=Field(ge=0,strict=True)  # Existing Backend mutable session version.
    plan_hash: str=Field(pattern=r'^[0-9a-f]{64}$')
    policy_hash: str=Field(pattern=r'^[0-9a-f]{64}$')
    context_hash: str=Field(pattern=r'^[0-9a-f]{64}$')
    data_origin: Origin
    session_status: Literal['cooking','finished','cancelled']='cooking'
    tasks: list[TaskProgress]=Field(min_length=1,max_length=128)
    display_task_id: str|None=None
    started_at: AwareDatetime
    ended_at: AwareDatetime|None=None
    completion_reason: Literal['ALL_REQUIRED_TASKS_CONFIRMED','USER_ABORT']|None=None


EventType=Literal['task_started','task_completed','view_previous','appliance_approved','appliance_rejected',
 'appliance_started','timer_elapsed','appliance_status','check_requested','check_cancelled','check_confirmed','abort']


class EventPayload(Model):
    user_confirmed: bool=False
    check_id: str|None=None
    image_ref: str|None=Field(default=None,max_length=180,pattern=r'^photos/img_[a-f0-9]{32}\.(jpg|png|webp)$')
    command_id: str|None=None
    appliance_status: Literal['settings_applied','settings_failed','running','stopped','finished','unknown']|None=None
    decision: CheckDecision|None=None  # check_confirmed answer for an OPTIONAL_VISION result.
    confirmed_extra_sec: int|None=Field(default=None,gt=0,strict=True)
    check_result: CookingCheckResult|None=None  # Trusted Backend re-application of an earlier result only.
    measurement: SafetyMeasurement|None=None  # check_confirmed of a CORE_MEASUREMENT_REQUIRED check only.


class CookingEvent(Model):
    event_id: UUID4
    session_id: str=Field(min_length=1,max_length=120)
    type: EventType
    plan_version: int=Field(ge=0,strict=True)
    task_id: str|None=None
    task_revision: int|None=Field(default=None,ge=0,strict=True)
    occurred_at: AwareDatetime|None=None
    payload: EventPayload=Field(default_factory=EventPayload)

    @model_validator(mode='after')
    def task_boundary(self):
        if self.type=='abort':
            if self.task_id is not None or self.task_revision is not None:raise ValueError('abort is session scoped')
        elif not self.task_id or self.task_revision is None:raise ValueError('task and revision required')
        return self


class EventReceipt(Model):
    event_id: UUID4
    session_id: str
    event_hash: str=Field(pattern=r'^[0-9a-f]{64}$')
    applied_plan_version: int=Field(ge=0,strict=True)
    code: str


class StartInput(Model):
    session_id: str=Field(min_length=1,max_length=120)
    plan_id: str=Field(min_length=1,max_length=120)
    plan_version: int=Field(ge=0,strict=True)
    plan: DetailedPlanningOutput
    context: CookingContext


class EventInput(StartInput):
    state: CookingState
    event: CookingEvent
    receipt: EventReceipt|None=None  # Backend receipt lookup, not an Agent-side ledger.


class Command(Model):
    command_id: str
    type: Literal['APPLY_SETTINGS']='APPLY_SETTINGS'
    transport: Literal['MOCK']='MOCK'
    session_id: str
    plan_id: str
    task_id: str
    task_revision: int
    appliance_id: str
    setting_id: str
    settings: SettingValues
    remote_start: Literal[False]=False


class ProposedChange(Model):
    target: Literal['session','task','display']
    target_id: str
    before: dict|None
    after: dict


class EventResult(Model):
    event_id: str|None=None
    status: Literal['ACCEPTED','REJECTED','DUPLICATE']
    code: str
    message: str
    retryable: bool=False  # Temporary external failure; never reported as a photo quality problem.


class CookingResponse(Model):
    schema_version: Literal['cooking-session/v1']='cooking-session/v1'
    session_id: str
    plan_id: str
    data_origin: Origin
    engine: Literal['mock','graph']
    expected_plan_version: int
    expected_task_revisions: dict[str,int]=Field(default_factory=dict)
    event_result: EventResult
    proposed_state: CookingState|None=None
    proposed_changes: list[ProposedChange]=Field(default_factory=list)
    proposed_commands: list[Command]=Field(default_factory=list)
    receipt: EventReceipt|None=None
    current_actions: list[dict]=Field(default_factory=list)
    pending_approvals: list[dict]=Field(default_factory=list)
    upcoming_steps: list[dict]=Field(default_factory=list)
    completed_steps: list[str]=Field(default_factory=list)
    # Final agent fixes TASK 4 (optional, additive): server-clock session time and each task's timer state.
    session_started_at: str|None=None
    session_ended_at: str|None=None
    session_elapsed_sec: int=Field(default=0,ge=0)
    task_timers: list[dict]=Field(default_factory=list)
    notices: list[str]=Field(default_factory=list)
    next_expected_events: list[str]=Field(default_factory=list)
    execution_trace: list[dict]=Field(default_factory=list)
    external_api_calls: int=Field(default=0,ge=0)  # Vision provider calls in this invocation.
    check_result: CookingCheckResult|None=None

    @model_validator(mode='after')
    def no_effect_on_rejection(self):
        if self.event_result.status!='ACCEPTED' and any([self.proposed_state,self.proposed_changes,self.proposed_commands,self.receipt]):
            raise ValueError('rejected or duplicate proposals have no new effects')
        if self.event_result.status=='ACCEPTED':
            state=self.proposed_state
            if state is None or state.plan_version!=self.expected_plan_version+1 or (
                state.session_id!=self.session_id or state.plan_id!=self.plan_id or state.data_origin!=self.data_origin):
                raise ValueError('accepted proposal must match context and next version')
            keys={t.task_id for t in state.tasks}
            if any(c.session_id!=self.session_id or c.plan_id!=self.plan_id or c.task_id not in keys for c in self.proposed_commands):
                raise ValueError('command context mismatch')
        return self

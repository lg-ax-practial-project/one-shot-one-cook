"""Optional photo check steps shared by the LangGraph nodes and the development Mock engine.

prepare → load_image → observe → decide → apply. Each step raises CookingRejected with a safe code.
Image access, preprocessing, the model call budget and error classes are Recognition's, reused as-is.
"""
from dataclasses import dataclass, replace
import os
from hashlib import sha256
from time import perf_counter
from uuid import uuid5, NAMESPACE_URL

from agent.recognition.errors import RecognitionPermanentError, MESSAGES as RECOGNITION_MESSAGES
from agent.recognition.images import preprocess_image
from agent.recognition.runtime import RecognitionLimits, recognition_runtime, safe_external_call
from .check_rules import ObservationInvalid, decide_generic, decide as decide_rules
from .check_schemas import GenericPhotoCheckpoint, GenericPhotoGuidance, ObservationItemSpec, ProviderStats
from .schemas import TaskCheck, ExtensionRecord
from .validator import CookingRejected


@dataclass
class CheckServices:
    """Server-injected dependencies. Never taken from a request body."""
    resolver: object = None
    provider: object = None
    trusted_check_result: bool = False

    def get_resolver(self):
        if self.resolver is None:
            from agent.recognition.images import StoredImageResolver
            self.resolver = StoredImageResolver()
        return self.resolver

    def get_provider(self):
        if self.provider is None:
            from .vision import configured_cooking_provider
            self.provider = configured_cooking_provider()
        return self.provider


def rejected(exc):
    error = CookingRejected(exc.code)
    error.retryable = getattr(exc, 'retryable', False)
    return error


def check_identity(state, event):
    return str(uuid5(NAMESPACE_URL, f'{state.session_id}:{event.event_id}:optional-vision'))


def consecutive_retakes(task):
    count = 0
    for check in reversed(task.checks):
        if check.check_type != 'OPTIONAL_VISION' or check.check_status == 'NOT_AVAILABLE':
            continue
        if check.task_revision != task.task_revision or check.check_status != 'RETAKE_REQUIRED':
            break
        count += 1
    return count


def generic_photo_enabled():
    # shortcut: local/test-only until the public contract (section 7.2) and Backend CAS replay cover generic photos.
    # Narrower than TEST_ENVS on purpose: the dev server runs with APP_ENV=dev.
    return os.getenv('COOKING_GENERIC_PHOTO', '').strip() == '1' and os.getenv('APP_ENV', 'local') in {'local', 'test'}


def photo_check_available(task, policy):
    if policy.vision_checkpoint is not None or not generic_photo_enabled():
        return bool(policy.optional_vision and policy.vision_checkpoint)
    return task.state == 'active' and task.started_at is not None and policy.optional_vision


def generic_checkpoint(definition, policy):
    target = (definition.label.strip() or '현재 조리 단계')[:120]
    goal = (definition.instruction.strip() or target)[:200]
    confirmation = (policy.confirmation_instruction or '').strip()[:400]
    context = (definition.task_id, target, goal, definition.task_type, confirmation)
    identity = sha256(repr(context).encode('utf-8')).hexdigest()[:24]
    item = ObservationItemSpec(
        item_id='progress_state', label='보이는 진행 상태',
        look_for='단계 설명에 명시된 시각적 기준과 사진 속 상태를 비교한다.',
        allowed_values=['NOT_YET', 'EXPECTED', 'OVERCOOKING_SIGNS'],
        expected_values=['EXPECTED'], overcook_values=['OVERCOOKING_SIGNS'],
        value_descriptions={
            'NOT_YET': '단계에 명시된 시각적 기준과 사진에서 보이는 상태가 다르다.',
            'EXPECTED': '단계에 명시된 시각적 기준이 사진에 보인다.',
            'OVERCOOKING_SIGNS': '현재 가열 단계에서 국소적으로 검게 탄 흔적이 뚜렷하게 보인다.',
        },
    )
    return GenericPhotoCheckpoint('generic:v1:' + identity, target, goal, definition.task_type, confirmation, (item,))


def prepare(request, policies, now, services):
    """Validate task id/revision (already checked by validate_event) and build the check context."""
    state = request.state;event = request.event
    task = next(t for t in state.tasks if t.task_id == event.task_id)
    definition = next(t for t in request.plan.plan.cooking_tasks if t.task_id == event.task_id)
    policy = policies[task.task_id]
    if task.state != 'active' or task.started_at is None:
        raise CookingRejected('TASK_NOT_STARTED')
    if not photo_check_available(task, policy):
        return {'available': False}
    checkpoint = policy.vision_checkpoint or generic_checkpoint(definition, policy)
    supplied = event.payload.check_result
    if supplied is not None and not services.trusted_check_result:
        raise CookingRejected('CHECK_RESULT_UNTRUSTED')
    if supplied is None and not event.payload.image_ref:
        raise CookingRejected('IMAGE_REQUIRED')
    confirmed_extra = sum(e.confirmed_extra_sec or 0 for e in task.extensions if e.status == 'CONFIRMED')
    safety_pending = policy.confirmation == 'SAFETY_REQUIRED' and not any(
        c.check_type == 'SAFETY_REQUIRED' and c.check_status == 'CONFIRMED' for c in task.checks)
    return {'available': True, 'task_id': task.task_id, 'task_revision': task.task_revision,
            'check_id': check_identity(state, event), 'image_ref': supplied.image_ref if supplied else event.payload.image_ref,
            'checkpoint': checkpoint, 'elapsed_sec': int((now - task.started_at).total_seconds()),
            'min_elapsed_sec': policy.min_elapsed_sec, 'planned_duration_sec': definition.duration_sec,
            'confirmed_extra_sec': confirmed_extra, 'prior_retakes': consecutive_retakes(task),
            'safety_pending': safety_pending, 'supplied': supplied}


def validate_supplied(request, ctx):
    """Result processing step: a result computed for another task revision is never applied."""
    result = ctx['supplied']
    if result.session_id != request.session_id or result.task_id != ctx['task_id']:
        raise CookingRejected('CHECK_RESULT_MISMATCH')
    if result.task_revision != ctx['task_revision']:
        raise CookingRejected('STALE_CHECK_RESULT')
    if (isinstance(ctx['checkpoint'], GenericPhotoCheckpoint)
            or result.check_id != ctx['check_id'] or result.checkpoint_id != ctx['checkpoint'].checkpoint_id):
        raise CookingRejected('CHECK_RESULT_MISMATCH')
    return result


def load_image(ctx, services):
    try:
        raw = services.get_resolver().resolve(ctx['image_ref'])
        return preprocess_image(raw)
    except RecognitionPermanentError as exc:
        raise rejected(exc) from None


def observe(ctx, image, services):
    try:
        provider = services.get_provider()
        if hasattr(provider, 'ready'):
            provider.ready()  # Missing key/model is a configuration error before any external call.
    except RecognitionPermanentError as exc:
        raise rejected(exc) from None
    runtime = recognition_runtime(limits=RecognitionLimits(llm_calls=0, embedding_calls=0, recipe_calls=0))
    started = perf_counter()
    key = (image.content_hash, ctx['checkpoint'].checkpoint_id)
    try:
        observation = safe_external_call(runtime, 'vision', key,
            lambda timeout: provider.observe(image, ctx['checkpoint'], timeout=timeout))
    except RecognitionPermanentError as exc:
        error = rejected(exc);error.external_calls = runtime.counts.get('vision_calls', 0)
        raise error from None
    stats = ProviderStats(provider=provider.provider, model=provider.model, calls=runtime.counts.get('vision_calls', 0),
                          elapsed_ms=round((perf_counter() - started) * 1000, 2))
    return observation, stats


def decide(request, ctx, image, observation, stats):
    context = {'session_id': request.session_id, 'plan_version': request.state.plan_version, 'task_id': ctx['task_id'],
               'task_revision': ctx['task_revision'], 'check_id': ctx['check_id'], 'image_ref': ctx['image_ref'],
               'image_hash': image.content_hash, 'provider': stats}
    try:
        if isinstance(ctx['checkpoint'], GenericPhotoCheckpoint):
            advice = decide_generic(ctx['checkpoint'], observation, elapsed_sec=ctx['elapsed_sec'],
                                    min_elapsed_sec=ctx['min_elapsed_sec'],
                                    safety_confirmation_pending=ctx['safety_pending'],
                                    prior_consecutive_retakes=ctx['prior_retakes'])
            return replace(advice, task_id=ctx['task_id'], task_revision=ctx['task_revision'],
                           check_id=ctx['check_id'], image_ref=ctx['image_ref'])
        return decide_rules(checkpoint=ctx['checkpoint'], observation=observation, context=context,
            elapsed_sec=ctx['elapsed_sec'], min_elapsed_sec=ctx['min_elapsed_sec'],
            planned_duration_sec=ctx['planned_duration_sec'], confirmed_extra_sec=ctx['confirmed_extra_sec'],
            prior_consecutive_retakes=ctx['prior_retakes'], safety_confirmation_pending=ctx['safety_pending'])
    except (ObservationInvalid, ValueError):
        raise CookingRejected('PROVIDER_RESPONSE_INVALID') from None


def instruction_for(result):
    if result.retake_guidance:
        return result.retake_guidance
    if result.extension_proposal:
        return result.extension_proposal.guidance
    return result.user_question or result.safety_notice or (result.evidence[-2] if len(result.evidence) > 1 else result.assessment)


def apply(request, now, result):
    """Record the result. Never changes task progress or appliance settings before user confirmation."""
    state = request.state.model_copy(deep=True)
    if isinstance(result, GenericPhotoGuidance):
        if result.check_id and result.task_id:
            # Hotfix v4 T7: only a retake leaves a light record (no structured result), so consecutive retakes count
            # toward the same limit as reviewed checks. Any other advice closes the run: earlier ones are cancelled.
            task = next(t for t in state.tasks if t.task_id == result.task_id)
            if any(c.check_id == result.check_id for c in task.checks):
                raise CookingRejected('CHECK_ALREADY_RECORDED')
            if result.code == 'CHECK_RETAKE_REQUIRED':
                task.checks.append(TaskCheck(check_id=result.check_id, task_id=task.task_id, task_revision=result.task_revision,
                    check_type='OPTIONAL_VISION', check_status='RETAKE_REQUIRED', code='GENERIC_RETAKE_REQUIRED',
                    instruction=result.notices[0][:400], image_ref=result.image_ref))
            else:
                for check in task.checks:
                    if check.code == 'GENERIC_RETAKE_REQUIRED' and check.check_status == 'RETAKE_REQUIRED':
                        check.check_status = 'CANCELLED'
        return state, [], result.code, list(result.notices)
    task = next(t for t in state.tasks if t.task_id == result.task_id)
    if any(c.check_id == result.check_id for c in task.checks):
        raise CookingRejected('CHECK_ALREADY_RECORDED')
    for check in task.checks:  # A newer photo supersedes an unanswered earlier proposal.
        if check.check_type == 'OPTIONAL_VISION' and check.check_status in {'PENDING_CONFIRMATION', 'ANALYZED', 'RETAKE_REQUIRED'}:
            if check.check_status == 'PENDING_CONFIRMATION':
                check.check_status = 'CANCELLED'
            for extension in task.extensions:
                if extension.check_id == check.check_id and extension.status == 'PROPOSED':
                    extension.status = 'DECLINED';extension.decided_at = now
    status = ('RETAKE_REQUIRED' if result.assessment == 'RETAKE_REQUIRED'
              else 'PENDING_CONFIRMATION' if result.user_confirmation_required else 'ANALYZED')
    task.checks.append(TaskCheck(check_id=result.check_id, task_id=task.task_id, task_revision=result.task_revision,
        check_type='OPTIONAL_VISION', check_status=status, code=result.assessment, instruction=instruction_for(result)[:400],
        image_ref=result.image_ref, observation=result))
    proposal = result.extension_proposal
    if proposal is not None:
        definition = next(t for t in request.plan.plan.cooking_tasks if t.task_id == task.task_id)
        task.extensions.append(ExtensionRecord(extension_id='ext_' + result.check_id, task_id=task.task_id,
            task_revision=result.task_revision, check_id=result.check_id, planned_duration_sec=definition.duration_sec,
            elapsed_sec=result.elapsed_sec, proposed_extra_sec=proposal.proposed_extra_sec, basis=proposal.basis,
            basis_ref=proposal.basis_ref, reason_code=proposal.reason_code, proposed_at=now))
    notices = [x for x in [result.safety_notice, instruction_for(result)] if x]
    return state, [], 'CHECK_' + result.assessment, notices


def unavailable(request, now):
    """Record the legacy placeholder for a policy that disables optional vision."""
    state = request.state.model_copy(deep=True);event = request.event
    task = next(t for t in state.tasks if t.task_id == event.task_id)
    task.checks.append(TaskCheck(check_id=check_identity(state, event), task_id=task.task_id, task_revision=task.task_revision,
        check_type='OPTIONAL_VISION', check_status='NOT_AVAILABLE', code='CHECK_NOT_AVAILABLE',
        instruction='이 단계에는 검수된 사진 확인 기준이 없어 사진 분석을 실행하지 않았습니다.', image_ref=event.payload.image_ref))
    return state, [], 'CHECK_NOT_AVAILABLE', []


def run(request, policies, now, services):
    """Sequential form used by the development Mock engine (the Graph runs the same steps as nodes)."""
    ctx = prepare(request, policies, now, services)
    if not ctx['available']:
        return unavailable(request, now) + (None, 0)
    if ctx['supplied'] is not None:
        result = validate_supplied(request, ctx);calls = 0
    else:
        image = load_image(ctx, services)
        observation, stats = observe(ctx, image, services)
        try:
            result = decide(request, ctx, image, observation, stats);calls = stats.calls
        except CookingRejected as exc:
            exc.external_calls = stats.calls
            raise
    public_result = None if isinstance(result, GenericPhotoGuidance) else result
    return apply(request, now, result) + (public_result, calls)


def message(code):
    return RECOGNITION_MESSAGES.get(code)

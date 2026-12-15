"""Pure decision rules for cooking photo checks. No I/O, no model call, no confidence-as-probability."""
import os
from .check_schemas import CookingCheckResult, CookingVisionObservation, ExpectedItem, ExtensionProposal, GenericPhotoGuidance, ImageQuality, ObservedItem

RETAKE_GUIDANCE = {
    'BLUR': '휴대폰을 고정하고 초점을 맞춘 뒤 다시 찍어 주세요.',
    'DARK': '조명을 켜거나 밝은 곳에서 다시 찍어 주세요.',
    'GLARE': '조명 반사가 생기지 않도록 각도를 조금 바꿔 다시 찍어 주세요.',
    'STEAM': '김이 잠시 빠진 뒤 렌즈를 닦고 다시 찍어 주세요. 뚜껑을 열 때 화상에 주의하세요.',
    'OCCLUDED': '손이나 도구가 음식을 가리지 않게 다시 찍어 주세요.',
    'OUT_OF_FRAME': '음식과 용기 전체가 화면 안에 들어오도록 다시 찍어 주세요.',
    'TARGET_NOT_VISIBLE': '현재 단계의 음식이 보이도록 다시 찍어 주세요.',
    'WRONG_TARGET': '지금 조리 중인 음식을 찍어 주세요. 다른 음식으로 보입니다.',
}
ISSUE_ORDER = ['STEAM', 'BLUR', 'DARK', 'GLARE', 'OCCLUDED', 'OUT_OF_FRAME']


class ObservationInvalid(ValueError):
    """The structured observation does not match the checkpoint; never a photo quality verdict."""


def retake_limit():
    try:
        value = int(os.getenv('COOKING_RETAKE_LIMIT', '3'))
    except ValueError:
        value = 3
    return min(max(value, 1), 10)


def validate_observation(checkpoint, observation):
    observation = CookingVisionObservation.model_validate(observation)
    specs = {i.item_id: i for i in checkpoint.items}
    seen = set()
    for item in observation.items:
        if item.item_id not in specs or item.item_id in seen:
            raise ObservationInvalid('OBSERVATION_ITEM_UNKNOWN')
        if item.value is not None and item.value not in specs[item.item_id].allowed_values:
            raise ObservationInvalid('OBSERVATION_VALUE_UNKNOWN')
        seen.add(item.item_id)
    return observation


def retake_reason(observation, issues):
    if issues or not observation.quality_usable:
        return issues[0] if issues else 'BLUR'
    if not observation.target_visible:
        return 'TARGET_NOT_VISIBLE'
    if observation.target_matches_step == 'NO':
        return 'WRONG_TARGET'
    return None


def decide_generic(checkpoint, observation, *, elapsed_sec, min_elapsed_sec, safety_confirmation_pending,
                   prior_consecutive_retakes=0, limit=None):
    observation = validate_observation(checkpoint, observation)
    issues = [issue for issue in ISSUE_ORDER if issue in observation.quality_issues]
    reason = retake_reason(observation, issues)
    item = next(iter(observation.items), None)
    safety = []
    if elapsed_sec < min_elapsed_sec:
        safety.append(f'안전 최소 시간({min_elapsed_sec}초)이 아직 지나지 않았습니다. 최소 시간을 지켜 주세요.')
    if safety_confirmation_pending:
        safety.append('필수 안전 확인이 남아 있습니다. 안내에 따라 직접 확인해 주세요.')

    limit = limit or retake_limit()
    if reason and prior_consecutive_retakes + 1 >= limit:
        # Hotfix v4 T7: same limit as reviewed checks (first photo + 2 retakes by default). The loop stops; nothing
        # is passed automatically: the user checks the step's state directly and required safety checks remain.
        assessment = 'UNCERTAIN'
        guidance = (f'사진 확인이 연속 {prior_consecutive_retakes + 1}회 어려워 더 찍지 않아도 돼요. '
                    '사진 없이 단계 안내의 상태를 직접 보고 판단해 주세요. 필수 안전 확인은 그대로 해야 해요.')
    elif reason:
        assessment, guidance = 'RETAKE_REQUIRED', RETAKE_GUIDANCE[reason]
    elif observation.target_matches_step == 'UNSURE':
        assessment, guidance = 'UNCERTAIN', '현재 단계의 음식인지 확실하지 않습니다. 사진 속 대상이 지금 조리 중인 음식인가요?'
    elif item is None or item.uncertain or item.value is None or not item.note.strip():
        assessment, guidance = 'UNCERTAIN', '사진만으로 진행 상태를 판단하기 어렵습니다. 단계 안내에 나온 상태와 직접 비교해 주세요.'
    elif item.value == 'OVERCOOKING_SIGNS':
        assessment = 'POSSIBLE_OVERCOOKING'
        guidance = '검게 탄 흔적이 보입니다. 실제로 타고 있다면 안전한 상태에서 화력을 줄이거나 끄고 음식 상태를 확인해 주세요.'
    elif item.value == 'NOT_YET':
        assessment = 'NOT_YET'
        guidance = '사진 속 상태가 단계 안내의 모습과 다릅니다. 직접 상태를 확인한 뒤 필요하면 조금 더 진행하고 다시 확인해 주세요.'
    else:
        assessment = 'SAFETY_NOTICE' if safety else 'EXPECTED_STATE'
        guidance = '겉모습은 단계 안내의 상태와 비슷해 보입니다.'

    notice = ('일반 사진 확인 · 보이는 상태에 대한 참고 안내입니다. ' + guidance
              + ' 내부 익힘·온도·식품 안전은 직접 확인해 주세요. 단계 완료도 사용자가 직접 확인해야 합니다.')
    return GenericPhotoGuidance('CHECK_' + assessment, (notice, *safety))


def decide(*, checkpoint, observation, context, elapsed_sec, min_elapsed_sec, planned_duration_sec,
           confirmed_extra_sec, prior_consecutive_retakes, safety_confirmation_pending, limit=None):
    """Return a CookingCheckResult. All branches are deterministic functions of the inputs."""
    limit = limit or retake_limit()
    observation = validate_observation(checkpoint, observation)
    specs = {i.item_id: i for i in checkpoint.items}
    by_id = {i.item_id: i for i in observation.items}
    observed, uncertain, evidence = [], [], []
    for spec in checkpoint.items:
        item = by_id.get(spec.item_id)
        row = ObservedItem(item_id=spec.item_id, label=spec.label, value=item.value if item else None, note=item.note if item else '')
        (uncertain if item is None or item.uncertain or item.value is None else observed).append(row)
    expected = [ExpectedItem(item_id=s.item_id, label=s.label, expected_values=s.expected_values) for s in checkpoint.items]
    issues = [x for x in ISSUE_ORDER if x in observation.quality_issues]
    quality = ImageQuality(status='POOR' if issues or not observation.quality_usable else 'GOOD', issues=issues)
    base = dict(**context, checkpoint_id=checkpoint.checkpoint_id, checkpoint_source=checkpoint.source.kind,
                image_quality=quality, observed_state=observed, uncertain_observations=uncertain, expected_state=expected,
                elapsed_sec=elapsed_sec, min_elapsed_sec=min_elapsed_sec)
    safety_lines = []
    if elapsed_sec < min_elapsed_sec:
        safety_lines.append(f'안전 최소 시간({min_elapsed_sec}초)이 아직 지나지 않았습니다. 사진과 관계없이 최소 시간을 유지해 주세요.')
    if checkpoint.photo_unverifiable_safety:
        safety_lines.append('사진으로 확인할 수 없는 항목: ' + ', '.join(checkpoint.photo_unverifiable_safety) + '. 직접 확인해 주세요.')
    safety = ' '.join(safety_lines) or None

    def result(assessment, action, *, confirm=False, question=None, extension=None, reason=None, notes=()):
        return CookingCheckResult(**base, assessment=assessment, recommended_action=action, user_confirmation_required=confirm,
            user_question=question, extension_proposal=extension, safety_notice=safety,
            retake_reason=reason, retake_guidance=(checkpoint.retake_tips.get(reason) or RETAKE_GUIDANCE[reason]) if reason else None,
            consecutive_retakes=prior_consecutive_retakes + (1 if reason else 0),
            evidence=[*evidence, *notes, '모델은 관찰만 했고 판단은 규칙으로 했습니다. 모델 확신도를 정답 확률로 쓰지 않습니다.'])

    # 1. Photo quality / target. External API failures never reach here (they are errors, not quality).
    reason = retake_reason(observation, issues)
    if issues or not observation.quality_usable:
        evidence.append('사진 품질 문제: ' + (', '.join(issues) or '판독 불가'))
    elif reason == 'TARGET_NOT_VISIBLE':
        evidence.append('현재 단계의 음식이 보이지 않습니다.')
    elif reason == 'WRONG_TARGET':
        evidence.append('보이는 대상: ' + (observation.target_description or '다른 음식'))
    if reason:
        if prior_consecutive_retakes + 1 >= limit:
            return result('UNCERTAIN', 'ASK_USER', confirm=True,
                question=f'사진 확인이 연속 {prior_consecutive_retakes + 1}회 어려웠습니다. {checkpoint.step_goal} 상태인지 직접 보고 알려 주세요.',
                notes=[f'재촬영 한도 {limit}회에 도달해 사용자 확인으로 전환했습니다.'])
        return result('RETAKE_REQUIRED', 'RETAKE', reason=reason)
    if observation.target_matches_step == 'UNSURE':
        return result('UNCERTAIN', 'ASK_USER', confirm=True, question=f'사진만으로는 {checkpoint.target}인지 확실하지 않습니다. {checkpoint.step_goal} 상태인지 직접 확인해 주세요.',
                      notes=['대상 일치 여부가 불확실합니다.'])
    # 2. Overcooking signs take precedence: they need immediate action.
    burnt = [o for o in observed if o.value in specs[o.item_id].overcook_values]
    if burnt:
        return result('POSSIBLE_OVERCOOKING', 'REDUCE_HEAT_OR_ADJUST',
                      notes=[f'{o.label}: {o.value} (과조리 신호)' for o in burnt] + [checkpoint.overcook_guidance])
    # 3. Missing or uncertain observations cannot be judged from the photo.
    if uncertain:
        return result('UNCERTAIN', 'ASK_USER', confirm=True,
                      question=f'{", ".join(o.label for o in uncertain)}을(를) 사진으로 판단하기 어렵습니다. {checkpoint.step_goal} 상태인지 직접 확인해 주세요.',
                      notes=[f'{o.label}: 불확실 {o.note}'.strip() for o in uncertain])
    evidence.extend(f'{o.label}: {o.value}' for o in observed)
    if all(o.value in specs[o.item_id].expected_values for o in observed):
        # 4. Expected state: safety minimum and photo-unverifiable safety items gate any completion proposal.
        if elapsed_sec < min_elapsed_sec:
            return result('SAFETY_NOTICE', 'KEEP_MINIMUM_TIME', notes=['관찰은 기대 상태와 같지만 안전 최소 시간 전입니다.'])
        if checkpoint.photo_unverifiable_safety and safety_confirmation_pending:
            return result('SAFETY_NOTICE', 'KEEP_MINIMUM_TIME', notes=['필수 안전 확인이 아직 완료되지 않았습니다.'])
        return result('EXPECTED_STATE', 'CONFIRM_COMPLETION', confirm=True,
                      question=f'{checkpoint.step_goal} 상태로 보입니다. 이 단계를 완료할까요?')
    # 5. Not yet. A numeric extension only inside the recipe-reviewed allowed range.
    allowed = checkpoint.allowed_extension
    if allowed is None:
        return result('NOT_YET', 'EXTEND_AND_RECHECK', confirm=True, extension=ExtensionProposal(
            basis='NO_NUMERIC_BASIS', reason_code='NOT_YET_NO_RANGE',
            guidance='아직 기대 상태가 아닙니다. 조금 더 진행한 뒤 다시 확인해 주세요. (근거 있는 시간 범위가 없어 숫자를 제안하지 않습니다)'))
    overrun = max(0, elapsed_sec - planned_duration_sec) if planned_duration_sec is not None else confirmed_extra_sec
    used = max(overrun, confirmed_extra_sec)
    remaining = allowed.max_total_extra_sec - used
    if remaining <= 0:
        return result('NOT_YET', 'CHECK_HEAT_AND_STATE', confirm=True, question=checkpoint.not_yet_question,
                      notes=[f'허용 연장 범위({allowed.max_total_extra_sec}초)를 넘었습니다.'])
    extra = min(allowed.step_sec, remaining)
    return result('NOT_YET', 'EXTEND_AND_RECHECK', confirm=True, extension=ExtensionProposal(
        proposed_extra_sec=extra, basis='RECIPE_ALLOWED_RANGE', basis_ref=allowed.source_ref, reason_code='NOT_YET_WITHIN_RANGE',
        guidance=f'아직 기대 상태가 아닙니다. 약 {extra}초 더 진행한 뒤 다시 확인해 주세요.'))

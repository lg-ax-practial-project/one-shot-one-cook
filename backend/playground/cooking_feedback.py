"""Hotfix v4 T4: what a Cooking button did, in plain Korean, next to the step it was pressed on. No Streamlit import.

The Agent returns a REJECTED result (not an exception) when an event cannot apply, so without this the screen looked
as if the button did nothing. Codes come from agent/cooking/engine.py; unknown codes stay visible as they are."""

REASONS = {
    'TASK_NOT_ACTIVE': ('이 단계는 아직 시작하지 않았어요.', "먼저 '단계 시작'을 눌러 주세요."),
    'TASK_ALREADY_STARTED': ('이미 시작한 단계예요.', '진행 중인 작업 목록에서 이어서 진행해 주세요.'),
    'TASK_ALREADY_DONE': ('이미 끝난 단계예요.', '다음 단계를 진행해 주세요.'),
    'DEPENDENCY_UNMET': ('먼저 끝내야 하는 단계가 남아 있어요.', '앞 단계를 먼저 완료해 주세요.'),
    'RESOURCE_BUSY': ('같은 손·도구·가전을 쓰는 다른 단계가 진행 중이에요.', '진행 중인 단계를 먼저 끝내 주세요.'),
    'APPROVAL_REQUIRED': ('가전 설정을 승인하거나 거절해야 시작할 수 있어요.', '아래 가전 설정을 확인하고 승인 또는 거절을 눌러 주세요.'),
    'SETTINGS_APPLY_PENDING': ('가전 설정이 아직 적용되지 않았어요.', "'Mock 설정 전송 성공 확인'을 눌러 주세요."),
    'SETTINGS_NOT_APPLIED': ('가전 설정이 아직 적용되지 않았어요.', '가전 설정을 승인하고 전송 확인을 먼저 해 주세요.'),
    'SETTINGS_FAILED': ('가전 설정 적용에 실패했어요.', '수동 조리 안내를 따르거나 재계획해 주세요.'),
    'APPLIANCE_REJECTED_REPLAN_REQUIRED': ('가전 설정을 거절했는데 검증된 수동 조리 방법이 없어요.', '조리 계획으로 돌아가 재계획하거나 중단해 주세요.'),
    'APPLIANCE_REJECTED_MANUAL': ('가전 설정을 거절했어요. 직접 조리로 진행해요.', "안내대로 기기를 직접 맞추고 '단계 시작'을 눌러 주세요."),
    'CONFIRMATION_REQUIRED': ('필수 확인이 남아 있어요.', "위의 확인 내용을 확인하고 '필수 확인 완료'를 눌러 주세요."),
    'USER_COMPLETION_REQUIRED': ('완료 확인이 필요해요.', "'단계 완료'를 다시 눌러 주세요."),
    'APPLIANCE_START_UNCONFIRMED': ('기기를 시작했는지 확인되지 않았어요.', "기기를 직접 시작한 뒤 '기기 실제 시작 확인'을 눌러 주세요."),
    'APPLIANCE_END_UNCONFIRMED': ('가전 작동이 끝났는지 확인되지 않았어요.', "'Mock 가전 종료 상태 보내기'로 종료를 알린 뒤 완료해 주세요."),
    'SAFETY_MINIMUM_UNMET': ('안전 최소 시간이 아직 지나지 않았어요.', '조금 더 조리한 뒤 다시 완료해 주세요.'),
    'APPROVAL_ALREADY_DECIDED': ('이미 승인 또는 거절한 설정이에요.', '진행 중인 작업 목록을 확인해 주세요.'),
    'SETTING_UNVERIFIED': ('검증되지 않은 설정이라 가전에 보낼 수 없어요.', '수동으로 조리해 주세요.'),
    'SESSION_NOT_COOKING': ('조리가 이미 끝났거나 중단됐어요.', '새로 조리를 시작해 주세요.'),
    'DUPLICATE_EVENT': ('같은 요청이 이미 처리됐어요.', '화면을 확인해 주세요.'),
    'WAITING': ('승인·확인을 기다리고 있어요.', '진행 중인 단계와 가전 승인 목록을 확인해 주세요.'),
    'STALE_TASK_REVISION': ('화면이 최신 상태가 아니었어요.', '다시 한 번 눌러 주세요.'),
}


def explain(code):
    """(문제, 할 일) for a result code; unknown codes are shown as the code itself."""
    return REASONS.get(code, ('처리하지 못했어요 (' + str(code) + ').', '상태를 확인하고 다시 시도해 주세요.'))


def feedback(response, key, error=None):
    """Feedback record for the step a button belonged to, or None when nothing needs saying."""
    if error is not None:
        problem, todo = explain(error)
        return {'task_id': key, 'level': 'error', 'text': problem + ' ' + todo}
    result = (response or {}).get('event_result') or {}
    notices = [n for n in (response or {}).get('notices') or [] if isinstance(n, str)]
    if result.get('status') in {'REJECTED', 'DUPLICATE'}:
        problem, todo = explain(result.get('code'))
        return {'task_id': key, 'level': 'error', 'text': problem + ' ' + todo}
    if result.get('code') not in {None, 'EVENT_ACCEPTED'} or notices:
        text = ' '.join(notices) or explain(result.get('code'))[0]
        return {'task_id': key, 'level': 'info', 'text': text}
    return None

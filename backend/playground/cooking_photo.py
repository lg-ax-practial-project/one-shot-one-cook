"""Streamlit photo check for the Cooking tab (development only). Same Agent entrypoint as the Backend."""
from copy import deepcopy
from hashlib import sha256
import os
from pathlib import Path

from agent.cooking.schemas import StartInput
from agent.cooking.validator import validate_plan
from agent.recognition.images import DevelopmentImageStore

BACKEND = Path(__file__).resolve().parents[1]
SAMPLES = BACKEND / 'playground/samples/cooking_checks'
MOCK_SCENARIOS = ['expected', 'not_yet', 'overcooked', 'blur', 'steam', 'wrong_target', 'uncertain', 'temporary_error', 'permanent_error']
ASSESSMENT_LABEL = {'RETAKE_REQUIRED': '재촬영 필요', 'EXPECTED_STATE': '기대 상태', 'NOT_YET': '아직 덜 됨',
                    'POSSIBLE_OVERCOOKING': '과조리 의심', 'UNCERTAIN': '판단 불가', 'SAFETY_NOTICE': '안전 안내'}


class CookingPhotoStore(DevelopmentImageStore):
    """Private local store using the Backend's photos/img_<hex> reference shape."""
    prefix = 'photos'

    def save(self, raw):
        from uuid import uuid4
        from agent.recognition.images import preprocess_image
        preprocess_image(raw, self.limits)
        ref = f'photos/img_{uuid4().hex}.jpg'
        path = self.path_for(ref);path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('xb') as output:
            output.write(raw)
        return ref


def photo_store():
    return CookingPhotoStore(BACKEND / '.local/cooking-images')


def provider_for(st):
    choice = st.session_state.get('cooking_vision_provider', 'Mock')
    if choice == 'OpenAI':
        from agent.cooking.openai_vision import OpenAICookingVisionProvider
        return OpenAICookingVisionProvider()
    from agent.cooking.vision import MockCookingVisionProvider
    return MockCookingVisionProvider(st.session_state.get('cooking_vision_scenario', 'expected'))


def render_provider_settings(st):
    with st.expander('사진 확인 Provider (개발 설정)'):
        st.radio('Provider', ['Mock', 'OpenAI'], key='cooking_vision_provider', horizontal=True)
        if st.session_state.get('cooking_vision_provider', 'Mock') == 'Mock':
            st.selectbox('Mock 시나리오', MOCK_SCENARIOS, key='cooking_vision_scenario')
        else:
            st.caption('실제 OpenAI 호출입니다. 모델: ' + ((os.getenv('COOKING_VISION_MODEL') or os.getenv('RECOGNITION_VISION_MODEL') or '미설정')))


def sample_files():
    if not SAMPLES.is_dir():
        return []
    return sorted(p.name for p in SAMPLES.iterdir() if p.suffix.lower() in {'.jpg', '.jpeg', '.png', '.webp'})


def latest_vision(progress):
    return next((c for c in reversed(progress['checks']) if c['check_type'] == 'OPTIONAL_VISION'), None)


def render_result(st, result):
    """Observation first, then the rule-based Agent judgement, then the next action (SPEC-006 order)."""
    if str(result['provider']).lower().startswith('mock'):
        st.caption('Mock 사진 확인 · 실제 사진 분석이 아닙니다.')
    st.markdown('**① 사진에서 관찰한 것**')
    st.write({'관찰 상태': {o['label']: o['value'] for o in result['observed_state']},
              '불확실': [o['label'] for o in result['uncertain_observations']], '사진 품질': result['image_quality']})
    st.markdown('**② Agent 판단 (규칙)**')
    st.write({'판단': ASSESSMENT_LABEL[result['assessment']] + ' (' + result['assessment'] + ')',
              '기대 상태': {e['label']: e['expected_values'] for e in result['expected_state']},
              '경과/최소(초)': [result['elapsed_sec'], result['min_elapsed_sec']]})
    st.markdown('**③ 다음 행동**')
    st.write({'권장 행동': result['recommended_action']})
    st.caption(f"체크 지점 {result['checkpoint_id']} · {result['checkpoint_source']} · 요청 시점 task_revision "
               f"{result['task_revision']} · Provider {result['provider']}")
    if result['retake_guidance']:
        st.warning('재촬영 안내(' + result['retake_reason'] + '): ' + result['retake_guidance'])
    if result['safety_notice']:
        st.error('안전 안내: ' + result['safety_notice'])
    if result['user_question']:
        st.info(result['user_question'])
    if result['extension_proposal']:
        p = result['extension_proposal']
        st.info('추가 조리 제안 · ' + p['guidance'] + (' (근거: ' + p['basis_ref'] + ')' if p['basis_ref'] else ''))
    with st.expander('근거'):
        for line in result['evidence']:
            st.write('- ' + line)


def render_photo_check(st, adapter, row, action):
    """Upload or choose a sample, then send check_requested with a stored image_ref."""
    key = row['task_id'];progress = adapter.progress(key)
    if not row.get('photo_check_available'):
        st.caption('이 단계는 사진 확인 기준이 없습니다. 사진 없이 진행하세요.')
        return
    policies = validate_plan(StartInput.model_validate(adapter.case), adapter.test_fixture)
    if policies[key].vision_checkpoint is None:
        st.caption('선택 기능 · 사진으로 현재 단계의 겉모습을 확인할 수 있습니다.')
    else:
        st.caption('선택 기능 · TEST_FIXTURE 체크 지점 (실제 레시피 검수 데이터 아님). 사진 없이도 단계 완료가 가능합니다.')
    uploaded = st.file_uploader('조리 중 사진', type=['jpg', 'jpeg', 'png', 'webp'], key='cooking_photo_upload_' + key)
    samples = sample_files()
    sample = st.selectbox('또는 평가 샘플', ['(선택 안 함)'] + samples, key='cooking_photo_sample_' + key) if samples else None
    raw = uploaded.getvalue() if uploaded else ((SAMPLES / sample).read_bytes() if sample and sample != '(선택 안 함)' else None)
    cache = st.session_state.setdefault('cooking_photo_cache', {})
    if st.button('사진 확인 요청', key='cooking_check_' + key, disabled=raw is None):
        digest = sha256(raw).hexdigest()
        cache_key = (adapter.state['started_at'], adapter.state['plan_hash'], adapter.state['policy_hash'],
                     key, progress['task_revision'], digest)
        if cache_key in cache:
            st.session_state['cooking_response'] = deepcopy(cache[cache_key])
            st.session_state['cooking_photo_reused'] = True
        else:
            st.session_state.pop('cooking_photo_reused', None)
            try:
                ref = photo_store().save(raw)
                adapter.vision_provider = provider_for(st);adapter.image_resolver = photo_store()
                action('check_requested', key, image_ref=ref)
                response = st.session_state.get('cooking_response')
                if response and response['event_result']['status'] == 'ACCEPTED':
                    cache[cache_key] = deepcopy(response)
            except Exception as e:
                st.session_state['cooking_error'] = getattr(e, 'code', 'PHOTO_CHECK_FAILED') + ': 사진 파일과 Provider 설정을 확인해 주세요.'
        st.rerun()
    if st.session_state.get('cooking_photo_reused'):
        st.caption('같은 사진·같은 작업 버전 결과를 재사용했습니다(Provider 재호출 없음).')
    check = latest_vision(progress)
    if check is None or check['observation'] is None:
        if check and check['check_status'] == 'NOT_AVAILABLE':
            st.info('CHECK_NOT_AVAILABLE · 이 단계에는 검수된 사진 기준이 없습니다.')
        return
    result = check['observation']
    with st.container(border=True):
        st.write('최근 사진 확인 · ' + check['check_status'])
        render_result(st, result)
        if check['check_status'] == 'PENDING_CONFIRMATION':
            action_name = result['recommended_action']
            if action_name in {'CONFIRM_COMPLETION', 'ASK_USER', 'CHECK_HEAT_AND_STATE'}:
                if st.button('직접 확인했어요 · 단계 완료', key='cooking_vision_done_' + check['check_id']):
                    action('check_confirmed', key, check_id=check['check_id'], user_confirmed=True, decision='ACCEPT_COMPLETION');st.rerun()
            if action_name == 'EXTEND_AND_RECHECK':
                if st.button('추가 조리 확인', key='cooking_vision_extend_' + check['check_id']):
                    action('check_confirmed', key, check_id=check['check_id'], user_confirmed=True, decision='ACCEPT_EXTENSION');st.rerun()
            if st.button('제안 거절', key='cooking_vision_decline_' + check['check_id']):
                action('check_confirmed', key, check_id=check['check_id'], user_confirmed=True, decision='DECLINE');st.rerun()
        if check['check_status'] in {'PENDING_CONFIRMATION', 'ANALYZED', 'RETAKE_REQUIRED'}:
            if st.button('사진 확인 취소', key='cooking_cancel_' + check['check_id']):
                action('check_cancelled', key, check_id=check['check_id']);st.rerun()
        if adapter.test_fixture and st.button('시험: 오래된 task_revision 결과 적용', key='cooking_vision_stale_' + check['check_id']):
            stale_apply(st, adapter, key, result);st.rerun()


def stale_apply(st, adapter, key, result):
    """Simulate Backend re-application of a result computed for an older task_revision."""
    from agent.entrypoints import handle_cooking_event
    stale = deepcopy(result);stale['task_revision'] = max(0, adapter.progress(key)['task_revision'] - 1)
    if stale['task_revision'] == adapter.progress(key)['task_revision']:
        st.session_state['cooking_error'] = 'STALE_TEST_UNAVAILABLE: task_revision 0에서는 오래된 결과를 만들 수 없습니다.';return
    event = adapter.make_event('check_requested', key, image_ref=result['image_ref'], check_result=stale)
    response = handle_cooking_event({**adapter.case, 'plan_version': adapter.state['plan_version'], 'state': deepcopy(adapter.state),
        'event': event}, clock=adapter.clock, allow_test_fixture=adapter.test_fixture, trusted_check_result=True)
    st.session_state['cooking_response'] = response  # Rejected: never applied to the local state.

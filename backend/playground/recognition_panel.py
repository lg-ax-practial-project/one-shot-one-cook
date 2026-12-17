"""Agent test screen: photo, text or link -> real Recognition -> menu choice -> conditions -> real Planning.

Models and providers come from the environment (backend/.env or the launcher). This screen has no model,
provider, temperature, prompt or graph controls. Every real Agent call happens only when a button is
pressed; results stay in this browser session, so selecting a menu or refreshing never calls a model again.
"""
import os
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from agent.entrypoints import (run_ingredient_recognition, run_menu_recognition_detailed, run_menu_request,
                               run_selected_menu_planning)
from agent.recognition.errors import RecognitionPermanentError
from agent.recognition.images import DevelopmentImageStore
from agent.reference_video.search import VideoError
from playground import menu_source_view, recommendation_adapter, user_messages
from playground.agent_runs import code_version, error_code, record, render_runs, timed, NOT_MEASURED
from playground.plan_view import render_user_plan
from playground.planning_result import render_plan_summary
from playground.recognition_state import add_usage, invalidate, new_input, signature
from playground.video_messages import video_message, youtube_link, youtube_link_refusal

BACKEND = Path(__file__).resolve().parents[1]
SAMPLES = BACKEND / 'playground/samples/recognition'
TEXT, INGREDIENTS, PHOTO, DISH, VIDEO, URL = ('텍스트 (메뉴명·자연어 추천)', '재료 목록', '재료 사진', '완성 음식 사진',
                                              'YouTube 링크', '일반 레시피 URL')
KINDS = [TEXT, INGREDIENTS, PHOTO, DISH, VIDEO, URL]
DETAILED, ORIGINAL = '상세 자동 생성 (앱과 같은 방식 · LLM 최대 2회)', '원본 레시피 그대로 (LLM 없음)'
SPICY_NONE = '안매움'  # a value the recommendation safety policy recognises as a no-spicy restriction


def image_store():
    session = os.getenv('PLAYGROUND_IMAGE_DIR')
    root = Path(session) if session else BACKEND / '.local/recognition-images'
    return root


def recipe_base(recipe_id):
    """Base servings written in the stored original, or None. Read-only DB lookup, no model call."""
    from agent.planning.repository import LiveRecipeRepository
    original = LiveRecipeRepository().get_original(recipe_id) or {}
    return original.get('base_servings')


def names(text):
    return list(dict.fromkeys(x.strip() for x in text.replace('\n', ',').split(',') if x.strip()))


def save_run(stage, request, output, elapsed, *, stats=None, error=None, note=None):
    import streamlit as st
    record(st.session_state, stage, request, output, elapsed, stats=stats, error=error_code(error) if error else None, note=note)


def show_error(st, exc):
    if isinstance(exc, VideoError):
        st.error(video_message(error_code(exc)))
        return
    user_messages.show_failure(st, exc)


def read_photo(st, kind):
    upload = st.file_uploader(kind + ' 업로드', type=['jpg', 'jpeg', 'png', 'webp'], key='recognition_upload')
    if upload is not None:
        return upload.getvalue(), upload.name
    samples = sorted(p.name for p in SAMPLES.glob('*') if p.is_file() and p.suffix.lower() in {'.jpg', '.jpeg', '.png', '.webp'})
    if samples:
        source = st.selectbox('또는 로컬 샘플 사진', ['선택 안 함'] + samples, key='recognition_sample')
        if source != '선택 안 함':
            path = (SAMPLES / source).resolve()
            if path.is_relative_to(SAMPLES.resolve()):
                try:
                    with path.open('rb') as f:
                        return f.read(10 * 1024 * 1024 + 1), source
                except OSError:
                    st.error('샘플을 읽을 수 없습니다.')
    return None, ''


def submit(st, kind, raw, text, token):
    invalidate(st.session_state, 'input')
    for key in ['recognition_dish', 'recognition_video_requested']:
        st.session_state.pop(key, None)
    if kind in {PHOTO, DISH}:
        session = st.session_state.setdefault('recognition_session', uuid4().hex)
        store = DevelopmentImageStore(image_store() / ('session_' + session))
        store.cleanup()
        ref = store.save(raw)
        if kind == PHOTO:
            request = {'image_ref': ref}
            detail, elapsed, exc = timed(lambda: run_ingredient_recognition(request, resolver=store, detailed=True))
            stats = (detail or {}).get('analysis', {}).get('statistics') or getattr(exc, 'statistics', None)
            save_run('Recognition · 재료 사진', request, detail, elapsed, stats=stats, error=exc)
            if exc:
                raise exc
            st.session_state['recognition_vision'] = detail
            st.session_state['recognition_edit'] = ', '.join(x['name'] for x in detail['result']['ingredients'])
            add_usage(st.session_state, stats or {})
            return
        run_menu_request_step(st, {'kind': 'DISH_PHOTO', 'image_ref': ref}, '음식 사진', resolver=store)
        return
    if kind == INGREDIENTS:
        st.session_state['recognition_pending_ingredients'] = names(text)
        st.session_state['recognition_edit'] = ', '.join(names(text))
        return
    refused = youtube_link_refusal(text) if kind in {TEXT, VIDEO} else None
    if refused:
        raise VideoError(refused)
    if kind == TEXT and youtube_link(text):
        st.info('YouTube 링크라서 영상 링크 경로로 처리해요. 메뉴명 검색이나 웹 레시피 검색은 하지 않아요.')
        kind = VIDEO
    if kind == VIDEO:
        from playground.video_panel import submit_shared_video
        started_at = timed(lambda: submit_shared_video(text, token))
        save_run('Recognition · YouTube 링크 접수', {'url': text}, None, started_at[1], error=started_at[2],
                 note='영상 분석은 백그라운드 작업입니다. 호출 수는 아래 공유 영상 분석·통계에 표시됩니다.')
        if started_at[2]:
            raise started_at[2]
        return
    run_menu_request_step(st, {'kind': 'TEXT', 'text': text}, '텍스트')


def run_menu_request_step(st, request, label, resolver=None, **options):
    """One Agent common-path call (Recognition, then DB menu or the existing menu-source step)."""
    allow = bool(st.session_state.get('recognition_allow_web', False))
    out, elapsed, exc = timed(lambda: run_menu_request(request, resolver=resolver, allow_external=allow, **options))
    save_run('Agent · 메뉴 요청 (' + label + ')', {**request, 'allow_external': allow}, out, elapsed,
             stats=menu_source_view.usage(out) if out else getattr(exc, 'statistics', None), error=exc,
             note='음식 사진의 Vision 호출 수·토큰은 recognize_dish 내부 runtime이라 NOT_MEASURED입니다. '
                  '웹 검색 호출 수는 Recognition 호출 수에 더해 표시합니다.')
    if exc:
        raise exc
    st.session_state['recognition_menu_request'] = out
    if out.get('dish_observation'):
        st.session_state['recognition_dish'] = out['dish_observation']
    result = out.get('recognition')
    if result:
        st.session_state['recognition_result'] = result
        st.session_state['recognition_candidates'] = result['candidates']
        if out.get('decision') == 'COMPONENT_DISHES':
            st.session_state['recognition_candidates'] = menu_source_view.component_candidates(out)
    add_usage(st.session_state, menu_source_view.usage(out))


def recommendation_conditions(st):
    with st.expander('추천 조건 (선택)'):
        excluded = names(st.text_input('제외할 재료 (쉼표)', key='recognition_excluded'))
        required = names(st.text_input('반드시 들어갈 재료 (쉼표)', key='recognition_required'))
        allergens = names(st.text_input('알레르기 재료 (쉼표)', key='recognition_allergens'))
        no_spicy = st.checkbox('맵지 않은 메뉴만', key='recognition_no_spicy')
        style = st.text_input('기타 선호 (예: 국물 요리, 간단한 반찬)', key='recognition_style')
    hard = {k: v for k, v in {'excluded_ingredients': excluded, 'required_ingredients': required, 'allergens': allergens}.items() if v}
    if no_spicy:
        hard['spicy'] = SPICY_NONE
    return {'hard_constraints': hard, 'preferences': {'style': style.strip()} if style.strip() else {}}


def render_ingredient_step(st, confirmed_default):
    st.subheader('재료 확인 · 수정')
    edited = st.text_input('확정 재료 (추가·제거, 쉼표 구분)', key='recognition_edit')
    vision = st.session_state.get('recognition_vision')
    uncertain = [x['name'] for x in vision['result']['uncertain_ingredients']] if vision else []
    accepted = st.multiselect('불확실 재료 중 직접 확인한 항목', uncertain, key='recognition_uncertain_choices') if uncertain else []
    confirmed = list(dict.fromkeys(names(edited) + accepted)) or confirmed_default
    conditions = recommendation_conditions(st)

    def saved(request, result, elapsed, exc):
        save_run('Recognition · 재료 추천', request, result, elapsed,
                 stats=(result or {}).get('statistics') or getattr(exc, 'statistics', None), error=exc)
    recommendation_adapter.controls(st, confirmed, runner=run_menu_recognition_detailed, conditions=conditions, on_result=saved)


def render_recognition_result(st):
    vision = st.session_state.get('recognition_vision')
    dish = st.session_state.get('recognition_dish')
    result = st.session_state.get('recognition_result')
    if not (vision or dish or result or 'recognition_pending_ingredients' in st.session_state):
        return
    st.header('2. 인식 결과')
    if vision:
        out = vision['result']
        st.write(f"사진 판정: **{out['status']}** · 분석 가능 {out.get('analysis_possible')}")
        if out.get('retake'):
            st.warning('다시 찍기 필요 · ' + out['retake']['reason'] + ' · ' + out['retake']['guidance'])
        cols = st.columns(2)
        cols[0].markdown('**인식 재료 (정규화)**')
        cols[0].write(', '.join(x['name'] for x in out['ingredients']) or '없음')
        cols[1].markdown('**추가 확인 필요**')
        cols[1].write(', '.join(f"{x['name']} ({x['reason']})" for x in out['uncertain_ingredients']) or '없음')
        if out.get('quality_issues'):
            st.caption('사진 품질 이슈: ' + ', '.join(out['quality_issues']))
    if dish:
        if dish['status'] == 'identified':
            st.write(f"음식 사진 판정: **{dish['dish_name']}** → 같은 이름으로 DB 메뉴를 검색했습니다 (없으면 웹 레시피 확보).")
        elif dish['status'] == 'retake':
            st.warning('다시 찍기 필요 · ' + dish['retake']['reason'] + ' · ' + dish['retake']['guidance'])
        else:
            st.info('음식을 특정하지 못했습니다 (unclear). 메뉴명을 텍스트로 입력해 보세요.')
    if vision or 'recognition_pending_ingredients' in st.session_state:
        render_ingredient_step(st, st.session_state.get('recognition_pending_ingredients', []))
    if result:
        stats = result.get('statistics', {})
        # v3 TASK 1.3: the user area shows the reason and the next action; codes stay in the diagnostics.
        st.write('**' + user_messages.status_text(result['status']) + '**')
        if user_messages.condition_text(stats.get('text_conditions')):
            st.caption('문장에서 읽은 조건: ' + user_messages.condition_text(stats['text_conditions']))
        for reason, action in user_messages.explain(result['status'], result.get('issues')):
            st.info(f'{reason} {action}')
        if user_messages.seasoning_only(result):
            render_add_main(st, user_messages.carried_ingredients(result))
        with st.expander('개발자 진단 (Recognition 코드)'):
            st.write({'status': result['status'], 'issues': result.get('issues') or [],
                      'policy_version': stats.get('policy_version'),
                      **({'text_conditions': stats['text_conditions']} if stats.get('text_conditions') else {})})
        if result.get('safety_notice'):
            st.warning(result['safety_notice'])
        if result.get('lookup_basis') == 'COMPONENT_DISHES':
            st.info(f"'{result['identified_menu']}'은(는) DB에 없어 구성 요리 후보를 보여줍니다. 같은 메뉴로 확정하지 않으니 직접 고르세요.")
    render_spelling_check(st, st.session_state.get('recognition_menu_request'))
    menu_source_view.render(st, st.session_state.get('recognition_menu_request'))


def render_spelling_check(st, menu_request):
    """U-06 / DEV-R02: a misspelt menu name is asked about; nothing is switched or searched without the user."""
    near = (menu_request or {}).get('spelling_suggestions') or []
    if not near:
        return
    typed = menu_request.get('menu')
    with st.container(border=True):
        st.markdown(f"**혹시 {near[0]['title']}{'을' if user_messages.has_final(near[0]['title']) else '를'} 말씀하신 건가요?**")
        st.caption(f"'{typed}'와(과) 같은 이름의 메뉴가 DB에 없어요. 비슷한 이름의 메뉴를 찾았어요. 고르기 전에는 다른 메뉴로 바꾸거나 웹에서 찾지 않아요.")
        cols = st.columns(len(near) + 1)
        for i, item in enumerate(near):
            if cols[i].button(f"네, {item['title']}", key=f'recognition_spelling_{i}'):
                run_menu_request_step(st, {'kind': 'TEXT', 'text': item['title']}, '텍스트 · 철자 확인 후보 선택')
                st.rerun()
        if cols[-1].button(f"아니요, '{typed}' 그대로 찾기", key='recognition_spelling_keep'):
            run_menu_request_step(st, {'kind': 'TEXT', 'text': menu_request.get('menu') or typed}, '텍스트 · 입력 이름 유지',
                                  check_spelling=False)
            st.rerun()


def render_add_main(st, carried):
    """v3 TASK 1.1: keep what was recognised and add a main ingredient to it (no new recognition of the old input)."""
    if carried:
        st.caption('인식한 재료(유지): ' + ', '.join(carried))
    added = names(st.text_input('추가할 주재료 (쉼표 구분, 예: 닭고기)', key='recognition_add_main'))
    if st.button('주재료를 추가해 다시 추천', key='recognition_add_main_submit', disabled=not added):
        text = ', '.join(dict.fromkeys(carried + added))
        invalidate(st.session_state, 'input')
        run_menu_request_step(st, {'kind': 'TEXT', 'text': text}, '텍스트 · 주재료 추가')
        st.rerun()


def candidate_rows(candidates, details):
    rows = []
    for rank, c in enumerate(candidates, 1):
        d = details.get(c['recipe_id'], {})
        rows.append({'순위': rank, '메뉴': c.get('menu_name'), '추천 상태': c.get('recommendation_status') or d.get('recommendation_status') or '-',
                     '적합도': c.get('fit_score', d.get('fit_score', '-')),
                     '사용 재료': ', '.join(c.get('matched_ingredients') or d.get('matched_ingredients') or []),
                     '부족 재료': ', '.join(c.get('missing_ingredients') or d.get('missing_ingredients') or c.get('additional_ingredients') or []),
                     '기본 조미료(보유 미확인)': ', '.join(c.get('missing_seasonings') or d.get('missing_basic_seasonings') or []),
                     '추천 이유': c.get('explanation') or d.get('explanation') or ' · '.join(c.get('reasons') or []) or d.get('reason') or '-',
                     '점수 근거': ' · '.join(c.get('reasons') or []) or d.get('reason') or '-',
                     '레시피 출처': f"DB {c['recipe_id']} v{c.get('recipe_version')} · {c.get('retrieval_method') or d.get('candidate_source') or '-'}",
                     '검수': c.get('review_status', '-'),
                     '인기도': c.get('popularity_status') or d.get('popularity_status') or NOT_MEASURED})
    return rows


def owned_ingredients(state):
    """U-04 / REVIEW-R10: the ingredients the user confirmed for the recommendation, as planning-context/v1
    recognized_ingredients. Vision guesses the user did not confirm, and lists typed but never confirmed, are not
    sent: "not sent" means UNKNOWN in Planning, never "the user has none". Missing ones stay in the recipe."""
    confirmed = state.get('recognition_confirmed') or []
    seen = {x['name'] for x in ((state.get('recognition_vision') or {}).get('result') or {}).get('ingredients') or []}
    out = []
    for name in dict.fromkeys(n.strip() for n in confirmed if isinstance(n, str) and n.strip()):
        out.append({'name': name[:60], 'origin': 'recognition' if name in seen else 'user_input', 'confirmed_by_user': True})
    return out[:80]


def render_plan_conditions(st, selected, by_id):
    st.header('4. 조리 조건')
    owned = owned_ingredients(st.session_state)
    if owned:
        st.caption('보유 재료(사용자 확정): ' + ', '.join(x['name'] for x in owned) + ' · 계획에서 레시피 재료와 비교해 준비가 필요한 재료를 알려 줍니다.')
    cols = st.columns(3)
    servings = cols[0].number_input('인분', min_value=1, max_value=4, value=2, key='recognition_servings')
    spicy = cols[1].selectbox('매운맛', ['normal', 'low', 'high'], key='recognition_spicy')
    salt = cols[2].selectbox('짠맛', ['normal', 'low', 'high'], key='recognition_salt')
    mode = st.selectbox('계획 방식', [DETAILED, ORIGINAL], key='recognition_plan_mode')
    bases = {}
    if mode == DETAILED:
        known = st.session_state.setdefault('recognition_recipe_bases', {})
        for rid in selected:
            if rid not in known and by_id[rid].get('origin') == 'external':
                known[rid] = by_id[rid].get('base_servings')  # stated on the page, else None (asked below)
            if rid not in known:
                try:
                    known[rid] = recipe_base(rid)
                except Exception:  # noqa: BLE001 - DB lookup failure only hides the hint
                    known[rid] = 'UNKNOWN'
            if known[rid] in (None, 'UNKNOWN'):
                value = st.number_input(f"{by_id[rid]['menu_name']} 레시피 기준 인분 (레시피에 적혀 있지 않아요 · 알고 있으면 입력, 0=모름)",
                                        min_value=0, max_value=20, value=0, key='recognition_base_' + rid)
                if value:
                    bases[rid] = int(value)
            else:
                st.caption(f"{by_id[rid]['menu_name']} 원문 기준 {known[rid]}인분")
    user = st.session_state.get('playground_user')
    if user is not None:
        # Same as the app: the signed-in user's registered appliances, mapped as detailed_planning.run does.
        appliances = list(user['planning_appliance_ids'])
        st.caption('보유 가전 (선택한 테스트 사용자 기준 자동 적용): '
                   + (', '.join(a['display_name'] for a in user['appliances']) or '등록 가전 없음'))
    else:
        appliances = []
    payload = {'recipe_ids': selected, 'selected_recipes': [{'recipe_id': rid, 'recipe_version': by_id[rid]['recipe_version']} for rid in selected],
               'servings': int(servings), 'preferences': {rid: {'spicy': spicy, 'salt': salt} for rid in selected},
               'appliance_ids': list(appliances)}
    if owned:
        # REVIEW-R10 (U-04): only the ingredients the user confirmed (existing planning-context/v1 field).
        payload['context'] = {'recognized_ingredients': owned}
    registered = {'catalog:' + a['model_code']: a['appliance_id'] for a in (user or {}).get('appliances', [])}
    if registered:
        # STEP 5-C TASK 1: the same Backend-verified ownership the plan tab sends (STEP 6 item for the Backend), so
        # a plan made here also carries the approval-gated Mock settings. Induction levels are the user's picks.
        levels = dict(st.session_state.get('recognition_induction_levels') or {})
        payload['context'] = {**(payload.get('context') or {}), 'registered_appliances': registered,
                              **({'induction_levels': levels} if levels else {})}
    if mode == DETAILED:
        payload.update({'guide_mode': 'detailed', 'auto_generate': True, 'base_servings': bases})
    return payload, mode


def run_plan(st, payload, mode, token=None):
    from agent.planning.appliances import CatalogSelectionProvider
    from agent.planning.enrichment import live_runtime
    from agent.planning.runtime import BudgetLimits, RequestRuntime
    st.session_state.pop('recognition_plan', None)
    if mode == DETAILED:
        # Same budget as the Backend detailed-planning service.
        runtime = live_runtime(BudgetLimits(seconds=60, llm_calls=2, recipe_calls=2, evidence_calls=0, retries=0,
                                            search_calls=0, extract_calls=0, documents=0))
    else:
        runtime = RequestRuntime()
    repository = None
    external = menu_source_view.external_candidate(st.session_state.get('recognition_menu_request'))
    if external and external['recipe_id'] in payload['recipe_ids']:
        # The verified web recipe is planned from its snapshot (never written to the DB); DB picks keep the DB.
        from agent.recognition.menu_flow import planning_repository
        repository, _ = planning_repository(st.session_state['recognition_menu_request'])
    output, elapsed, exc = timed(lambda: run_selected_menu_planning(payload, capacities={}, appliance_provider=CatalogSelectionProvider(),
                                                                     runtime=runtime, repository=repository))
    # v3 TASK D1: kept before any page update, so a click that reran the page while the model answered
    # shows this answer instead of sending the same paid request again.
    st.session_state['recognition_plan_pending'] = {'token': token, 'payload': payload, 'output': output,
                                                     'elapsed': elapsed, 'exc': exc}
    finish_plan(st, st.session_state.pop('recognition_plan_pending'))


def finish_plan(st, pending):
    payload, output, elapsed, exc = pending['payload'], pending['output'], pending['elapsed'], pending['exc']
    save_run('Planning', payload, output, elapsed, stats=(output or {}).get('plan', {}).get('api_usage'), error=exc)
    if exc:
        show_error(st, exc)
        return
    st.session_state['recognition_plan'] = output
    st.session_state['recognition_plan_token'] = pending['token']
    st.session_state['recognition_plan_elapsed'] = elapsed
    # STEP 5-C TASK 1: Cooking continues from the plan just made, without choosing it again there.
    from playground.cooking_panel import RECOGNITION_SOURCE
    st.session_state['cooking_source'] = RECOGNITION_SOURCE
    add_usage(st.session_state, output['plan']['api_usage'])


def render_details(st):
    code = st.session_state.setdefault('agent_code_version', code_version())
    with st.expander('상세 정보 (개발자) · 그래프 경로 · 호출 수 · 토큰 · 응답 시간 · 입력/출력 JSON'):
        render_runs(st, st.session_state, code)
        menu_source_view.render_details(st, st.session_state.get('recognition_menu_request'))
        result = st.session_state.get('recognition_result')
        if result and result.get('execution_trace'):
            st.markdown('**Recognition 그래프 경로**')
            st.dataframe([{'노드': t['node'], '시간(ms)': t.get('elapsed_ms'), '호출': str(t.get('api_calls', {}))} for t in result['execution_trace']],
                         hide_index=True)
            stats = result.get('statistics', {})
            st.caption('적용 정책: ' + str({k: stats.get(k, NOT_MEASURED) for k in ['policy_version', 'selection']}))
        plan = st.session_state.get('recognition_plan')
        if plan:
            st.markdown('**Planning 그래프 경로**')
            st.dataframe(plan['execution_trace'], hide_index=True)
            st.caption('누락 정보: ' + (', '.join(map(str, plan['plan'].get('missing_fields') or [])) or '없음'))
        totals = st.session_state.get('recognition_totals')
        if totals:
            st.caption('이 세션 누적 호출: ' + str(totals))


def render_recognition(st):
    st.caption('모델과 API 설정은 backend/.env와 실행기에서 정해진 값을 그대로 씁니다. 화면에서는 바꾸지 않습니다.')
    st.header('1. 입력')
    kind = st.selectbox('입력 종류', KINDS, key='recognition_kind')
    raw, source, text = None, '', ''
    if kind in {PHOTO, DISH}:
        raw, source = read_photo(st, kind)
    elif kind == URL:
        st.info('현재 Agent에는 일반 레시피 URL을 직접 받는 진입점이 없습니다. YouTube 링크나 메뉴명을 입력하세요.')
    else:
        hint = {TEXT: '예: 카레라이스 / 맵지 않고 버섯 빼고 닭고기로 만드는 저녁 추천', INGREDIENTS: '예: 감자, 양파, 돼지고기',
                VIDEO: 'https://www.youtube.com/watch?v=...'}[kind]
        text = st.text_input('입력', key='recognition_text', placeholder=hint)
    token = signature(kind, sha256(raw).hexdigest() if raw else '', text)
    if new_input(st.session_state, token):
        for key in ['recognition_edit', 'recognition_uncertain_choices', 'recognition_selected_ids', 'recognition_selection_mode',
                    'recognition_main_ingredients', 'recognition_dish', 'recognition_video_requested']:
            st.session_state.pop(key, None)
    ready = bool(raw) if kind in {PHOTO, DISH} else bool(text.strip()) and kind != URL
    if kind in {TEXT, DISH, VIDEO}:
        # REVIEW-R09 (U-03): external search only after the user allows it (Agent default False).
        st.checkbox('DB에 같은 메뉴가 없으면 웹 레시피 검색 허용 (Tavily 실제 호출)', value=False, key='recognition_allow_web')
    if st.button('분석 실행 (실제 Agent 호출)', type='primary', key='recognition_submit', disabled=not ready):
        try:
            submit(st, kind, raw, text.strip(), token)
        except (RecognitionPermanentError, VideoError, Exception) as exc:  # noqa: BLE001 - shown as they are
            show_error(st, exc)
    if kind == VIDEO or (kind == TEXT and youtube_link(text)):
        from playground.video_panel import render_shared_video
        render_shared_video()
    render_recognition_result(st)

    candidates = st.session_state.get('recognition_candidates', [])
    external = menu_source_view.external_candidate(st.session_state.get('recognition_menu_request'))
    selected, by_id = [], {}
    if candidates or external:
        st.header('3. 추천 메뉴')
        details = (st.session_state.get('recognition_result') or {}).get('statistics', {}).get('recommendation_details', {})
        if candidates:
            st.dataframe(candidate_rows(candidates, details), hide_index=True)
            st.caption('Agent가 반환한 순위 그대로입니다. 부족 재료·조리 조건을 확인하세요. 바로 조리 가능하다는 판정은 아닙니다.')
        by_id = {x['recipe_id']: x for x in candidates + ([external] if external else [])}
        # REVIEW-R07 (U-02): one recipe at a time on the user path; parallel steps stay inside that one recipe.
        selected = st.multiselect('조리할 메뉴 (1개)', list(by_id), max_selections=1, key='recognition_selected_ids',
                                  format_func=lambda x: by_id[x]['menu_name'] + ' · ' + x)
    condition_token = signature(selected)
    if not selected and st.session_state.get('recognition_conditions') is not None:
        # U-01: no menu selected now, so no plan of an earlier menu may stay for Cooking.
        invalidate(st.session_state, 'selection')
        st.session_state.pop('recognition_conditions', None)
    if selected:
        payload, mode = render_plan_conditions(st, selected, by_id)
        levels = (payload.get('context') or {}).pop('induction_levels', None)
        condition_token = signature(payload, mode)
        if st.session_state.get('recognition_conditions') != condition_token:
            # Another menu/servings/condition: earlier induction picks no longer apply.
            invalidate(st.session_state, 'selection')
            st.session_state.pop('recognition_induction_levels', None)
            st.session_state.pop('recognition_tool_capacities', None)
            levels = None
            st.session_state['recognition_conditions'] = condition_token
        if levels:
            payload['context']['induction_levels'] = levels
        capacities = dict(st.session_state.get('recognition_tool_capacities') or {})
        if capacities:
            # v3 TASK 9: the bowl counts the user confirmed under this tab's plan (same context as the plan tab).
            payload.setdefault('context', {})['tool_capacities'] = capacities
        plan_token = signature(payload, mode)
        pending = st.session_state.pop('recognition_plan_pending', None)
        if pending and pending['token'] == plan_token:
            finish_plan(st, pending)  # the answer of a request a rerun interrupted
        pressed = (st.button('Planning 실행 (실제 Agent 호출)', type='primary', key='recognition_plan_submit')
                   or st.session_state.pop('recognition_plan_autorun', False))
        if pressed and 'recognition_plan' in st.session_state and st.session_state.get('recognition_plan_token') == plan_token:
            st.info('같은 조건의 계획이 이미 있습니다. 조건을 바꾸면 다시 만들 수 있습니다.')
            pressed = False
        if pressed:
            run_plan(st, payload, mode, plan_token)
        if st.button('선택 메뉴 참고 영상 찾기 (YouTube·Gemini 실제 호출)', key='recognition_video_request'):
            st.session_state['recognition_video_requested'] = signature(selected)
        if st.session_state.get('recognition_video_requested') == signature(selected):
            from playground.video_panel import render_selected_videos
            render_selected_videos(st, [{'recipe_id': rid, 'recipe_version': by_id[rid]['recipe_version']} for rid in selected
                                        if by_id[rid].get('origin') != 'external'],
                                   scope='recognition', selection_token=signature(selected))
    if 'recognition_plan' in st.session_state:
        st.header('5. 조리 계획')
        plan = st.session_state['recognition_plan']
        if plan.get('plan', {}).get('cooking_tasks') is not None and plan.get('plan', {}).get('ingredients') is not None:
            render_user_plan(st, plan, st.session_state.get('playground_user'))
            from playground.user_flow_panel import render_induction_choice
            render_induction_choice(st, plan, dict(st.session_state.get('recognition_induction_levels') or {}), 'user',
                                    prefix='recognition')
            from playground.user_flow_panel import render_tool_capacity
            render_tool_capacity(st, plan, dict(st.session_state.get('recognition_tool_capacities') or {}), 'user',
                                 prefix='recognition')
            st.caption('조리를 진행하려면 Cooking 탭으로 가세요. 이 계획이 Cooking 입력으로 자동 선택돼 있습니다.')
        with st.expander('개발자 요약 · 기존 Planning 요약 표'):
            render_plan_summary(st, plan, elapsed=st.session_state.get('recognition_plan_elapsed'))
    render_details(st)

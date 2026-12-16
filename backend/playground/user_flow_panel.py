"""User-centred parts of the Playground: test-user sidebar and the replay Planning tab.

Widget rule: this module renders only selectbox, select_slider, button and text elements. Older AppTest tests
address the developer-tools widgets by index (radio[0], number_input[0], text_area[0], multiselect[0]), so no widget
of those kinds may appear before them.
"""
from playground import planning_replay
from playground.agent_runs import error_code, record, timed
from playground.plan_view import render_user_plan
from playground.test_users import USERS
from playground.user_session import clear_user_state, select_user

MODES = {
    'result-view': '실행 기록 보기 · 이미 실행한 결과만 다시 표시 (호출 없음)',
    'fixture': '합성 Fixture · 개발자 도구와 Cooking TEST_FIXTURE (호출 없음)',
    'replay': '저장된 응답 재생 · 조리 계획 탭의 정확 매칭/느슨한 재생 (호출 없음)',
    'live': '실제 호출 · 조리 계획 탭 사용자 모드(기본), 메뉴 인식 탭, 개발자 도구 live (버튼을 누를 때만)',
}
TASTE = ['normal', 'low', 'high']
BASE_UNKNOWN = '원문 기준 인분 모름 (입력 안 함)'


def render_sidebar(st):
    """Test user choice. Selecting a user stands for that user being signed in; switching clears their flow."""
    side = st.sidebar
    side.header('테스트 사용자')
    key = side.selectbox('로그인한 사용자 (로컬 테스트 데이터)', list(USERS), key='playground_user_key',
                         format_func=lambda k: USERS[k]['name'])
    if select_user(st.session_state, key) and st.session_state.get('playground_user_switched'):
        side.info('사용자를 바꿔 이전 사용자의 메뉴·계획·조리 상태를 지웠습니다.')
    st.session_state['playground_user_switched'] = True
    user = st.session_state['playground_user']
    side.caption(f"user_id `{user['user_id']}` · 로컬 fixture (DB·운영 계정 아님)")
    side.markdown('**보유 가전 (자동 적용)**')
    if user['appliances']:
        for item in user['appliances']:
            side.write(f"· {item['display_name']} · 연결 안 됨 (Mock)")
    else:
        side.write('· 등록 가전 없음')
    side.caption('가전 상태 조회·설정 전송은 항상 Mock입니다. 실제 ThinQ 기기는 제어하지 않습니다.')
    if side.button('새 조리 시작 (이 사용자 상태 초기화)', key='playground_reset'):
        clear_user_state(st.session_state)
        st.rerun()
    side.markdown('**실행 모드**')
    for name, text in MODES.items():
        side.caption(f'{name}: {text}')
    # Hotfix v4 T1: what is missing for which feature (no secret values); nothing here blocks other paths.
    import os
    from playground.env_check import report
    problems = [r for r in report(os.environ) if r['status'] in {'MISSING', 'INVALID_FORMAT'}]
    box = side.expander(f'환경 점검 · 확인 필요 {len(problems)}건' if problems else '환경 점검 · 문제 없음')
    for r in report(os.environ):
        shown = f" = {r['value']}" if r['value'] else ''
        box.caption(f"{r['name']}: {r['status']}{shown} · {r['feature']}" + (f" · {r['fix']}" if r['fix'] else ''))
    return user


PLAN_MODES = {
    'user': '사용자 모드 · 실제 레시피 DB + 실제 모델 (버튼을 누를 때만 호출)',
    'exact': '정확 매칭 재생 · 같은 요청의 저장 응답만 사용 (호출 없음)',
    'loose': '느슨한 재생 · 과거 응답을 레시피 기준으로 맞춤 (개발자 디버깅용)',
}
SOURCE_LABEL = {'CATALOG_DB': '레시피 DB (읽기 전용 조회)', 'EVALUATION_SNAPSHOT': '평가용 스냅샷 (12/10 내보내기)'}


def run_info(result, code, elapsed):
    """What the result was made with: mode, code SHA, recipe and source, model, recording and match, calls, time."""
    usage = result.get('usage') or {}
    replay = result.get('replay') or {}
    calls = usage.get('llm_calls', 'NOT_MEASURED') if result['mode'] == 'user' else 0
    return {'실행 모드': result['mode'], '코드 SHA': (code.get('sha') or '')[:7] + (' (미커밋 변경 있음)' if code.get('uncommitted_changes') else ''),
            '레시피': ', '.join(result['request']['recipe_ids']), '출처': SOURCE_LABEL.get(result.get('source'), result.get('source')),
            '모델': result.get('model') or replay.get('model') or usage.get('model') or 'NOT_MEASURED',
            '재생 기록': replay.get('recordings') or '없음 (실제 호출)',
            '매칭': (f"정확 {replay.get('exact', 0)} · 느슨 {replay.get('loose', 0)} · 없음 {replay.get('miss', 0)}" if replay else '해당 없음'),
            '실제 모델 호출': calls, '응답 시간(초)': elapsed}


def pick_recipe(st, mode):
    """(recipe_id, title, recorded base) for the mode, or None. Search and replay lists never call a model."""
    if mode == 'user':
        cols = st.columns([3, 1])
        query = cols[0].text_input('메뉴 검색 (레시피 DB 제목)', key='flow_catalog_query')
        if cols[1].button('검색', key='flow_catalog_search'):
            try:
                st.session_state['flow_catalog_hits'] = planning_replay.search_catalog(query)
                st.session_state.pop('flow_catalog_error', None)
            except Exception as exc:  # noqa: BLE001 - CatalogUnavailable; never shown as data
                st.session_state['flow_catalog_hits'] = []
                st.session_state['flow_catalog_error'] = error_code(exc)
        if st.session_state.get('flow_catalog_error'):
            st.error('레시피 DB에 접속하지 못해 실제 레시피를 조회하지 못했습니다 · ' + st.session_state['flow_catalog_error'])
            return None
        hits = st.session_state.get('flow_catalog_hits') or []
        if not hits:
            st.info('메뉴 이름으로 레시피 DB를 검색하세요. 메뉴 인식 탭에서 사진·자연어·영상으로 찾을 수도 있어요.')
            return None
        by_id = {h['recipe_id']: h for h in hits}
        rid = st.selectbox('메뉴 (레시피 DB 검색 결과)', list(by_id), key='flow_recipe',
                           format_func=lambda r: f"{by_id[r]['title']} · {r}")
        return rid, by_id[rid]['title'], by_id[rid].get('base_servings')
    titles = planning_replay.recipes()
    names = [p.name for p in planning_replay.recording_files()]
    default = 'step5-live-after-20261214.jsonl' if mode == 'exact' else planning_replay.RECORDINGS.name
    record = st.selectbox('저장 응답 기록', names, index=names.index(default) if default in names else 0, key='flow_recording')
    st.session_state['flow_recording_path'] = str(planning_replay.DATA / 'recordings' / record)
    recorded = planning_replay.recorded_recipe_ids(planning_replay.DATA / 'recordings' / record)
    ids = [rid for rid in titles if rid in recorded]
    preferred = [rid for rid in ['MF-8-v1', 'maff-chicken-karaage-v1'] if rid in ids]
    ids = preferred + [rid for rid in ids if rid not in preferred]
    if not ids:
        st.warning('이 기록에는 재생할 레시피가 없습니다.')
        return None
    rid = st.selectbox('메뉴 (평가용 레시피 스냅샷 · 사용자 메뉴 범위 아님)', ids, key='flow_recipe',
                       format_func=lambda r: f'{titles[r]} · {r}')
    return rid, titles[rid], None


def render_plan_tab(st, user):
    from playground.agent_runs import code_version
    mode = st.selectbox('실행 모드', list(PLAN_MODES), key='flow_mode', format_func=PLAN_MODES.get)
    if mode == 'user':
        st.caption('실제 Agent Planning 그래프와 실제 모델을 Backend 상세 계획과 같은 예산(모델 호출 최대 2회)으로 실행합니다. '
                   '모델 응답은 시간 제한 없이 기다립니다(45초를 넘어도 실패로 바꾸지 않음). '
                   '화면을 다시 그리거나 사용자·인분을 바꿔도 호출하지 않고, 아래 버튼을 누를 때만 호출합니다. '
                   '실패해도 저장 응답으로 바꾸지 않습니다.')
    elif mode == 'exact':
        st.caption('같은 모델 요청(프롬프트·레시피)의 저장 응답만 씁니다. 맞는 기록이 없으면 실패로 끝나며 실제 호출로 넘어가지 않습니다.')
    else:
        st.warning('개발자 디버깅용: 프롬프트가 바뀐 과거 응답을 레시피 기준으로만 맞춥니다. 검증된 결과가 아닙니다.')
    picked = pick_recipe(st, mode)
    if picked is None:
        return
    recipe, _, recorded_base = picked
    cols = st.columns(2)
    servings = cols[0].select_slider('인분', options=[1, 2, 3, 4], value=2, key='flow_servings')
    base = cols[1].selectbox('원문 기준 인분 (확인한 경우만)', [BASE_UNKNOWN, 1, 2, 3, 4, 5, 6, 8], key='flow_base')
    if recorded_base and base == BASE_UNKNOWN:
        st.caption(f'레시피 DB에 {recorded_base}인분이 기록돼 있지만 원문 근거가 없으면 확인값으로 쓰지 않습니다. '
                   '원문에서 확인했다면 기준 인분으로 고르세요. 모르면 원문 분량 그대로 안내합니다.')
    cols = st.columns(2)
    spicy = cols[0].selectbox('매운맛', TASTE, key='flow_spicy')
    salt = cols[1].selectbox('짠맛', TASTE, key='flow_salt')
    st.caption('보유 가전: ' + (', '.join(a['display_name'] for a in user['appliances']) or '없음')
               + ' · 사이드바 사용자 기준으로 자동 적용됩니다.')
    preferences = {'spicy': spicy, 'salt': salt}
    base_servings = None if base == BASE_UNKNOWN else int(base)
    recording = st.session_state.get('flow_recording_path') if mode != 'user' else None
    base_token = [user['user_id'], mode, recording, recipe, servings, preferences, base_servings]
    if st.session_state.get('flow_plan_base_token') != base_token:
        # A different recipe/user/request: earlier induction level choices no longer apply.
        st.session_state.pop('flow_induction_levels', None)
        st.session_state.pop('flow_tool_capacities', None)
        st.session_state['flow_plan_base_token'] = base_token
    levels = dict(st.session_state.get('flow_induction_levels') or {})
    capacities = dict(st.session_state.get('flow_tool_capacities') or {})
    token = base_token + [sorted(levels.items()), sorted(capacities.items())]
    if st.session_state.get('flow_plan_token') != token:
        st.session_state.pop('flow_plan', None)
        st.session_state.pop('flow_plan_error', None)
        st.session_state['flow_plan_token'] = token
    label = {'user': '조리 계획 만들기 (실제 모델 호출)', 'exact': '조리 계획 만들기 (정확 매칭 재생)',
             'loose': '조리 계획 만들기 (느슨한 재생 · 디버깅)'}[mode]
    # The re-plan button of the induction level choice below also counts as a button press.
    attempts = st.session_state.setdefault('flow_plan_attempts', {})
    # A rerun (another click or widget change) that interrupted the page while the model answered
    # still delivers that answer here instead of sending the request again.
    pending = st.session_state.pop('flow_plan_pending', None)
    if pending and pending[0] != repr(token):
        pending = None
    have_plan = bool(st.session_state.get('flow_plan'))
    pressed = st.button(label, type='primary', key='flow_plan_submit', disabled=have_plan,
                        help='같은 조건의 계획이 이미 있습니다. 조건을 바꾸면 다시 만들 수 있습니다.' if have_plan else None)
    pressed = pressed or st.session_state.pop('flow_plan_autorun', False)
    if pending:
        pressed = False
    if pressed and not plan_request_allowed(have_plan, attempts.get(repr(token), 0)):
        # v3 TASK 5: a click that arrived while the model was still answering reruns the page after the
        # answer; it must not send the same paid request again.
        st.info('같은 조건의 계획 요청을 이미 보냈습니다. 결과를 확인하거나 조건을 바꿔 주세요.' if have_plan else
                f'같은 조건으로 {RETRY_LIMIT}회 시도했습니다. 조건을 바꾸거나 잠시 뒤 다시 시도해 주세요.')
        pressed = False
    if pressed:
        attempts[repr(token)] = attempts.get(repr(token), 0) + 1
        if mode == 'user':
            call = lambda: planning_replay.run_live(recipe, servings, user, preferences=preferences, base_servings=base_servings,
                                                    induction_levels=levels, tool_capacities=capacities)
        else:
            call = lambda: planning_replay.run(recipe, servings, user, preferences=preferences, base_servings=base_servings,
                                               induction_levels=levels, recordings=recording, allow_loose=mode == 'loose',
                                               tool_capacities=capacities)
        # No Planning time limit (v3 TASK 5): the page waits for the model; inputs above are kept.
        with st.spinner('조리 계획 생성 중입니다. 모델 응답이 45초 넘게 걸릴 수 있어요. 창을 닫거나 버튼을 다시 누르지 마세요.'):
            pending = (repr(token), *timed(call))
            st.session_state['flow_plan_pending'] = pending  # kept before any page update can stop this run
        st.session_state.pop('flow_plan_pending', None)
    if pending:
        _, result, elapsed, exc = pending
        stats = result and (result['output']['plan'].get('api_usage') or result.get('usage'))
        record(st.session_state, f'Planning · {mode}', planning_replay.request_for(recipe, servings, user, preferences, base_servings, levels, capacities),
               result and result['output'], elapsed, stats=stats, error=error_code(exc) if exc else None,
               origin='LIVE' if mode == 'user' else 'REPLAY',
               note=result and result.get('replay') and f"replay exact {result['replay']['exact']} · loose {result['replay']['loose']} · miss {result['replay']['miss']}")
        if exc:
            st.session_state['flow_plan_error'] = error_code(exc)
        else:
            st.session_state.pop('flow_plan_error', None)
            result['info'] = run_info(result, st.session_state.setdefault('agent_code_version', code_version()), elapsed)
            st.session_state['flow_plan'] = result
            # STEP 5-C TASK 1: Cooking continues from the plan just made, without choosing it again there.
            from playground.cooking_panel import FLOW_SOURCE
            st.session_state['cooking_source'] = FLOW_SOURCE
    if st.session_state.get('flow_plan_error'):
        st.error(plan_failure_text(st.session_state['flow_plan_error']))
        with st.expander('실패 코드 (개발자)'):
            st.code(st.session_state['flow_plan_error'])
    result = st.session_state.get('flow_plan')
    if not result:
        return
    info = result.get('info') or {}
    st.caption(' · '.join(f'{k} {v}' for k, v in info.items() if k in {'실행 모드', '코드 SHA', '레시피', '모델', '실제 모델 호출', '응답 시간(초)'}))
    replay = result.get('replay')
    if replay and (replay['loose'] or replay['miss']):
        st.warning(f"재생 일치: 정확 {replay['exact']} · 레시피 기준 느슨한 일치 {replay['loose']} · 없음 {replay['miss']}. "
                   '저장 응답이 이 요청과 정확히 맞지 않습니다. 디버깅용 결과이며 검증된 기준값이 아닙니다.')
    with st.expander('실행 정보 (개발자)'):
        st.write(info)
    render_preview_retry(st, result['output'], mode, attempts.get(repr(token), 0))
    render_user_plan(st, result['output'], user, start_check=result['start'])
    render_induction_choice(st, result['output'], levels, mode)
    render_tool_capacity(st, result['output'], capacities, mode)
    render_plan_videos(st, result['output'])
    st.caption('조리를 진행하려면 Cooking 탭에서 "선택 사용자 조리 계획"을 고르세요.')


RETRY_LIMIT = 3


def plan_failure_text(error):
    """User words for a failed plan request; the internal code stays in the developer expander."""
    from agent.planning.recovery import retry_advice
    code = str(error).split(' · ')[0]
    if code == 'LLM_PROVIDER_TIMEOUT':
        return ('계획을 만들지 못했습니다. 모델 서비스의 기본 대기 시간이 지나 응답을 받지 못했어요. '
                '선택한 메뉴·인분·취향은 그대로 있으니 잠시 뒤 다시 시도해 주세요.')
    if not code.isupper() or '_' not in code:
        return '계획을 만들지 못했습니다. 선택한 조건은 그대로 있으니 잠시 뒤 다시 시도해 주세요.'
    return '계획을 만들지 못했습니다. ' + retry_advice(code)['message']


def plan_request_allowed(have_plan, attempts):
    """A plan for the same choices already exists, or the same choices failed RETRY_LIMIT times."""
    return not have_plan and attempts < RETRY_LIMIT


def plan_recipes(output):
    """recipe_id/version pairs of the plan, keyed the way the Cooking task video lookup reads them."""
    return [{'recipe_id': r['recipe_id'], 'recipe_version': r.get('version', r.get('recipe_version', 1))}
            for r in output['plan'].get('recipes', []) if r.get('recipe_id') and not str(r.get('origin', '')).startswith('external')]


def render_plan_videos(st, output, prefix='flow'):
    """Hotfix v4 item 5: the existing reference-video search/analysis, reachable from this tab too. Runs only when
    the button is pressed; Cooking then shows the step segment or the whole video (existing rules)."""
    recipes = plan_recipes(output)
    if not recipes:
        return
    signature = repr(recipes)
    if st.button('참고 영상 찾기 (YouTube·Gemini 실제 호출)', key=f'{prefix}_video_request'):
        st.session_state[f'{prefix}_video_requested'] = signature
    if st.session_state.get(f'{prefix}_video_requested') == signature:
        from playground.video_panel import render_selected_videos
        render_selected_videos(st, recipes, scope=prefix, selection_token=signature)


def render_preview_retry(st, output, mode, attempts, prefix='flow'):
    """Hotfix v4 item 3: say why the model failed, keep every choice, and offer one manual retry at a time.
    Nothing retries by itself; after RETRY_LIMIT tries with the same choices the retry button is closed."""
    from playground.plan_view import preview_status
    status = preview_status(output)
    if not status:
        return
    st.error(status['text'] + ' ' + status['reason'])
    st.caption('메뉴·인분·취향·가전 선택은 그대로 남아 있어요. 다시 만들 때만 모델을 다시 호출해요. '
               f'같은 조건 시도 {attempts}/{RETRY_LIMIT}회')
    if not status['retryable']:
        st.caption('설정 문제라 다시 눌러도 같은 결과가 나와요. 환경 점검(사이드바)을 확인해 주세요.')
        return
    label = '같은 조건으로 계획 다시 만들기' + (' (실제 모델 호출)' if mode == 'user' else '')
    if st.button(label, key=f'{prefix}_preview_retry', disabled=attempts >= RETRY_LIMIT):
        st.session_state[f'{prefix}_plan_autorun'] = True
        st.rerun()
    if attempts >= RETRY_LIMIT:
        st.caption('같은 조건으로 여러 번 실패했어요. 잠시 뒤 다시 열거나 조건을 바꿔 주세요.')


NO_LEVEL = '기본 제안 사용'
NOT_CONFIRMED = '확인 안 함'


def resource_questions(output):
    """Container counts the plan asks about for in-recipe parallel steps, with what the user already confirmed."""
    gen = next((x for x in output['plan'].get('recipe_analysis', []) if x.get('kind') == 'autogenerated-plan/v1'), {})
    parallel = gen.get('in_recipe_parallel') or {}
    return parallel.get('resource_questions') or [], parallel.get('confirmed_capacities') or {}


def tool_names(output):
    """resource_id -> the tool name the user sees (never the internal id)."""
    names = {t.get('resource_id'): t.get('name') for t in output['plan'].get('required_tools', []) if t.get('resource_id')}
    gen = next((x for x in output['plan'].get('recipe_analysis', []) if x.get('kind') == 'autogenerated-plan/v1'), {})
    for item in (gen.get('tool_inventory') or {}).get('required') or []:
        names.setdefault(item.get('resource_id'), item.get('name'))
    return {k: v for k, v in names.items() if k and v}


def render_tool_capacity(st, output, capacities, mode, prefix='flow'):
    """Hotfix v4: the plan says how many containers parallel steps need; the user confirms how many they have and
    the plan is made again with that count (Agent context tool_capacities). Unconfirmed = one at a time."""
    questions, confirmed = resource_questions(output)
    if not questions and not confirmed:
        return
    st.subheader('그릇 수 확인 (함께 진행)')
    st.caption('대기하는 동안 다른 준비를 함께 하려면 그릇이 더 필요해요. 그릇 수와 상관없이 조리는 할 수 있어요. '
               '가진 수를 알려 주시면 그릇이 겹치지 않는 단계는 함께, 겹치는 단계는 차례대로 하도록 계획을 다시 만들어요. '
               '확인하지 않으면 차례대로 진행해요.')
    names = {q['resource_id']: q for q in questions}
    known = tool_names(output)
    for rid, count in confirmed.items():
        names.setdefault(rid, {'resource_id': rid, 'name': known.get(rid) or '그릇', 'needed': None})
    picked = {}
    for rid, item in sorted(names.items()):
        options = [NOT_CONFIRMED] + list(range(1, 11))
        current = capacities.get(rid, NOT_CONFIRMED)
        name = item.get('name') or rid
        value = st.selectbox(f'보유한 {name} 수', options,
                             index=options.index(current) if current in options else 0, key=f'{prefix}_capacity_' + rid,
                             format_func=lambda v: v if v == NOT_CONFIRMED else f'{v}개')
        if value != NOT_CONFIRMED:
            picked[rid] = int(value)
        # v3 TASK C (user decision A, 12/16): the full-parallel need and the confirmed count are shown apart.
        need, have = item.get('needed'), confirmed.get(rid)
        # The plan no longer asks once the confirmed count covers every window, so the need is not repeated then.
        parts = [f'전체 병행에 필요한 {name}: {need}개'] if need else []
        parts.append(f'이 계획에 반영한 보유 {name}: {have}개' if have is not None else f'보유 {name}: 미확인 (차례대로 진행)')
        if have is not None and not need:
            parts.append('전체 병행에 충분해요')
        st.caption(' · '.join(parts))
        if have is not None and need and have < need:
            st.caption(f'{name} {have}개로 그릇이 겹치지 않는 단계는 함께 하고, 겹치는 단계만 차례대로 해요. '
                       f'조리는 그대로 진행할 수 있고, {need}개가 있으면 모두 함께 할 수 있어요.')
    if picked != capacities:
        label = '그릇 수로 계획 다시 만들기' + (' (실제 모델 호출)' if mode == 'user' else '')
        if st.button(label, key=f'{prefix}_capacity_replan'):
            st.session_state[f'{prefix}_tool_capacities'] = picked
            st.session_state[f'{prefix}_plan_autorun'] = True
            st.rerun()


def induction_choices(output):
    """The induction tasks where the user may pick a level inside the official usage range (Agent output)."""
    gen = next((x for x in output['plan'].get('recipe_analysis', []) if x.get('kind') == 'autogenerated-plan/v1'), {})
    return gen.get('induction_level_choices') or {}


def render_induction_choice(st, output, levels, mode, prefix='flow'):
    """STEP 5-B B12 (option A): the official range is shown and the user may pick a level inside it. The Agent
    validates the pick and makes an approval-gated Mock setting; a changed pick makes a new plan and needs a
    new approval. No value is pre-selected or recommended. prefix: the tab whose plan this is (its own state)."""
    choices = induction_choices(output)
    if not choices:
        return
    from agent.planning.appliance.guidance import level_key
    tasks = {t['task_id']: t for t in output['plan']['cooking_tasks']}
    # STEP 5-C: one choice per recipe and official category, so it survives the re-plan (new task ids in user mode).
    groups = {}
    for task_id, choice in choices.items():
        key = level_key(tasks[task_id]['recipe_id'], choice['category_id']) if task_id in tasks else task_id
        groups.setdefault(key, (choice, []))[1].append(task_id)
    st.subheader('인덕션 단계 (기본 제안 · 바꿀 수 있음)')
    st.caption('고르지 않으면 공식 매뉴얼 요리 종류별 참고 범위의 시작값을 기본 제안으로 씁니다. 이 요리에 가장 알맞은 단계라는 뜻은 '
               '아니에요. 범위 안에서 다른 단계를 고르면 계획을 다시 만들고, 조리 중 가전 설정은 승인한 뒤에만 Mock으로 전송됩니다.')
    picked = {}
    for key, (choice, task_ids) in groups.items():
        options = [NO_LEVEL] + choice['allowed_levels']
        current = levels.get(key, NO_LEVEL)
        names = ', '.join((tasks.get(t) or {}).get('title') or (tasks.get(t) or {}).get('instruction', t) for t in task_ids)
        value = st.selectbox(f"{names} · {choice['model_code']} · {choice['official_label']} "
                             f"(참고 범위 {choice['level_min']}~{choice['level_max']}단)", options,
                             index=options.index(current) if current in options else 0, key=f'{prefix}_induction_' + key,
                             format_func=lambda v, low=choice['level_min']: (f'기본 제안 {low}단 (공식 범위 시작값)'
                                                                            if v == NO_LEVEL else f'{v}단 (직접 선택)'))
        if value != NO_LEVEL:
            picked[key] = int(value)
    if picked != levels:
        label = '선택한 단계로 계획 다시 만들기' + (' (실제 모델 호출)' if mode == 'user' else '')
        if st.button(label, key=f'{prefix}_induction_replan'):
            st.session_state[f'{prefix}_induction_levels'] = picked
            st.session_state[f'{prefix}_plan_autorun'] = True
            st.rerun()

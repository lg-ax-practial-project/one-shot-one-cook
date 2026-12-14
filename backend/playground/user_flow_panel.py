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
    'replay': '저장된 응답 재생 · 조리 계획 탭 (유료 호출 없음)',
    'live-llm / live-all': '실제 호출 · 메뉴 인식 탭과 개발자 도구 live (버튼을 누를 때만, 사용자 PC에서 선택)',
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
    return user


def render_plan_tab(st, user):
    st.caption('Agent Planning 그래프와 규칙을 그대로 실행하고, LLM 응답만 저장된 녹화(final-20261211)에서 읽습니다. '
               '유료 API를 호출하지 않고, 녹화가 없으면 실패로 끝나며 실제 호출로 넘어가지 않습니다.')
    titles = planning_replay.recipes()
    recorded = planning_replay.recorded_recipe_ids()
    ids = [rid for rid in titles if rid in recorded]
    preferred = [rid for rid in ['MF-8-v1', 'maff-chicken-karaage-v1'] if rid in ids]
    ids = preferred + [rid for rid in ids if rid not in preferred]
    cols = st.columns(2)
    recipe = cols[0].selectbox('메뉴 (평가용 레시피 스냅샷)', ids, key='flow_recipe', format_func=lambda r: f'{titles[r]} · {r}')
    servings = cols[1].select_slider('인분', options=[1, 2, 3, 4], value=2, key='flow_servings')
    cols = st.columns(3)
    spicy = cols[0].selectbox('매운맛', TASTE, key='flow_spicy')
    salt = cols[1].selectbox('짠맛', TASTE, key='flow_salt')
    base = cols[2].selectbox('원문 기준 인분', [BASE_UNKNOWN, 1, 2, 3, 4, 5, 6, 8], key='flow_base')
    st.caption('보유 가전: ' + (', '.join(a['display_name'] for a in user['appliances']) or '없음')
               + ' · 사이드바 사용자 기준으로 자동 적용됩니다.')
    preferences = {'spicy': spicy, 'salt': salt}
    base_servings = None if base == BASE_UNKNOWN else int(base)
    token = [user['user_id'], recipe, servings, preferences, base_servings]
    if st.session_state.get('flow_plan_token') != token:
        st.session_state.pop('flow_plan', None)
        st.session_state['flow_plan_token'] = token
    if st.button('조리 계획 만들기 (저장된 응답 재생)', type='primary', key='flow_plan_submit'):
        result, elapsed, exc = timed(lambda: planning_replay.run(recipe, servings, user, preferences=preferences,
                                                                 base_servings=base_servings))
        record(st.session_state, 'Planning · replay', planning_replay.request_for(recipe, servings, user, preferences, base_servings),
               result and result['output'], elapsed, stats=result and result['output']['plan'].get('api_usage'),
               error=error_code(exc) if exc else None, origin='REPLAY',
               note=result and f"replay exact {result['replay']['exact']} · loose {result['replay']['loose']} · miss {result['replay']['miss']}")
        if exc:
            st.session_state['flow_plan_error'] = error_code(exc)
        else:
            st.session_state.pop('flow_plan_error', None)
            st.session_state['flow_plan'] = result
    if st.session_state.get('flow_plan_error'):
        st.error('계획 생성 실패 · ' + st.session_state['flow_plan_error'])
    result = st.session_state.get('flow_plan')
    if not result:
        return
    replay = result['replay']
    if replay['loose'] or replay['miss']:
        st.warning(f"재생 일치: 정확 {replay['exact']} · 레시피 기준 느슨한 일치 {replay['loose']} · 없음 {replay['miss']}. "
                   '녹화 이후 프롬프트가 바뀌어 저장 응답을 레시피 기준으로만 맞췄습니다. 디버깅용 결과이며 검증된 기준값이 아닙니다 '
                   '(기존 녹화 62건 모두 loose, 재녹화 안 함).')
    else:
        st.caption(f"재생 일치: 정확 {replay['exact']}")
    render_user_plan(st, result['output'], user, start_check=result['start'])
    st.caption('조리를 진행하려면 Cooking 탭에서 "선택 사용자 조리 계획"을 고르세요.')

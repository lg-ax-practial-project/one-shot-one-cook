"""Agent test screen: shows the result of the Agent common path (agent.entrypoints.run_menu_request).

No search, extraction or decision logic lives here: this module only renders the stored menu-request/v1
result and builds the Planning selection for a verified external recipe. Nothing here calls a model.
"""
from playground.agent_runs import NOT_MEASURED

DECISIONS = {
    'DB_MATCH': 'DB에 같은 메뉴가 있어 DB 레시피를 씁니다 (웹 검색 안 함).',
    'COMPONENT_DISHES': '복합 음식입니다. DB에 있는 구성 요리 후보를 고르세요 (웹 검색 안 함).',
    'WEB_FALLBACK': 'DB에 같은 메뉴가 없어 웹 레시피 확보 단계를 실행했습니다.',
    'NO_FALLBACK': '특정 메뉴 요청이 아니거나 추가 확인이 필요해 웹 검색을 하지 않았습니다.',
    'VIDEO_RECIPE': '공유한 영상의 레시피를 씁니다 (웹 검색 안 함 · DB 미등록 · 사람 검수 전).',
}
VIDEO_KINDS = {'video_description', 'shared_video'}
SOURCE_STATUS = {
    'FOUND': '레시피 확보 (원문 검증 통과 · 사람 검수 전)', 'INSUFFICIENT': '레시피 정보 부족 (확보 실패)',
    'NOT_FOUND': '관련 레시피를 찾지 못함', 'UNAVAILABLE': '외부 검색 사용 불가 또는 한도 도달',
}


def usage(menu_request):
    """Recognition + external menu-source call counts of one run; missing parts stay NOT_MEASURED."""
    stats = dict(((menu_request or {}).get('recognition') or {}).get('statistics') or {})
    web = ((menu_request or {}).get('menu_source') or {}).get('api_usage') or {}
    for key in ['search_calls', 'extract_calls', 'llm_calls', 'input_tokens', 'output_tokens']:
        if key in web:
            stats[key] = (stats.get(key, 0) if isinstance(stats.get(key, 0), (int, float)) else 0) + web[key]
    return stats


def external_candidate(menu_request):
    source = ((menu_request or {}).get('menu_source') or {})
    planning = source.get('planning_source')
    if source.get('origin') != 'external' or source.get('status') != 'FOUND' or not planning:
        return None
    return {'recipe_id': planning['recipe_id'], 'recipe_version': planning['version'],
            'menu_name': ('[영상] ' if (planning.get('source') or {}).get('kind') in VIDEO_KINDS else '[웹] ')
                         + (planning.get('title') or source.get('menu') or ''), 'origin': 'external',
            'base_servings': planning.get('base_servings')}


def component_candidates(menu_request):
    lookup = (menu_request or {}).get('component_lookup') or {}
    return [{'recipe_id': c['recipe_id'], 'recipe_version': c.get('recipe_version'), 'menu_name': c.get('menu_name')}
            for c in lookup.get('candidates') or [] if c.get('recipe_id') and c.get('recipe_version')]


def render(st, menu_request):
    if not menu_request:
        return
    st.subheader('메뉴 출처 (DB → 웹 레시피)')
    recognition = menu_request.get('recognition') or {}
    stats = recognition.get('statistics') or {}
    intent = 'MENU (특정 메뉴)' if menu_request.get('menu') else ('재료·추천' if recognition.get('status') == 'INGREDIENT_RESULT'
                                                                or stats.get('recommendation_details') else '확인 필요')
    cols = st.columns(3)
    cols[0].markdown(f"**인식 메뉴명**  \n{menu_request.get('menu') or '-'}")
    cols[1].markdown(f"**사용자 의도**  \n{intent}")
    from playground.user_messages import ISSUE_TEXT, status_text
    cols[2].markdown(f"**DB 검색**  \n{status_text(recognition.get('status')) if recognition.get('status') else '-'}")
    decision = menu_request.get('decision')
    # v3 TASK 1.3: the decision code and reason code are developer diagnostics.
    if menu_request.get('decision_reason') == 'SPELLING_CHECK_REQUIRED':
        st.write('판단: 비슷한 이름의 DB 메뉴가 있어 먼저 확인합니다 (웹 검색 안 함).')
    elif decision == 'NO_FALLBACK' and menu_request.get('decision_reason') == 'EXTERNAL_SEARCH_DISABLED' and menu_request.get('menu'):
        # U-03: the user did not allow a web search; say what they can do instead.
        st.info('DB에 같은 메뉴가 없어요. 웹 레시피 검색을 허용하지 않아 찾지 않았어요. 입력 아래 "웹 레시피 검색 허용"을 켜고 '
                '다시 분석하거나, 다른 메뉴 이름이나 가진 재료를 입력해 주세요.')
    else:
        st.write('판단: ' + DECISIONS.get(decision, '처리 경로를 확인 중이에요.'))
    web = menu_request.get('web_search') or {}
    st.write('웹 검색 수행: **' + ('예' if web.get('triggered') else '아니오') + '**' +
             ('' if web.get('allowed', True) else ' · 외부 검색 비활성화'))
    source = menu_request.get('menu_source') or {}
    if decision in {'WEB_FALLBACK', 'VIDEO_RECIPE'}:
        status = source.get('status')
        (st.success if status == 'FOUND' else st.warning)(f"레시피 확보 결과: {status} · {SOURCE_STATUS.get(status, '')}")
        if source.get('issues'):
            known = [ISSUE_TEXT[c][0] for c in source['issues'] if c in ISSUE_TEXT]
            st.caption('사유: ' + (' '.join(dict.fromkeys(known)) if known else SOURCE_STATUS.get(status, '레시피를 확보하지 못했어요.')))
        planning = source.get('planning_source')
        if planning:
            meta = planning.get('source') or {}
            st.markdown(f"출처: [{meta.get('page_title') or meta.get('url')}]({meta.get('url')}) · 수집 {meta.get('retrieved_at')}")
            st.caption(f"원문 메뉴명: {planning.get('title') or '원문에 없음'} · 기준 인분: "
                       f"{planning.get('base_servings') if planning.get('base_servings') is not None else '원문에 없음'}"
                       f" · 검증 상태: {planning.get('verification')} · 누락: "
                       f"{', '.join((source.get('verification') or {}).get('missing') or []) or '없음'}")
            left, right = st.columns(2)
            left.markdown('**재료 (원문 그대로)**')
            left.dataframe([{'재료': x['name'], '분량': x.get('amount_text') or '원문에 없음'} for x in planning['ingredients']],
                           hide_index=True)
            right.markdown('**조리 단계 (원문 그대로)**')
            right.dataframe([{'순서': x['seq'], '내용': x['instruction']} for x in planning['steps']], hide_index=True)
            if (planning.get('source') or {}).get('kind') in VIDEO_KINDS:
                st.caption('영상 기준 레시피 · 분량은 영상에서 확인된 것만 표시. DB에 저장하지 않으며 사람 검수 전입니다. '
                           '아래 메뉴 선택에서 [영상] 항목으로 Planning을 실행할 수 있습니다.')
            else:
                st.caption('웹 레시피는 DB에 저장하지 않으며 사람 검수 전입니다. 아래 메뉴 선택에서 [웹] 항목으로 Planning을 실행할 수 있습니다.')
        elif source.get('db_partial_titles'):
            st.caption('DB의 비슷한 이름(같은 메뉴 아님, 자동 대체 안 함): ' +
                       ', '.join(x['title'] for x in source['db_partial_titles']))
    with st.expander('개발자 진단 (메뉴 출처 코드)'):
        st.write({'decision': decision, 'decision_reason': menu_request.get('decision_reason'),
                  'recognition_status': recognition.get('status'), 'source_status': source.get('status'),
                  'source_issues': source.get('issues') or []})
    if decision == 'COMPONENT_DISHES':
        st.caption('구성 요리: ' + ', '.join(f"{c['text']} → {', '.join(x.get('menu_name', '') for x in c['candidates']) or '없음'}"
                                         for c in (menu_request.get('component_lookup') or {}).get('components') or []))


def render_details(st, menu_request):
    if not menu_request:
        return
    st.markdown('**Agent 실행 경로 (run_menu_request)**')
    st.dataframe([{'단계': t['step'], '시간(ms)': t['elapsed_ms']} for t in menu_request.get('trace', [])], hide_index=True)
    web = menu_request.get('web_search') or {}
    if not web.get('triggered'):
        st.caption('웹 검색 단계: 실행 안 함')
        return
    api = web.get('api_usage') or {}
    st.caption('웹 검색 호출: ' + str({k: api.get(k, NOT_MEASURED) for k in [
        'search_calls', 'extract_calls', 'basic_documents', 'advanced_documents', 'llm_calls', 'input_tokens',
        'output_tokens', 'elapsed_sec']}))
    rows = []
    for c in web.get('candidates') or []:
        rows.append({'검색': c.get('query'), 'URL': c['url'], '제목': c.get('title'), '제목 판정': c.get('title_match'),
                     '본문(자)': c.get('body_chars', NOT_MEASURED), '최종': c.get('result'),
                     '처리 내역': ' → '.join(o['outcome'] + (f"({','.join(o['issues'])})" if o.get('issues') else '')
                                          + (f"[{o['code']}]" if o.get('code') else '') for o in c.get('outcomes', []))})
    if rows:
        st.dataframe(rows, hide_index=True)
    if web.get('failure_reasons'):
        st.caption('실패 사유별 후보 수: ' + str(web['failure_reasons']))

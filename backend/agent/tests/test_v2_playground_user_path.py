"""Handover v2 U-01~U-03 (REVIEW-R13, R07, R09): the Streamlit user path.

U-01: Cooking from the menu tab uses only the plan made for the menu selected there now.
U-02: the user path selects one recipe.
U-03: external web search is off until the user allows it.
No model or web call: the Agent entry points are the fakes of test_recognition_playground.
"""
from agent.tests.test_recognition_playground import setup, button


def recommend_and_plan(app):
    app.button(key='recognition_submit').click().run(timeout=25)
    app.selectbox(key='recognition_selection_mode').set_value('ALL_AVAILABLE').run(timeout=25)
    button(app, '확정 재료로 메뉴 추천').click().run(timeout=25)
    ids = [c['recipe_id'] for c in app.session_state['recognition_candidates']]
    app.multiselect(key='recognition_selected_ids').set_value([ids[0]]).run(timeout=25)
    app.button(key='recognition_plan_submit').click().run(timeout=25)
    assert not app.exception and 'recognition_plan' in app.session_state
    return ids


def cooking_plan(app):
    return app.session_state['cooking_case']['plan'] if 'cooking_case' in app.session_state else None


def test_u01_other_menu_without_a_new_plan_never_reaches_cooking(monkeypatch, tmp_path):
    from playground.cooking_panel import RECOGNITION_SOURCE
    app, calls = setup(monkeypatch, tmp_path)
    recommend_and_plan(app)
    assert app.session_state['cooking_source'] == RECOGNITION_SOURCE
    assert cooking_plan(app) == app.session_state['recognition_plan']  # menu A's plan is the Cooking input
    # Menu B selected, no plan made for it: menu A's plan is gone and Cooking has no input.
    other = {**app.session_state['recognition_candidates'][0], 'recipe_id': 'R2', 'menu_name': '메뉴 B'}
    app.session_state['recognition_candidates'] = app.session_state['recognition_candidates'] + [other]
    app.multiselect(key='recognition_selected_ids').set_value(['R2']).run(timeout=25)
    assert not app.exception and 'recognition_plan' not in app.session_state
    assert 'cooking_case' not in app.session_state
    assert any('지금 선택한 메뉴의 조리 계획' in str(x.value) for x in app.info)
    assert calls['plan'] == 1


def test_u01_clearing_the_selection_drops_the_plan(monkeypatch, tmp_path):
    app, calls = setup(monkeypatch, tmp_path)
    recommend_and_plan(app)
    app.multiselect(key='recognition_selected_ids').set_value([]).run(timeout=25)
    assert not app.exception and 'recognition_plan' not in app.session_state and 'cooking_case' not in app.session_state


def test_u01_developer_plan_is_not_a_menu_tab_fallback(monkeypatch, tmp_path):
    from playground.cooking_panel import DEVELOPER_SOURCE, RECOGNITION_SOURCE, existing_plan, developer_plan
    from agent.planning import run_planning
    output, trace = run_planning({'recipe_ids': ['fixture-prep-a'], 'servings': 2, 'preferences': {}, 'appliance_ids': []},
                                 data_mode='fixture')

    class St:
        session_state = {'planning_result': (output, trace)}
    assert existing_plan(St) is None
    assert developer_plan(St)['plan'] == output.model_dump(mode='json')
    app, _ = setup(monkeypatch, tmp_path)
    app.session_state['planning_result'] = (output, trace)
    app.selectbox(key='cooking_source').set_value(RECOGNITION_SOURCE).run(timeout=25)
    assert not app.exception and 'cooking_case' not in app.session_state
    app.selectbox(key='cooking_source').set_value(DEVELOPER_SOURCE).run(timeout=25)
    assert not app.exception and cooking_plan(app)['plan'] == output.model_dump(mode='json')
    assert any('개발용 입력' in str(x.value) for x in app.warning)


def test_u02_user_path_selects_one_recipe(monkeypatch, tmp_path):
    app, _ = setup(monkeypatch, tmp_path)
    app.button(key='recognition_submit').click().run(timeout=25)
    app.selectbox(key='recognition_selection_mode').set_value('ALL_AVAILABLE').run(timeout=25)
    button(app, '확정 재료로 메뉴 추천').click().run(timeout=25)
    widget = app.multiselect(key='recognition_selected_ids')
    assert widget.max_selections == 1 and '1개' in widget.label


def test_u03_web_search_is_off_until_allowed(monkeypatch, tmp_path):
    import playground.recognition_panel as panel
    from agent.recognition.menu_flow import run_menu_request
    from agent.tests.test_menu_flow import Repo, ext, menu_intent
    from agent.tests.test_external_recipe import FakeWeb
    app, calls = setup(monkeypatch, tmp_path)
    web = FakeWeb()
    monkeypatch.setattr(panel, 'run_menu_request', lambda data, **o: run_menu_request(
        data, repository=Repo(), external_runtime=ext(web), allow_external=o['allow_external'],
        recognition_runtime=menu_intent()))
    app.selectbox(key='recognition_kind').set_value('텍스트 (메뉴명·자연어 추천)').run(timeout=25)
    assert app.checkbox(key='recognition_allow_web').value is False
    app.text_input(key='recognition_text').set_value('치킨 가라아게').run(timeout=25)
    app.button(key='recognition_submit').click().run(timeout=25)
    out = app.session_state['recognition_menu_request']
    assert not app.exception and web.calls == [] and out['web_search']['allowed'] is False
    assert app.session_state['agent_runs'][-1]['request']['allow_external'] is False
    assert any('웹 레시피 검색을 허용하지 않아' in str(x.value) for x in app.info)
    # Allowed by the user: the same request now searches once.
    app.checkbox(key='recognition_allow_web').check().run(timeout=25)
    app.button(key='recognition_submit').click().run(timeout=25)
    out = app.session_state['recognition_menu_request']
    assert not app.exception and web.calls and out['decision'] == 'WEB_FALLBACK'


def test_u03_video_input_shows_the_permission_and_defaults_off(monkeypatch, tmp_path):
    from playground.video_panel import web_search_need
    app, _ = setup(monkeypatch, tmp_path)
    app.selectbox(key='recognition_kind').set_value('YouTube 링크').run(timeout=25)
    assert not app.exception and app.checkbox(key='recognition_allow_web').value is False
    result = {'identity': {'menu_name': '팟타이', 'uncertain': False, 'media_observed': True, 'cooking_observed': True},
              'db_lookup': {'candidates': [], 'status': 'NO_MATCH'}}
    assert web_search_need(result, False) == 'NOT_ALLOWED' and web_search_need(result, True) == 'SEARCH'

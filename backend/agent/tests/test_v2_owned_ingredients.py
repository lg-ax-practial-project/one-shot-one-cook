"""Handover v2 U-04 (REVIEW-R10): the ingredients the user confirmed reach Planning.

Only user-confirmed names are sent (planning-context/v1 recognized_ingredients). Unconfirmed Vision guesses are
not owned; ingredients the user lacks stay in the recipe and are shown as "준비 필요". No model call.
"""
from agent.planning.context import ingredient_availability
from agent.planning.schemas import PlanningContext
from agent.tests.test_recognition_playground import setup, button
from playground.plan_view import with_availability
from playground.recognition_panel import owned_ingredients


def test_only_confirmed_names_are_owned_with_their_origin():
    state = {'recognition_vision': {'result': {'ingredients': [{'name': '감자'}, {'name': '버섯'}]}},
             'recognition_confirmed': ['감자', '양파', ' ', '감자']}
    owned = owned_ingredients(state)
    assert owned == [{'name': '감자', 'origin': 'recognition', 'confirmed_by_user': True},
                     {'name': '양파', 'origin': 'user_input', 'confirmed_by_user': True}]
    assert '버섯' not in [x['name'] for x in owned]  # seen by Vision, not confirmed by the user
    PlanningContext.model_validate({'recognized_ingredients': owned})
    # Typed but never confirmed (no recommendation run) or no ingredient step at all: nothing is sent.
    assert owned_ingredients({'recognition_pending_ingredients': ['감자']}) == []
    assert owned_ingredients({}) == []


def test_planning_marks_missing_ingredients_without_removing_them():
    request = {'context': {'recognized_ingredients': [{'name': '감자', 'origin': 'user_input', 'confirmed_by_user': True}]}}
    rows = [{'recipe_id': 'R1', 'key': 'i1', 'name': '감자'}, {'recipe_id': 'R1', 'key': 'i2', 'name': '카레가루'}]
    result = ingredient_availability(request, rows)
    assert result['status'] == 'CHECKED' and result['not_recognized'] == ['카레가루']
    assert [x['name'] for x in result['items']] == ['감자', '카레가루']  # nothing dropped from the recipe
    shown = with_availability([{'재료': '감자'}, {'재료': '카레가루'}], rows, result)
    assert [x['보유'] for x in shown] == ['보유 확인', '준비 필요 (확정 재료에 없음)']
    # Not sent: UNKNOWN, and the user view has no ownership column.
    assert ingredient_availability({}, rows)['status'] == 'UNKNOWN'
    assert with_availability([{'재료': '감자'}], rows[:1], {'status': 'UNKNOWN'}) == [{'재료': '감자'}]


def test_screen_sends_the_confirmed_ingredients_to_planning(monkeypatch, tmp_path):
    app, calls = setup(monkeypatch, tmp_path)
    app.button(key='recognition_submit').click().run(timeout=25)
    app.text_input(key='recognition_edit').set_value('감자, 양파').run(timeout=25)
    app.selectbox(key='recognition_selection_mode').set_value('ALL_AVAILABLE').run(timeout=25)
    button(app, '확정 재료로 메뉴 추천').click().run(timeout=25)
    confirmed = app.session_state['recognition_confirmed']
    app.multiselect(key='recognition_selected_ids').set_value(['R1']).run(timeout=25)
    app.button(key='recognition_plan_submit').click().run(timeout=25)
    assert not app.exception and calls['plan'] == 1
    sent = calls['payload']['context']['recognized_ingredients']
    assert [x['name'] for x in sent] == confirmed and all(x['confirmed_by_user'] for x in sent)
    assert any('보유 재료(사용자 확정)' in str(x.value) for x in app.caption)


def test_menu_name_path_sends_no_ingredients(monkeypatch, tmp_path):
    app, calls = setup(monkeypatch, tmp_path)
    app.selectbox(key='recognition_kind').set_value('텍스트 (메뉴명·자연어 추천)').run(timeout=25)
    app.text_input(key='recognition_text').set_value('감자전').run(timeout=25)
    app.button(key='recognition_submit').click().run(timeout=25)
    if not app.session_state['recognition_candidates']:
        return
    app.multiselect(key='recognition_selected_ids').set_value([app.session_state['recognition_candidates'][0]['recipe_id']]).run(timeout=25)
    app.button(key='recognition_plan_submit').click().run(timeout=25)
    assert not app.exception
    assert 'recognized_ingredients' not in (calls['payload'].get('context') or {})

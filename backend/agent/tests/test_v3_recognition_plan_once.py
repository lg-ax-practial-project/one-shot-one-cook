"""v3 TASK D1: the menu recognition tab sends one paid Planning request per condition, and keeps an answer
that a page rerun interrupted instead of asking the model again."""
from agent.tests.test_recognition_playground import button, setup


def to_plan(app):
    app.button(key='recognition_submit').click().run(timeout=25)
    app.selectbox(key='recognition_selection_mode').set_value('ALL_AVAILABLE').run(timeout=25)
    button(app, '확정 재료로 메뉴 추천').click().run(timeout=25)
    app.multiselect(key='recognition_selected_ids').set_value(['R1']).run(timeout=25)


def test_same_condition_is_not_planned_twice(monkeypatch, tmp_path):
    app, calls = setup(monkeypatch, tmp_path)
    to_plan(app)
    app.button(key='recognition_plan_submit').click().run(timeout=25)
    app.button(key='recognition_plan_submit').click().run(timeout=25)
    assert not app.exception and calls['plan'] == 1
    assert any('같은 조건의 계획이 이미 있습니다' in x.value for x in app.info)
    app.number_input(key='recognition_servings').set_value(3).run(timeout=25)
    app.button(key='recognition_plan_submit').click().run(timeout=25)
    assert calls['plan'] == 2


def test_an_interrupted_answer_is_shown_without_a_new_call(monkeypatch, tmp_path):
    app, calls = setup(monkeypatch, tmp_path)
    to_plan(app)
    app.button(key='recognition_plan_submit').click().run(timeout=25)
    output, token = app.session_state['recognition_plan'], app.session_state['recognition_plan_token']
    del app.session_state['recognition_plan']
    app.session_state['recognition_plan_pending'] = {'token': token, 'payload': calls['payload'], 'output': output,
                                                     'elapsed': 1.0, 'exc': None}
    app.run(timeout=25)
    assert not app.exception and calls['plan'] == 1 and 'recognition_plan' in app.session_state

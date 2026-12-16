"""v3 TASK 1.1/1.3: seasoning-only input keeps what was recognised, asks for a main ingredient in user words,
and the next input adds to it. Internal codes stay in the developer diagnostics. Fakes only: no network."""
import pytest
from streamlit.testing.v1 import AppTest

from agent.tests.test_recognition_step5c_text_routing import ask
from playground import user_messages


@pytest.mark.parametrize('text,kept', [('마늘', ['마늘']), ('간장', ['간장']), ('소금', ['소금']),
                                       ('간장, 소금', ['간장', '소금'])])
def test_seasoning_only_keeps_the_recognised_names(text, kept):
    result = ask(text)['recognition']
    assert result['issues'] == ['NON_SEASONING_INGREDIENT_REQUIRED']
    assert user_messages.carried_ingredients(result) == kept


def test_seasoning_with_a_main_ingredient_is_recommended():
    result = ask('닭다리살, 간장, 소금')['recognition']
    assert result['status'] == 'CANDIDATES' and not result['issues']


def test_every_listed_code_has_user_words_without_codes():
    for code, (reason, action) in user_messages.ISSUE_TEXT.items():
        assert code not in reason + action and '_' not in reason + action
    assert user_messages.explain('LIMITED', ['SOMETHING_NEW']) == [user_messages.GENERIC]
    assert user_messages.explain('LIMITED', ['UNRELATED_OR_UNCLEAR_INPUT', 'UNRELATED_INPUT']) == [
        user_messages.ISSUE_TEXT['UNRELATED_INPUT']]


def screen():
    import streamlit as st
    from playground import recognition_panel
    st.session_state.setdefault('recognition_result', {
        'status': 'LIMITED', 'candidates': [], 'issues': ['NON_SEASONING_INGREDIENT_REQUIRED'],
        'statistics': {'confirmed_ingredients': ['간장', '소금']}})
    recognition_panel.render_recognition_result(st)


def test_screen_shows_reason_and_adds_a_main_ingredient(monkeypatch):
    from playground import recognition_panel
    sent = []
    monkeypatch.setattr(recognition_panel, 'run_menu_request_step', lambda st, request, label, resolver=None: sent.append(request))
    app = AppTest.from_function(screen).run(timeout=20)
    assert not app.exception
    shown = ' '.join(x.value for x in app.info)
    assert '주재료' in shown and 'NON_SEASONING' not in shown and not any('Agent 이슈' in w.value for w in app.warning)
    assert any('간장, 소금' in c.value for c in app.caption)
    app.text_input(key='recognition_add_main').set_value('닭고기').run(timeout=20)
    app.button(key='recognition_add_main_submit').click().run(timeout=20)
    assert sent == [{'kind': 'TEXT', 'text': '간장, 소금, 닭고기'}]

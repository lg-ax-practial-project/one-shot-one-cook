"""Handover v2 U-05 (D-1 간장) and U-06 (DEV-R02 menu name typos). Fakes only: no model, DB or web call.

U-05: "간장" alone is an ingredient (main-ingredient guide); "간장 만드는 법" / "간장을 만들고 싶어" look for soy sauce
itself (never 간장게장); "닭다리살·간장·소금" is an ingredient recommendation.
U-06: "김치찌게", "카래라이스", "치킨 가라아개" ask "혹시 ~?" first; nothing is switched and no web search runs until the
user answers; correct names, non-food words and unknown menus keep their paths.
"""
import pytest

from agent.recognition.menu_flow import run_menu_request
from agent.recognition.nodes import condiment_titles, making_condiment
from agent.recognition.runtime import recognition_runtime
from agent.recognition.spelling import suggestions
from agent.tests.test_recognition_step5c_text_routing import ROWS, Repo, recipe
from agent.tests.test_recognition_text_conditions import LLM

EXTRA = [recipe('R-GJ', '간장게장', ['꽃게', '간장'], {'간장': '양념'}),
         recipe('R-SOY', '맛간장 만들기', ['간장', '설탕', '양파'], {'설탕': '양념'}),
         recipe('R-KIMCHI', '김치찌개', ['김치', '돼지고기', '두부']),
         recipe('R-GARLIC', '마늘장아찌', ['마늘', '간장', '식초'], {'간장': '양념', '식초': '양념'})]


class TitledRepo(Repo):
    def menu_titles(self):
        return sorted({r['title'] for r in self.rows})


class WebCount:
    """External runtime stand-in: any use is a failure of the 'no web search before the answer' rule."""
    def __getattr__(self, name):
        raise AssertionError('web search must not run: ' + name)


def ask(text, intent=None, rows=ROWS + EXTRA, **options):
    llm = LLM(**(intent or {'intent': 'UNCLEAR'}))
    return run_menu_request({'kind': 'TEXT', 'text': text}, repository=TitledRepo(rows), allow_external=False,
                            recognition_runtime=recognition_runtime(llm=llm), **options)


# U-05 ---------------------------------------------------------------------------------------------------------

def test_soy_alone_is_an_ingredient_and_asks_for_a_main_one():
    out = ask('간장')
    assert out['recognition']['issues'] == ['NON_SEASONING_INGREDIENT_REQUIRED'] and out['menu'] is None
    from playground.user_messages import ISSUE_TEXT
    assert '간장 만드는 법' in ISSUE_TEXT['NON_SEASONING_INGREDIENT_REQUIRED'][1]


@pytest.mark.parametrize('text', ['간장 만드는 법', '간장을 만들고 싶어'])
def test_making_soy_sauce_looks_for_soy_sauce_itself(text):
    assert making_condiment('간장', text)
    out = ask(text, dict(intent='MENU', menu_name='간장'))
    ids = [c['recipe_id'] for c in out['recognition']['candidates']]
    assert 'R-GJ' not in ids and 'R-GARLIC' not in ids  # dishes seasoned with soy sauce are not "soy sauce"
    assert ids == ['R-SOY'] and out['menu'] == '간장'


def test_making_soy_sauce_without_a_db_recipe_keeps_the_web_option():
    out = ask('간장 만드는 법', dict(intent='MENU', menu_name='간장'), rows=ROWS + EXTRA[:1])
    assert out['recognition']['candidates'] == [] and out['menu'] == '간장'
    assert out['decision_reason'] == 'EXTERNAL_SEARCH_DISABLED'  # allowed by the user: same menu web search


def test_soy_in_an_ingredient_list_is_a_recommendation():
    out = ask('닭다리살·간장·소금')
    assert out['menu'] is None and [c['recipe_id'] for c in out['recognition']['candidates']] == ['R-KARA']


def test_making_check_is_narrow():
    assert not making_condiment('간장게장', '간장게장 만드는 법')  # a dish, not a condiment: unchanged
    assert not making_condiment('간장', '간장 요리 추천')         # no making words
    assert making_condiment('고추장', '고추장 담그는 법')
    rows = [{'title': '집간장 담그기'}, {'title': '간장게장'}, {'title': '간장(양조)'}, {'title': '간장닭조림'}]
    assert [r['title'] for r in condiment_titles(rows, '간장')] == ['집간장 담그기', '간장(양조)']


def test_garlic_alone_still_finds_garlic_dishes():
    out = ask('마늘')
    assert [c['recipe_id'] for c in out['recognition']['candidates']] == ['R-GARLIC']


# U-06 ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('typed,title,rows', [
    ('김치찌게', '김치찌개', ROWS + EXTRA), ('카래라이스', '카레라이스', ROWS), ('치킨 가라아개', '치킨 가라아게', ROWS)])
def test_typo_asks_first_and_never_switches_or_searches(typed, title, rows):
    out = ask(typed, dict(intent='MENU', menu_name=typed), rows=rows, external_runtime=WebCount())
    assert out['decision'] == 'NO_FALLBACK' and out['decision_reason'] == 'SPELLING_CHECK_REQUIRED'
    assert out['spelling_suggestions'][0]['title'] == title
    assert out['menu'] == typed and out['menu_source'] is None  # the user's own menu, no automatic switch
    assert out['web_search']['triggered'] is False


def test_keeping_the_typed_name_goes_on_as_before():
    out = ask('김치찌게', dict(intent='MENU', menu_name='김치찌게'), check_spelling=False)
    assert 'spelling_suggestions' not in out and out['decision_reason'] == 'EXTERNAL_SEARCH_DISABLED'


def test_picking_the_suggestion_finds_the_db_menu():
    out = ask('김치찌개', dict(intent='MENU', menu_name='김치찌개'))
    assert out['decision'] == 'DB_MATCH' and 'spelling_suggestions' not in out


@pytest.mark.parametrize('text,intent', [('바질페스토', dict(intent='MENU', menu_name='바질페스토')),
                                         ('바보', dict(intent='UNRELATED')), ('카레라이스', None)])
def test_no_question_for_correct_unknown_or_non_food_input(text, intent):
    out = ask(text, intent)
    assert 'spelling_suggestions' not in out


def test_suggestions_are_limited_to_near_titles():
    titles = ['김치찌개', '김치찜', '참치김치찌개', '된장찌개']
    assert suggestions('김치찌게', titles) == [{'title': '김치찌개', 'distance': 1}]
    assert suggestions('김치찌개', titles) == []          # identical title
    assert suggestions('찌개', titles) == []              # too short to guess
    assert suggestions('계란마리', ['계란말이'])[0]['title'] == '계란말이'


def test_screen_shows_the_question_and_runs_only_after_the_user_answers(monkeypatch, tmp_path):
    import playground.recognition_panel as panel
    from agent.tests.test_recognition_playground import setup
    app, calls = setup(monkeypatch, tmp_path)
    sent = []

    def menu_request(data, **options):
        sent.append((data['text'], options.get('check_spelling', True)))
        menu = data['text']
        return ask(menu, dict(intent='MENU', menu_name=menu), **({'check_spelling': False}
                                                                if options.get('check_spelling') is False else {}))
    monkeypatch.setattr(panel, 'run_menu_request', menu_request)
    app.selectbox(key='recognition_kind').set_value('텍스트 (메뉴명·자연어 추천)').run(timeout=25)
    app.text_input(key='recognition_text').set_value('김치찌게').run(timeout=25)
    app.button(key='recognition_submit').click().run(timeout=25)
    assert not app.exception and sent == [('김치찌게', True)]
    assert any('혹시 김치찌개를 말씀하신 건가요?' in str(x.value) for x in app.markdown)
    app.button(key='recognition_spelling_0').click().run(timeout=25)
    assert not app.exception and sent[-1] == ('김치찌개', True)
    assert app.session_state['recognition_menu_request']['decision'] == 'DB_MATCH'

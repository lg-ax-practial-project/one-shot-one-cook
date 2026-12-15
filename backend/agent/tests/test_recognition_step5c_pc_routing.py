"""STEP 5-C PC verification (live DB, 12/15): two routing gaps found after #208.

- '감자·양파', '닭다리살·간장·생강' (middle-dot lists) were not split, so they went to the web recipe search.
- '바보' (no menu title, not an ingredient) was treated as a menu name and sent to the web recipe search.
Fakes only: no network.
"""
from agent.entrypoints import run_menu_request
from agent.recognition.runtime import recognition_runtime
from agent.tests.test_recognition_step5c_text_routing import Repo


class IntentLLM:
    model = 'fake'

    def __init__(self, intent, **fields):
        self.calls = 0
        self.intent = {'intent': intent, 'menu_name': None, 'ingredients': [], 'excluded_ingredients': [],
                       'allergens': [], 'required_ingredients': [], 'no_spicy': False, **fields}

    def ready(self):
        pass

    def structured(self, system, data, schema, timeout):
        self.calls += 1
        return dict(self.intent), {}


def ask(text, llm=None):
    runtime = recognition_runtime(llm=llm) if llm else None
    return run_menu_request({'kind': 'TEXT', 'text': text}, repository=Repo(), allow_external=True,
                            recognition_runtime=runtime)


def test_middle_dot_ingredient_list_is_recommended_like_a_space_list():
    dot, space = ask('닭다리살·간장·생강'), ask('닭다리살 간장 생강')
    assert dot['web_search']['triggered'] is False and dot['decision'] == 'NO_FALLBACK'
    assert [c['recipe_id'] for c in dot['recognition']['candidates']] == \
        [c['recipe_id'] for c in space['recognition']['candidates']] == ['R-KARA']


def test_a_non_food_word_is_classified_and_never_searched_on_the_web():
    llm = IntentLLM('UNRELATED')
    out = ask('바보', llm)
    assert llm.calls == 1
    assert out['web_search']['triggered'] is False and out['menu'] is None
    assert 'UNRELATED_INPUT' in out['recognition']['issues']


def test_an_unknown_menu_name_keeps_the_web_recipe_path():
    out = ask('바질페스토', IntentLLM('MENU', menu_name='바질페스토'))
    assert out['menu'] == '바질페스토' and out['decision'] in {'WEB_FALLBACK', 'NO_FALLBACK'}


def test_titles_and_ingredients_need_no_intent_call():
    llm = IntentLLM('UNRELATED')
    assert ask('카레라이스', llm)['decision'] == 'DB_MATCH'
    assert ask('감자 양파', llm)['menu'] is None
    assert llm.calls == 0

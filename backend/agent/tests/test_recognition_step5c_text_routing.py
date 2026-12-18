"""STEP 5-C TASK 2: bare ingredient words typed as text are the user's ingredients, not a menu name.

Before: "마늘", "간장", "소금 간장", "달걀" were looked up as menu titles and, with no identical menu, sent to the
web recipe search (and "계란" matched "삼색계란찜" by substring while "달걀" did not). Fakes only: no network.
"""
from copy import deepcopy

import pytest

from agent.entrypoints import run_menu_request
from agent.recommendation.normalization import ingredient_key


def recipe(rid, title, names, groups=None):
    groups = groups or {}
    return {'recipe_id': rid, 'dish_id': 'D-' + rid, 'version': 1, 'title': title, 'verification': 'imported',
            'base_servings': 2, 'source': {},
            'ingredients': [{'key': f'i{n}', 'name': name, 'amount_text': '1개', 'group': groups.get(name, '주재료')}
                            for n, name in enumerate(names)],
            'steps': [{'instruction': '만든다.'}]}


ROWS = [
    recipe('R-EGG', '삼색계란찜', ['달걀', '당근', '소금']),
    recipe('R-KARA', '치킨 가라아게', ['닭다리살', '간장', '생강', '마늘'], {'간장': '양념', '생강': '양념', '마늘': '양념'}),
    recipe('R-CURRY', '카레라이스', ['감자', '양파', '카레', '쇠고기']),
    recipe('R-SOUP', '대파국', ['대파', '쇠고기', '국간장']),
]


class Repo:
    data_mode = 'live'
    max_distance = .5

    def __init__(self, rows=ROWS):
        self.rows, self.title_calls = [deepcopy(r) for r in rows], []

    def search_titles(self, text):
        self.title_calls.append(text)
        key = text.replace(' ', '')
        return [deepcopy(r) for r in self.rows if key in r['title'].replace(' ', '')]

    def by_title(self, text, exact=True):
        return [deepcopy(r) for r in self.rows if r['title'].replace(' ', '') == text.replace(' ', '')]

    def ingredient_keys(self):
        return {ingredient_key(i['name']) for r in self.rows for i in r['ingredients']}

    def vector_search(self, query, runtime, limit=3):
        return []

    def recommendation_data(self, request, runtime):
        return {'recipes': deepcopy(self.rows), 'labels': [], 'popularity': [],
                'data_status': {'candidate_recipe_count': len(self.rows), 'roles': 'TABLE_NOT_APPLIED',
                                'popularity': 'TABLE_NOT_APPLIED'}}

    def get_original(self, rid):
        return next((deepcopy(r) for r in self.rows if r['recipe_id'] == rid), None)

    def get_curated(self, rid):
        return None


def ask(text, repo=None, runtime=None):
    return run_menu_request({'kind': 'TEXT', 'text': text}, repository=repo or Repo(), allow_external=True,
                            recognition_runtime=runtime)


def menu_intent(name):
    from agent.recognition.runtime import recognition_runtime
    from agent.tests.test_recognition_text_conditions import LLM
    return recognition_runtime(llm=LLM(intent='MENU', menu_name=name))


@pytest.mark.parametrize('text', ['마늘', '간장', '소금', '소금 간장', '마늘 간장 소금'])
def test_seasoning_words_never_raise_or_reach_the_web(text):
    out = ask(text)
    assert out['web_search']['triggered'] is False and out['menu_source'] is None
    assert out['recognition']['status'] == 'LIMITED'
    assert out['recognition']['issues'] == ['NON_SEASONING_INGREDIENT_REQUIRED']


@pytest.mark.parametrize('text', ['계란', '달걀'])
def test_egg_words_give_the_same_ingredient_result(text):
    out = ask(text)
    assert out['web_search']['triggered'] is False
    assert [c['recipe_id'] for c in out['recognition']['candidates']] == ['R-EGG']


def test_ingredient_words_are_recommended_from_all_of_them():
    out = ask('닭다리살 간장 생강')
    assert out['web_search']['triggered'] is False and out['decision'] == 'NO_FALLBACK'
    assert [c['recipe_id'] for c in out['recognition']['candidates']] == ['R-KARA']


@pytest.mark.parametrize('text,rid', [('카레라이스', 'R-CURRY'), ('치킨 가라아게', 'R-KARA'), ('대파국', 'R-SOUP')])
def test_a_menu_name_stays_a_menu_even_when_it_contains_ingredient_words(text, rid):
    out = ask(text)
    assert out['decision'] == 'DB_MATCH'
    assert out['menu_source']['db_candidates'][0]['recipe_id'] == rid


def test_a_word_that_is_not_an_ingredient_keeps_the_menu_path():
    out = ask('바질페스토', runtime=menu_intent('바질페스토'))  # G01: the intent step names it a menu
    assert out['menu'] == '바질페스토' and out['decision'] in {'WEB_FALLBACK', 'NO_FALLBACK'}


def test_without_ingredient_knowledge_the_old_menu_path_is_kept():
    old = type('OldRepo', (), {k: v for k, v in vars(Repo).items() if k != 'ingredient_keys'})()
    old.rows, old.title_calls = deepcopy(ROWS), []
    out = ask('마늘', old, runtime=menu_intent('마늘'))  # G01: without ingredient knowledge the intent step decides
    assert out['menu'] == '마늘'

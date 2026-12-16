"""v3 E2E on 6e88684: a whole aromatic (마늘) alone finds dishes where it is the main ingredient (마늘장아찌) instead of
always asking for a main ingredient; with none, the guide stays. The sentence conditions are shown in user words,
never as a raw dict. Fakes only: no network."""
from agent.recommendation.engine import aromatic_main, rank_recipes, whole_aromatic
from agent.tests.test_recognition_step5c_text_routing import ROWS, Repo, ask, recipe
from playground import user_messages

PICKLE = recipe('R-GARLIC', '마늘장아찌', ['마늘', '간장', '식초', '설탕'],
                {'간장': '양념', '식초': '양념', '설탕': '양념'})


def test_whole_aromatic_is_not_a_prepared_seasoning():
    assert whole_aromatic('마늘') and whole_aromatic('생강') and not whole_aromatic('다진마늘')
    assert not whole_aromatic('간장')
    assert aromatic_main({'name': '마늘', 'group': '주재료', 'amount_text': '20쪽'}, '마늘장아찌')
    assert aromatic_main({'name': '통마늘', 'group': '주재료', 'amount_text': '200g'}, '삼겹살구이') is False
    assert not aromatic_main({'name': '마늘', 'group': '양념', 'amount_text': '2쪽'}, '불고기')
    assert not aromatic_main({'name': '다진마늘', 'group': '주재료', 'amount_text': '1큰술'}, '마늘빵')


def test_garlic_alone_finds_a_garlic_dish():
    result = ask('마늘', Repo(ROWS + [PICKLE]))['recognition']
    assert result['status'] == 'CANDIDATES'
    assert [c['recipe_id'] for c in result['candidates']] == ['R-GARLIC']  # 가라아게 uses 마늘 only as seasoning


def test_garlic_with_seasonings_still_finds_it_and_without_one_the_guide_stays():
    assert ask('마늘, 간장, 소금', Repo(ROWS + [PICKLE]))['recognition']['candidates'][0]['recipe_id'] == 'R-GARLIC'
    result = ask('마늘')['recognition']
    assert result['issues'] == ['NON_SEASONING_INGREDIENT_REQUIRED']
    assert user_messages.carried_ingredients(result) == ['마늘']


def test_garlic_in_a_seasoning_group_is_still_a_seasoning():
    rows = rank_recipes([ROWS[1]], {'confirmed_ingredients': ['닭다리살'], 'selection_mode': 'ALL_AVAILABLE'})
    row = rows['ranked_candidates'][0]
    assert '마늘' in row['missing_seasonings'] and '마늘' not in row['missing_ingredients']


def test_sentence_conditions_in_user_words():
    text = user_messages.condition_text({'required_ingredients': [], 'excluded': [], 'check_required': [],
                                         'allergy_check': []})
    assert text == ''
    text = user_messages.condition_text({'excluded_ingredients': ['오이'], 'spicy': 'none', 'required_ingredients': ['계란'],
                                         'excluded': ['R-1', 'R-2'], 'allergy_check': [{'recipe_id': 'R-3'}]})
    assert text == '꼭 넣을 재료 계란 · 뺄 재료 오이 · 맵지 않게 · 조건 때문에 뺀 메뉴 2개 · 알레르기 확인이 필요한 메뉴 1개'
    assert '{' not in text and 'R-' not in text


# v3 TASK 3.2: taste sentences without a menu or ingredients use the taste rules + semantic query.
import pytest  # noqa: E402

from agent.tests.test_recognition_text_conditions import Catalog, run  # noqa: E402
from agent.tests.test_recognition_text_conditions import recipe as plain  # noqa: E402

MENU = [plain('S', '닭가슴살 샐러드', '닭가슴살', '양상추'), plain('K', '김치찌개', '김치', '돼지고기', '고춧가루'),
        plain('B', '보리차', '보리')]


def run_text(text, catalog, **intent):
    return run(text, catalog, **intent)


@pytest.mark.parametrize('text,intent,expected', [
    ('스트레스받아서 매운 요리 추천해 줘', 'RECOMMEND', 'K'),
    ('오늘은 가볍게 먹고 싶어', 'RECOMMEND', 'S'),
    ('오늘은 단백질 데이', 'UNRELATED', None),  # the intent step called it unrelated; 단백질 is a known taste term
])
def test_taste_sentence_recommends(text, intent, expected):
    catalog = Catalog(*MENU)
    out = run_text(text, catalog, intent=intent)
    assert out['status'] == 'CANDIDATES'  # (the fake catalog does not run the vector lookup)
    ids = [c['recipe_id'] for c in out['candidates']]
    assert 'B' not in ids
    if expected:
        assert ids[0] == expected


def test_vague_or_unrelated_text_without_taste_terms_is_unchanged():
    catalog = Catalog(*MENU)
    assert 'RECOMMENDATION_DETAILS_REQUIRED' in run_text('오늘 뭐 해먹지?', catalog, intent='RECOMMEND')['issues']
    assert 'UNRELATED_INPUT' in run_text('바보', catalog, intent='UNRELATED')['issues']
    assert catalog.vector_calls == 0

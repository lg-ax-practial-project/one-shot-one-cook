"""STEP 5-C TASK 3: a recipe whose mains the user lacks is a last-stage ALL_AVAILABLE fallback only."""
from agent.recommendation.engine import rank_recipes


def dish(rid, title, mains, subs):
    ing = [{'key': f'm{i}', 'name': n, 'group': '주재료'} for i, n in enumerate(mains)]
    ing += [{'key': f's{i}', 'name': n, 'group': '부재료'} for i, n in enumerate(subs)]
    return {'recipe_id': rid, 'dish_id': 'D' + rid, 'version': 1, 'title': title, 'verification': 'imported',
            'steps': [{'instruction': '익힌다'}], 'ingredients': ing}


CURRY = dish('C', '카레라이스', ['카레', '밥'], ['감자', '양파', '당근'])
HASH = dish('H', '감자볶음', ['감자'], ['양파'])
ONE = dish('O', '양파장아찌', ['오이'], ['양파'])   # uses one core only


def ask(recipes, have, **kw):
    return rank_recipes(recipes, {'confirmed_ingredients': have, 'selection_mode': 'ALL_AVAILABLE', **kw})


def test_curry_with_potato_onion_is_kept_with_main_missing_and_relaxation_marked():
    row = ask([CURRY], ['감자', '양파'])['ranked_candidates'][0]
    assert row['recipe_id'] == 'C' and row['recommendation_status'] == 'ESTIMATED'
    assert 'main_unused' in row['relaxed_conditions']
    assert set(row['missing_main_ingredients']) == {'카레', '밥'}
    assert '주재료(' in row['reasons'][0] and '추가 필요' in row['reasons'][0]


def test_main_using_candidate_always_ranks_first():
    ids = [r['recipe_id'] for r in ask([CURRY, HASH], ['감자', '양파', '당근'])['ranked_candidates']]
    assert ids == ['H', 'C']


def test_single_core_overlap_is_not_enough_without_a_main():
    assert not [r for r in ask([ONE], ['양파', '감자'])['ranked_candidates'] if r['recipe_id'] == 'O']


def test_main_selected_is_unchanged():
    out = rank_recipes([CURRY], {'confirmed_ingredients': ['감자', '양파'], 'selection_mode': 'MAIN_SELECTED',
                                 'main_ingredients': ['감자']})
    assert not out['ranked_candidates']


def test_hard_exclusion_still_wins():
    out = ask([CURRY], ['감자', '양파'], hard_constraints={'excluded_ingredients': ['카레']})
    assert not out['ranked_candidates']

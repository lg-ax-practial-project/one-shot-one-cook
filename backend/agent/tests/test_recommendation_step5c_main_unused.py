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


def test_curry_is_kept_even_when_main_using_candidates_already_fill_the_target():
    # PC live DB (12/15): five main-using recipes filled the target in the first stage, so the count-gated last
    # stage never ran and 카레라이스 disappeared from 감자·양파 again.
    fillers = [dish(f'F{i}', f'감자요리{i}', ['감자'], ['양파']) for i in range(6)]
    ranked = ask(fillers + [CURRY], ['감자', '양파'])['ranked_candidates']
    ids = [r['recipe_id'] for r in ranked]
    assert ids[-1] == 'C' and set(ids[:-1]) == {f'F{i}' for i in range(6)}
    assert ranked[-1]['relaxed_conditions'][0] == 'main_unused'


def test_relaxed_core_use_still_stops_once_the_target_is_filled():
    fillers = [dish(f'F{i}', f'감자요리{i}', ['감자'], ['양파']) for i in range(6)]
    ranked = ask(fillers + [ONE], ['감자', '양파'])['ranked_candidates']
    assert 'O' not in [r['recipe_id'] for r in ranked]


EGGPLANT = dish('E', '가지된장찜', ['가지', '돼지고기', '다진파'], ['양파', '청고추'])
SCALLION_SOUP = dish('S', '대파국', ['대파'], ['쇠고기'])


def test_an_aromatic_filed_as_main_next_to_real_mains_does_not_pull_the_dish_in():
    # PC live DB (12/15): '다진파' under 주재료 made 가지된장찜 appear for every 대파 input (4 of 15 probes).
    assert not [r for r in ask([EGGPLANT], ['대파', '양파'])['ranked_candidates'] if r['recipe_id'] == 'E'
                and 'main_unused' not in r['relaxed_conditions']]


def test_an_aromatic_named_in_the_title_or_alone_stays_main():
    row = ask([SCALLION_SOUP], ['대파', '쇠고기'])['ranked_candidates'][0]
    assert row['recipe_id'] == 'S' and not row['relaxed_conditions']

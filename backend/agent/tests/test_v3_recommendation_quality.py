"""v3 TASK 2: substitutes score below exact matches, different cuts are not the same ingredient, a bulk aromatic
filed as 주재료 stays a main, and a recipe that still needs a main the user lacks is not ranked first."""
from copy import deepcopy

from agent.recommendation import engine
from agent.recommendation.engine import rank_recipes, relation


def dish(rid, title, mains, subs=(), amounts=None):
    amounts = amounts or {}
    ing = [{'key': f'm{i}', 'name': n, 'group': '주재료', 'amount_text': amounts.get(n, '1개')} for i, n in enumerate(mains)]
    ing += [{'key': f's{i}', 'name': n, 'group': '부재료', 'amount_text': amounts.get(n, '1개')} for i, n in enumerate(subs)]
    return {'recipe_id': rid, 'dish_id': 'D' + rid, 'version': 1, 'title': title, 'verification': 'imported',
            'steps': [{'instruction': '익힌다'}], 'ingredients': ing}


def single(recipes, name):
    return rank_recipes(recipes, {'confirmed_ingredients': [name], 'selection_mode': 'MAIN_SELECTED',
                                  'main_ingredients': [name]})['ranked_candidates']


def test_relation_kinds():
    assert relation('계란', '달걀', '') == 'EXACT'
    assert relation('적양파', '양파', '') == 'SUBSTITUTE' and relation('양파', '적양파', '') == 'SUBSTITUTE'
    assert relation('방울토마토', '토마토', '') == 'SUBSTITUTE'
    assert relation('닭가슴살', '닭다리', '') == 'SUBSTITUTE'
    assert relation('닭가슴살', '닭', '닭날개튀김') == 'SUBSTITUTE'  # generic name, title names another cut
    assert relation('닭가슴살', '닭', '닭강정') == 'EXACT' and relation('닭고기', '닭다리살', '') == 'EXACT'
    assert relation('닭다리살', '닭다리', '') == 'EXACT'
    assert relation('양파', '감자', '') is None


def test_substitute_keeps_both_names_and_scores_below_exact():
    salad = dish('T', '토마토샐러드', ['토마토'], ['양상추'])
    exact = single([salad], '토마토')[0]
    sub = single([salad], '방울토마토')[0]
    assert sub['recipe_id'] == 'T' and sub['fit_score'] < exact['fit_score']
    assert sub['substituted_ingredients'] == [{'recipe_ingredient': '토마토', 'confirmed_ingredient': '방울토마토'}]
    assert '토마토←방울토마토' in sub['reasons'][0]
    assert 'substituted_ingredients' not in exact


def test_red_onion_finds_onion_dishes():
    assert [r['recipe_id'] for r in single([dish('O', '양파전', ['양파'], ['밀가루'])], '적양파')] == ['O']


def test_breast_ranks_breast_dish_before_another_cut():
    breast = dish('B', '닭가슴살샐러드', ['닭가슴살'], ['양상추'])
    wings = dish('W', '닭날개튀김', ['닭'], ['녹말가루'])
    ids = [r['recipe_id'] for r in single([wings, breast], '닭가슴살')]
    assert ids[0] == 'B' and 'W' in ids


def test_bulk_aromatic_main_keeps_pancake_and_garnish_does_not():
    pancake = dish('P', '동래파전', ['밀가루', '실파'], ['계란'], amounts={'실파': '1컵', '밀가루': '1컵'})
    garnish = dish('G', '가지된장찜', ['가지', '돼지고기', '다진파'], ['양파'], amounts={'다진파': '1큰술'})
    assert [r['recipe_id'] for r in single([pancake, garnish], '쪽파')] == ['P']
    assert not single([garnish], '대파')


def test_missing_main_goes_after_a_dish_the_user_can_make():
    eel = dish('E', '장어계란말이', ['장어', '계란'])
    roll = dish('R', '계란말이', ['계란'], ['대파', '당근', '양파'])
    assert [r['recipe_id'] for r in single([eel, roll], '계란')][0] == 'R'
    old = deepcopy(engine.POLICY)
    try:
        engine.POLICY['missing_main_rank'] = {'MAIN_SELECTED': 'OFF', 'ALL_AVAILABLE': 'OFF'}
        assert [r['recipe_id'] for r in single([eel, roll], '계란')][0] == 'E'  # the ratio score alone
    finally:
        engine.POLICY.clear(); engine.POLICY.update(old)

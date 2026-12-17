"""F09/F10: the user-facing recommendation reason comes from the row's own score data (no model call) and
matches the missing-ingredient result; a missing main ingredient is told apart from other ingredients and
basic seasonings."""
from agent.recommendation.engine import explain, rank_recipes


def recipe(rid, title, items, dish=None):
    return {'recipe_id': rid, 'dish_id': dish or rid, 'version': 1, 'title': title, 'verification': 'imported',
            'ingredients': [{'key': f'i{n}', 'name': name, 'group': group} for n, (name, group) in enumerate(items)],
            'steps': [{'instruction': '조리한다.'}]}


def test_template_uses_only_score_data():
    row = {'owned_ingredients': ['감자', '양파', '당근', '달걀'], 'used_owned_ingredients': ['감자', '양파', '당근'],
           'missing_main_ingredients': [], 'missing_ingredients': ['쇠고기'], 'missing_seasonings': ['소금']}
    assert explain(row) == ('보유 재료 4개 중 3개를 활용할 수 있어요(감자, 양파, 당근). 추가로 쇠고기가 필요해요. '
                            '기본 양념 소금은 집에 있는지 확인해 주세요.')


def test_missing_main_is_named_separately():
    row = {'owned_ingredients': ['감자', '양파'], 'used_owned_ingredients': ['감자', '양파'],
           'missing_main_ingredients': ['카레'], 'missing_ingredients': ['카레', '당근'], 'missing_seasonings': [],
           'role_basis': 'HEURISTIC'}
    text = explain(row)
    assert '주재료 카레가 꼭 필요해요.' in text and '추가로 당근이 필요해요.' in text and '추정' in text


def test_every_ranked_row_explains_its_own_missing_ingredients():
    recipes = [recipe('R1', '감자볶음', [('감자', '주재료'), ('양파', '부재료'), ('소금', '양념')]),
               recipe('R2', '감자전', [('감자', '주재료'), ('부침가루', '부재료'), ('식용유', '양념')])]
    out = rank_recipes(recipes, {'confirmed_ingredients': ['감자', '양파', '당근', '달걀'], 'selection_mode': 'ALL_AVAILABLE'})
    assert out['ranked_candidates']
    for row in out['ranked_candidates']:
        text = row['explanation']
        assert f"보유 재료 4개 중 {len(row['used_owned_ingredients'])}개" in text
        for name in row['missing_ingredients']:
            assert name in text
        for name in row['missing_seasonings']:
            assert name in text


def test_f10_non_pantry_seasonings_are_not_called_basic_seasonings():
    """Live evaluation: 다시마·멸치·쌈장 (오므라이스) and 월계수잎 (채소수프) were listed as 기본 양념."""
    from agent.recommendation.engine import explain
    row = {'owned_ingredients': ['양파', '당근', '달걀'], 'used_owned_ingredients': ['양파', '당근', '달걀'],
           'missing_main_ingredients': ['밥'], 'missing_ingredients': ['밥', '전분'],
           'missing_seasonings': ['물', '쌈장', '후춧가루', '소금', '멸치', '다시마', '물', '[절임용 소금물] 소금'],
           'role_basis': 'HEURISTIC'}
    text = explain(row)
    basic = text.split('기본 양념 ')[1]
    assert '물' in basic and '소금' in basic and '후춧가루' in basic
    assert not any(x in basic for x in ('쌈장', '멸치', '다시마'))
    assert '양념·부재료 쌈장, 멸치, 다시마도 준비해야 해요.' in text
    assert '[' not in text and text.count('물,') + text.count('물은') == 1

"""F13: a source that divides one listed ingredient across steps ("물(80ml)" then "물(40ml)") shows each step's
share on that step's task, never the list total on the first task. Steps and names are the 하차푸리 external web
recipe of the live run (dough part); the model output mirrors that run (t3 left 물 off, t4 had no keys)."""
from copy import deepcopy

from agent.planning.graph import run_planning
from agent.planning.runtime import BudgetLimits, RequestRuntime


def original():
    return {'recipe_id': 'ext-khachapuri', 'dish_id': None, 'version': 1, 'title': '아차룰리 하차푸리', 'base_servings': 2,
            'verification': 'external_unreviewed', 'source': {'kind': 'unit_test_not_real_recipe'},
            'ingredients': [{'key': 'ing-4', 'name': '강력분 Flour(Strong)', 'amount_text': '200g'},
                            {'key': 'ing-5', 'name': '물 Water(35°C)', 'amount_text': '120ml'},
                            {'key': 'ing-6', 'name': '드라이이스트 Dry Eeast', 'amount_text': '2g'},
                            {'key': 'ing-7', 'name': '설탕 Sugar', 'amount_text': '6g'},
                            {'key': 'ing-8', 'name': '소금 Salt', 'amount_text': '4g'}],
            'steps': [{'instruction': '물(80ml)과 소금(4g)을 함께 풀어준다.'},
                      {'instruction': '강력분(100g)을 넣고 꽤 걸게 반죽한다.'},
                      {'instruction': '°C의 물(40ml)에 설탕(6g)과 드라이이스트(2g)를 섞는다.'},
                      {'instruction': '나머지 강력분(100g)과 함께 이스트물을 넣는다.'}]}


def task(key, step, text, keys, parents=()):
    return {'local_id': key, 'source_step': step, 'action': 'PREP', 'instruction': text, 'ingredient_keys': keys,
            'tools': ['볼'], 'depends_on': list(parents), 'estimated_min_sec': None, 'estimated_max_sec': None,
            'completion_condition': '원문에서 요구한 상태', 'completion_quote': None}


def proposal():
    return {'recipe_id': 'ext-khachapuri', 'recipe_version': 1, 'extra_ingredients': [], 'tasks': [
        task('t1', 1, '물을 나누어 일부에 소금을 풀어주세요.', ['ing-5', 'ing-8']),
        task('t2', 2, '강력분을 나누어 일부를 소금물에 넣고 걸게 반죽해주세요.', ['ing-4'], ['t1']),
        task('t3', 3, '남겨 둔 물에 설탕과 드라이이스트를 섞어주세요.', ['ing-7', 'ing-6']),
        task('t4', 4, '반죽에 남겨 둔 강력분과 이스트물을 넣어주세요.', [], ['t2', 't3'])]}


class Provider:
    model = 'unit-test-no-api'
    calls = 0

    def ready(self):
        pass

    def structured(self, system, data, schema, timeout):
        Provider.calls += 1
        return {'recipes': [deepcopy(proposal())]}, {}


class Repository:
    data_mode = 'live'

    def get_original(self, rid):
        return original()

    def get_curated(self, rid):
        raise AssertionError


def cards(servings):
    request = {'recipe_ids': ['ext-khachapuri'], 'servings': servings, 'preferences': {}, 'appliance_ids': [],
               'auto_generate': True, 'base_servings': {'ext-khachapuri': 2}}
    plan, _ = run_planning(request, repository=Repository(),
                           runtime=RequestRuntime(llm=Provider(), limits=BudgetLimits(recipe_calls=2)))
    assert plan.plan_status in {'READY', 'CONDITIONAL'}, plan.validation_issues
    out = {}
    for t in plan.cooking_tasks:
        local = t.task_id.split(':')[-1]
        if local in {'t1', 't2', 't3', 't4'}:
            out[local] = {i.name: i.amount_text for i in t.ingredients}
    return out


def test_each_step_shows_its_own_share_of_a_split_ingredient():
    shown = cards(2)
    assert shown['t1'] == {'물 Water(35°C)': '80mL', '소금 Salt': '4g'}
    flour = [amount for t in ('t2', 't4') for name, amount in shown[t].items() if '강력분' in name]
    assert flour == ['100g', '100g']
    water3 = [amount for name, amount in shown['t3'].items() if name.startswith('물')]
    assert water3 == ['40mL']
    # The list totals (120mL, 200g) never appear on a step.
    assert not any(a in {'120mL', '200g'} for t in shown.values() for a in t.values())


def test_split_shares_scale_with_servings():
    shown = cards(4)
    water = [a for t in ('t1', 't3') for n, a in shown[t].items() if n.startswith('물')]
    flour = [a for t in ('t2', 't4') for n, a in shown[t].items() if n.startswith('강력분')]
    assert water == ['160mL', '80mL'] and flour == ['200g', '200g']

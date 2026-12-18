"""P0 12/18 TASK 1 (PWA 실기기): 연어오픈샌드위치(MF-398-v2) and 연어샐러드(MF-142-v2) were BLOCKED with
RAW_FOOD_WITHOUT_HEAT + SAFETY_CONFIRMATION_MISSING, so Cooking could not start. The safety rule matched '연어' inside
'훈제연어' and treated a ready-to-eat smoked product as raw fish that must be heated. One rule for every recipe: an
ingredient whose name (훈제·통조림·캔·익힌·삶은…) or amount ("1/2캔") says it is already cooked or processed is not raw
meat/fish. Raw fish and blanched food keep every check. No API call here."""
from copy import deepcopy

from agent.planning.autogen import raw_risk_name, ready_to_eat, risk_rule
from agent.planning.graph import run_planning
from agent.planning.recovery import _risk_terms_from_steps
from agent.planning.safety_check import risk_names
from agent.tests.test_autogen import Provider, request, runtime


def smoked_salmon_sandwich(fish='훈제연어', amount='6쪽'):
    # Shaped like the deployed MF-398-v2 source (5 steps, no heating of the fish); written for this test.
    return {'recipe_id': 'unit-source', 'dish_id': 'unit-dish', 'version': 1, 'title': '연어오픈샌드위치',
            'base_servings': None, 'verification': 'imported', 'source': {'kind': 'unit_test_not_real_recipe'},
            'ingredients': [{'key': 'bread', 'name': '바게트', 'amount_text': '6쪽'},
                            {'key': 'fish', 'name': fish, 'amount_text': amount},
                            {'key': 'lettuce', 'name': '상추', 'amount_text': '6장'},
                            {'key': 'mustard', 'name': '머스터드', 'amount_text': '약간'}],
            'steps': [{'instruction': f'냉동된 {fish}를 자연해동 시킨다.'},
                      {'instruction': '바게트빵 위에 머스터드를 살짝 바른다.'},
                      {'instruction': f'상추를 깔고 {fish}를 보기 좋게 올려 접시에 담는다.'}]}


def sandwich_proposal():
    def task(key, step, action, instruction, keys, tools, parents):
        return {'local_id': key, 'source_step': step, 'action': action, 'instruction': instruction,
                'ingredient_keys': keys, 'tools': tools, 'depends_on': parents,
                'estimated_min_sec': None, 'estimated_max_sec': None,
                'completion_condition': '원문에서 요구한 상태', 'completion_quote': None}
    return {'recipe_id': 'unit-source', 'recipe_version': 1, 'extra_ingredients': [],
            'tasks': [task('thaw', 1, 'WAIT', '냉동된 연어를 자연해동하세요.', ['fish'], ['접시'], []),
                      task('spread', 2, 'PREP', '바게트빵 위에 머스터드를 살짝 바르세요.', ['bread', 'mustard'], ['버터나이프'], []),
                      task('serve', 3, 'SERVE', '상추를 깔고 연어를 올려 접시에 담으세요.', ['lettuce', 'fish'], ['접시'],
                           ['thaw', 'spread'])]}


class Repository:
    data_mode = 'live'

    def __init__(self, raw):
        self.raw = raw

    def get_original(self, rid):
        return deepcopy(self.raw) if rid == 'unit-source' else None

    def get_curated(self, rid):
        raise AssertionError('automatic mode must not require curated data')


def plan_for(raw):
    plan, _ = run_planning(request(), repository=Repository(raw), runtime=runtime(Provider([sandwich_proposal()])))
    return plan


def test_ready_to_eat_products_are_not_raw_meat_or_fish():
    for name, amount in [('훈제연어', ''), ('훈제 연어', ''), ('참치캔', ''), ('캔 참치', ''), ('참치', '1/2캔'),
                         ('참치 통조림', ''), ('훈제오리', ''), ('삶은 새우', ''), ('자숙 새우', '')]:
        assert ready_to_eat(name, amount), name
        assert not raw_risk_name(name, amount), name
        assert risk_rule({'ingredients': [{'name': name, 'amount_text': amount}]}) is None, name
    assert risk_names({'ingredients': [{'name': '훈제연어'}, {'name': '참치', 'amount_text': '1캔'}]}) == []


def test_raw_and_blanched_meat_or_fish_keep_the_heating_rule():
    for name, amount in [('연어', ''), ('생연어', ''), ('훈제용 연어', ''), ('구이용 삼치', ''), ('연어', '200g'), ('데친 새우', ''), ('닭가슴살', ''), ('참치', '100g')]:
        assert raw_risk_name(name, amount), name
        assert risk_rule({'ingredients': [{'name': name, 'amount_text': amount}]}) is not None, name
    # A smoked product next to raw meat still needs the raw meat cooked.
    mixed = {'ingredients': [{'name': '훈제연어'}, {'name': '닭가슴살'}]}
    assert risk_rule(mixed)[0] == 'meat' and risk_names(mixed) == ['닭가슴살']
    assert risk_rule({'ingredients': [{'name': '굴소스'}]}) is None


def test_step_only_mention_of_a_smoked_product_is_not_raw_fish():
    raw = {'ingredients': [{'name': '바게트'}], 'steps': [{'instruction': '훈제 연어를 올린다.'}, {'instruction': '연어를 굽는다.'}]}
    found = _risk_terms_from_steps(raw, [])
    assert [(x.name, x.step) for x in found] == [('연어', 2)]
    assert _risk_terms_from_steps({'ingredients': [], 'steps': [{'instruction': '훈제 연어를 올린다.'}]}, []) == []


def test_smoked_salmon_sandwich_plan_is_ready_without_heating_or_appliances():
    plan = plan_for(smoked_salmon_sandwich())
    codes = {i.code for i in plan.validation_issues}
    assert plan.plan_status == 'READY', codes
    assert not codes & {'RAW_FOOD_WITHOUT_HEAT', 'SAFETY_CONFIRMATION_MISSING'}
    assert plan.appliance_settings == []
    assert not any(t.task_id.endswith(':safety-core-temperature') for t in plan.cooking_tasks)


def test_raw_salmon_without_heating_is_still_blocked():
    plan = plan_for(smoked_salmon_sandwich(fish='연어', amount='200g'))
    codes = {i.code for i in plan.validation_issues}
    assert plan.plan_status == 'BLOCKED' and 'RAW_FOOD_WITHOUT_HEAT' in codes

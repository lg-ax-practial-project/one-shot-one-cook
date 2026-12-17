"""F07: a cut length (3cm) or a washing step in the source must survive the model's rewrite.

Steps and model outputs mirror the 채소수프 (MF-144-v2) live run where "물에 씻어 건진다",
"씻은 후" and "3cm 길이로" were dropped. No API calls."""
from copy import deepcopy

from agent.planning.autogen import proposal_errors
from agent.planning.autogen_models import RecipeProposal
from agent.planning.graph import run_planning
from agent.planning.recovery import code_fix, source_details
from agent.planning.runtime import BudgetLimits, RequestRuntime

STEPS = ['감자, 당근은 껍질을 벗겨서 큼직하게 썰어 모서리를 다듬은 뒤 물에 씻어 건진다.',
         '양파는 껍질을 벗겨서 씻은 후 반 잘라 큼직하게 썬다.',
         '샐러리는 섬유질을 벗기고 3cm 길이로 어슷하게 썬다.',
         '냄비에 버터를 두르고 감자, 당근, 양파, 샐러리를 볶는다.']


def original():
    return {'recipe_id': 'soup', 'dish_id': 'soup-dish', 'version': 1, 'title': '채소수프', 'base_servings': 2,
            'verification': 'imported', 'source': {'kind': 'unit_test_not_real_recipe'},
            'ingredients': [{'key': 'potato', 'name': '감자', 'amount_text': '2개'},
                            {'key': 'carrot', 'name': '당근', 'amount_text': '1개'},
                            {'key': 'onion', 'name': '양파', 'amount_text': '1개'},
                            {'key': 'celery', 'name': '샐러리', 'amount_text': '2대'},
                            {'key': 'butter', 'name': '버터', 'amount_text': '2큰술'}],
            'steps': [{'instruction': s} for s in STEPS]}


def task(key, step, action, text, keys, tools, parents=()):
    return {'local_id': key, 'source_step': step, 'action': action, 'instruction': text, 'ingredient_keys': keys,
            'tools': tools, 'depends_on': list(parents), 'estimated_min_sec': None, 'estimated_max_sec': None,
            'completion_condition': '원문에서 요구한 상태', 'completion_quote': None}


def dropped():
    return {'recipe_id': 'soup', 'recipe_version': 1, 'extra_ingredients': [], 'tasks': [
        task('t1', 1, 'PREP', '감자와 당근의 껍질을 벗겨 큼직하게 썰고 모서리를 다듬으세요.', ['potato', 'carrot'], ['칼', '도마']),
        task('t2', 2, 'PREP', '양파 껍질을 벗기고 반 잘라 큼직하게 써세요.', ['onion'], ['칼', '도마']),
        task('t3', 3, 'PREP', '샐러리 섬유질을 벗기고 어슷하게 써세요.', ['celery'], ['칼', '도마']),
        task('t4', 4, 'COOK', '냄비에 버터를 두르고 채소를 볶으세요.', ['butter', 'potato', 'carrot', 'onion', 'celery'],
             ['냄비'], ['t1', 't2', 't3'])]}


def test_source_details_are_found_per_sentence():
    assert source_details(STEPS[2]) == [('CUT_LENGTH', '3cm', STEPS[2].rstrip('.'))]
    assert [k for k, *_ in source_details(STEPS[0])] == ['WASH']
    assert source_details(STEPS[3]) == []


def test_dropped_wash_and_cut_length_are_quoted_back_on_the_citing_task():
    fixed, fixes = code_fix(RecipeProposal.model_validate(dropped()), original())
    text = {t.local_id: t.instruction for t in fixed.tasks}
    assert text['t1'].endswith('(원문 확인: 감자, 당근은 껍질을 벗겨서 큼직하게 썰어 모서리를 다듬은 뒤 물에 씻어 건진다)')
    assert '씻은 후' in text['t2']
    assert '3cm 길이로' in text['t3']
    assert text['t4'] == dropped()['tasks'][3]['instruction']
    assert sorted((f['task'], f['detail']) for f in fixes if f['code'] == 'SOURCE_DETAIL_DROPPED') == [
        ('t1', 'WASH'), ('t2', 'WASH'), ('t3', 'CUT_LENGTH')]
    assert proposal_errors(fixed, original()) == []


def test_kept_details_are_left_alone():
    kept = dropped()
    kept['tasks'][0]['instruction'] = '감자와 당근을 큼직하게 썰어 물에 씻어 건지세요.'
    kept['tasks'][1]['instruction'] = '양파 껍질을 벗겨 씻은 뒤 반 잘라 써세요.'
    kept['tasks'][2]['instruction'] = '샐러리 섬유질을 벗기고 3 cm 길이로 어슷하게 써세요.'
    fixed, fixes = code_fix(RecipeProposal.model_validate(kept), original())
    assert [t.instruction for t in fixed.tasks] == [t['instruction'] for t in kept['tasks']]
    assert not [f for f in fixes if f['code'] == 'SOURCE_DETAIL_DROPPED']


def test_amounts_in_a_quoted_clause_stay_code_owned():
    raw = original()
    raw['steps'][2]['instruction'] = '샐러리 2대는 3cm 길이로 썬다.'
    fixed, _ = code_fix(RecipeProposal.model_validate(dropped()), raw)
    t3 = next(t for t in fixed.tasks if t.local_id == 't3')
    assert '(원문 수치 참고)대' in t3.instruction and '3cm' in t3.instruction and '2대' not in t3.instruction
    assert proposal_errors(fixed, raw) == []


def test_live_plan_keeps_the_restored_details_without_another_llm_call():
    class Provider:
        model = 'unit-test-no-api'
        calls = 0

        def ready(self):
            pass

        def structured(self, system, data, schema, timeout):
            Provider.calls += 1
            return {'recipes': [deepcopy(dropped())]}, {}

    class Repository:
        data_mode = 'live'

        def get_original(self, rid):
            return original()

        def get_curated(self, rid):
            raise AssertionError

    request = {'recipe_ids': ['soup'], 'servings': 2, 'preferences': {}, 'appliance_ids': [],
               'auto_generate': True, 'base_servings': {'soup': 2}}
    plan, _ = run_planning(request, repository=Repository(),
                           runtime=RequestRuntime(llm=Provider(), limits=BudgetLimits(recipe_calls=2)))
    assert plan.plan_status == 'READY', plan.validation_issues
    assert Provider.calls == 1
    text = ' '.join(t.instruction for t in plan.cooking_tasks)
    assert '물에 씻어 건진다' in text and '3cm 길이로' in text and '씻은 후' in text

"""Multi-menu parallel cooking (PR-4): no API calls, fake LLM proposals only."""
from copy import deepcopy

from agent.planning.graph import run_planning
from agent.planning.parallel import ATTENTION, BURNER, HANDS, burner_capacity
from agent.planning.runtime import BudgetLimits, RequestRuntime
from agent.recognition.menu_plan import SelectedSourcesRepository


def source(rid, steps, ingredients):
    return {'recipe_id': rid, 'dish_id': rid + '-dish', 'version': 1, 'title': rid, 'base_servings': None,
            'verification': 'imported', 'source': {'kind': 'unit_test_not_real_recipe'},
            'ingredients': ingredients, 'steps': [{'instruction': s} for s in steps]}


STEW = source('stew', ['쇠고기와 감자를 썬다.', '냄비에 물을 붓고 끓인다.', '그릇에 담는다.'],
              [{'key': 'beef', 'name': '쇠고기', 'amount_text': '200g'}, {'key': 'potato', 'name': '감자', 'amount_text': '2개'}])
STIR = source('stir', ['돼지고기와 양파를 썬다.', '팬에 볶는다.', '접시에 담는다.'],
              [{'key': 'pork', 'name': '돼지고기', 'amount_text': '200g'}, {'key': 'onion', 'name': '양파', 'amount_text': '1개'}])


def task(key, step, action, text, keys, tools, parents):
    return {'local_id': key, 'source_step': step, 'action': action, 'instruction': text, 'ingredient_keys': keys,
            'tools': tools, 'depends_on': parents, 'estimated_min_sec': None, 'estimated_max_sec': None,
            'completion_condition': '원문에서 요구한 상태', 'completion_quote': None}


def proposals():
    stew = {'recipe_id': 'stew', 'recipe_version': 1, 'extra_ingredients': [], 'tasks': [
        task('prep', 1, 'PREP', '쇠고기와 감자를 썰어 별도 용기에 담으세요.', ['beef', 'potato'], ['칼', '도마'], []),
        task('cook', 2, 'COOK', '냄비에 재료와 물을 넣고 끓이세요.', ['beef', 'potato'], ['냄비'], ['prep']),
        task('serve', 3, 'SERVE', '그릇에 담으세요.', ['beef', 'potato'], ['그릇'], ['cook'])]}
    stir = {'recipe_id': 'stir', 'recipe_version': 1, 'extra_ingredients': [], 'tasks': [
        task('prep', 1, 'PREP', '돼지고기와 양파를 썰어 별도 용기에 담으세요.', ['pork', 'onion'], ['칼', '도마'], []),
        task('cook', 2, 'COOK', '팬에 재료를 넣고 볶으세요.', ['pork', 'onion'], ['팬', '주걱'], ['prep']),
        task('serve', 3, 'SERVE', '접시에 담으세요.', ['pork', 'onion'], ['접시'], ['cook'])]}
    return {'stew': stew, 'stir': stir}


class Provider:
    model = 'unit-test-no-api'

    def __init__(self):
        self.calls = 0

    def ready(self):
        pass

    def structured(self, system, data, schema, timeout):
        self.calls += 1
        rid = next(r for r in proposals() if f'"{r}"' in str(data) or f"'{r}'" in str(data))
        return {'recipes': [deepcopy(proposals()[rid])]}, {}


class Repository:
    data_mode = 'live'

    def get_original(self, rid):
        return deepcopy({'stew': STEW, 'stir': STIR}.get(rid))

    def get_curated(self, rid):
        raise AssertionError('automatic mode must not require curated data')


def plan(**changes):
    provider = Provider()
    request = {'recipe_ids': ['stew', 'stir'], 'servings': 2, 'preferences': {}, 'appliance_ids': [],
               'auto_generate': True, 'base_servings': {'stew': 2, 'stir': 2}, **changes}
    result, _ = run_planning(request, repository=Repository(),
                             runtime=RequestRuntime(llm=provider, limits=BudgetLimits(recipe_calls=2)))
    return result, provider


def stage_of(result):
    return {tid: i for i, stage in enumerate(result.stages) for tid in stage.task_ids}


def by_id(result):
    return {t.task_id: t for t in result.cooking_tasks}


def test_two_menus_merge_into_one_ready_plan_with_one_call_per_menu():
    result, provider = plan()
    assert result.plan_status == 'READY', result.validation_issues
    assert provider.calls == 2
    assert {t.recipe_id for t in result.cooking_tasks} == {'stew', 'stir'}
    parallel = result.recipe_analysis[0]['parallel_cooking']
    assert parallel['schema_version'] == 'parallel-cooking/v1'
    assert parallel['policy']['reschedule_during_cooking'] is False and parallel['policy']['times_invented'] is False


def test_simmer_needs_attention_only_and_hands_on_tasks_never_overlap():
    result, _ = plan()
    tasks = by_id(result)
    simmer = tasks['stew:cook']
    assert simmer.required_resources.get(ATTENTION) == 1 and HANDS not in simmer.required_resources
    assert tasks['stir:cook'].required_resources.get(HANDS) == 1
    for stage in result.stages:
        assert sum(tasks[t].required_resources.get(HANDS, 0) for t in stage.task_ids) <= 1
    assert any('stew:cook' in s.task_ids and len(s.task_ids) > 1 for s in result.stages)


def test_shared_knife_never_cuts_another_menus_clean_food_after_raw_meat():
    # Final hygiene simplification: there is no wash task; the other menu's clean cutting goes before the raw meat.
    stir = proposals()['stir']
    stir['tasks'][0] = task('prep', 1, 'PREP', '돼지고기를 썰어 별도 용기에 담으세요.', ['pork'], ['칼', '도마'], ['veg'])
    stir['tasks'].insert(0, task('veg', 1, 'PREP', '양파를 썰어 주세요.', ['onion'], ['칼', '도마'], []))
    original = Provider.structured

    def structured(self, system, data, schema, timeout):
        out, meta = original(self, system, data, schema, timeout)
        if out['recipes'][0]['recipe_id'] == 'stir':
            out['recipes'][0] = deepcopy(stir)
        return out, meta
    Provider.structured = structured
    try:
        result, _ = plan()
    finally:
        Provider.structured = original
    assert result.plan_status == 'READY', result.validation_issues
    tasks = by_id(result)
    assert not any(t.split(':')[1].startswith(('wash-', 'handwash-', 'hygiene-')) for t in tasks)
    stage = stage_of(result)
    raw = [t for t in tasks if t.endswith(':prep')]
    assert stage['stir:veg'] < min(stage[t] for t in raw)
    knives = [t for t in result.required_tools if t.resource_id == 'tool:knife']
    assert knives and all(k.cleaning_required and k.cleaning_instruction for k in knives)


def test_cookware_is_held_until_safety_check_and_gate_follows_heating():
    result, _ = plan()
    holding = result.recipe_analysis[0]['parallel_cooking']['cookware_holding']
    assert holding['tool:pot'][0]['from'] == 'stew:cook'
    assert holding['tool:pot'][0]['to'] == 'stew:safety-core-temperature'
    tasks = by_id(result)
    assert tasks['stew:safety-core-temperature'].required_resources.get('tool:pot') == 1
    stage = stage_of(result)
    assert stage['stew:safety-core-temperature'] == stage['stew:cook'] + 1
    for rid in ('stew', 'stir'):
        gate = f'{rid}:safety-core-temperature'
        assert stage[f'{rid}:cook'] < stage[gate] < stage[f'{rid}:serve']


def test_burner_capacity_is_conservative_unless_confirmed_or_official():
    assert burner_capacity([], {}) == (1, 'UNKNOWN_CONSERVATIVE')
    assert burner_capacity([], {BURNER: 2}) == (2, 'USER_CONFIRMED')
    count, origin = burner_capacity(['catalog:BEF3WWQT'], {})
    assert count == 3 and origin.startswith('OFFICIAL_MODEL_GUIDE:')
    result, _ = plan(appliance_ids=['catalog:BEF3WWQT'])
    parallel = result.recipe_analysis[0]['parallel_cooking']
    assert parallel['capacities'][BURNER] == 3
    guidance = result.recipe_analysis[0]['appliance_guidance']['tasks']
    assert 'stir:cook' in guidance


def test_single_recipe_plan_does_not_use_parallel_path():
    from agent.tests.test_autogen import Repository as One, request, runtime
    result, _ = run_planning(request(), repository=One(), runtime=runtime())
    assert result.plan_status == 'READY'
    assert 'parallel_cooking' not in result.recipe_analysis[0]
    assert all(HANDS not in t.required_resources for t in result.cooking_tasks)


def test_selected_sources_repository_routes_each_recipe():
    class Fixed:
        def __init__(self, data):
            self.data = data

        def get_original(self, rid):
            return self.data

        def get_curated(self, rid):
            return None
    routed = SelectedSourcesRepository({'a': Fixed({'recipe_id': 'a'}), 'b': Fixed({'recipe_id': 'b'})})
    assert routed.get_original('a')['recipe_id'] == 'a' and routed.get_original('b')['recipe_id'] == 'b'


def test_rest_time_is_split_only_when_the_source_gives_it_next_to_a_rest_verb():
    from agent.planning.autogen import rest_time
    assert rest_time('간장을 넣고 조물조물 약 30분 밑간해둡니다', '섞어 30분간 밑간해둡니다', 'OTHER')['max_sec'] == 1800
    assert rest_time('찬물에 담가 핏물을 뺀다', '찬물에 담가 핏물을 뺀다', 'PREP') is None
    assert rest_time('30분 재운 뒤 굽는다', '재운다', 'OTHER') is None
    assert rest_time('양념에 30분 재운다', '양념을 버무린다', 'OTHER') is None
    assert rest_time('양념에 30분 재운다', '양념에 재운다', 'COOK') is None


def test_marinating_becomes_passive_and_overlaps_the_other_menu():
    marinated = source('stir', ['돼지고기와 양파를 썬다.', '돼지고기에 간장을 넣고 30분 재운다.', '팬에 볶는다.', '접시에 담는다.'],
                       [{'key': 'pork', 'name': '돼지고기', 'amount_text': '200g'}, {'key': 'onion', 'name': '양파', 'amount_text': '1개'},
                        {'key': 'soy', 'name': '간장', 'amount_text': '1큰술'}])
    stir = deepcopy(proposals()['stir'])
    stir['tasks'] = [stir['tasks'][0],
                     task('marinate', 2, 'OTHER', '돼지고기에 간장을 넣고 버무려 30분 재우세요.', ['pork', 'soy'], ['볼'], ['prep']),
                     {**stir['tasks'][1], 'source_step': 3, 'depends_on': ['marinate']}, {**stir['tasks'][2], 'source_step': 4}]

    class Marinated(Provider):
        def structured(self, system, data, schema, timeout):
            self.calls += 1
            return {'recipes': [deepcopy(stir if '"stir"' in str(data) or "'stir'" in str(data) else proposals()['stew'])]}, {}

    class Repo(Repository):
        def get_original(self, rid):
            return deepcopy(marinated) if rid == 'stir' else super().get_original(rid)
    request = {'recipe_ids': ['stir', 'stew'], 'servings': 2, 'preferences': {}, 'appliance_ids': [],
               'auto_generate': True, 'base_servings': {'stew': 2, 'stir': 2}}
    result, _ = run_planning(request, repository=Repo(),
                             runtime=RequestRuntime(llm=Marinated(), limits=BudgetLimits(recipe_calls=2)))
    assert result.plan_status == 'READY', result.validation_issues
    tasks = by_id(result)
    rest = tasks['stir:marinate-rest']
    assert rest.task_type == 'PASSIVE' and rest.duration_sec == 1800 and not rest.required_resources.get(HANDS)
    assert tasks['stir:marinate'].duration_sec is None
    assert 'stir:marinate-rest' in tasks['stir:cook'].depends_on or any(
        'stir:marinate-rest' in tasks[d].depends_on for d in tasks['stir:cook'].depends_on)
    stage = next(s for s in result.stages if 'stir:marinate-rest' in s.task_ids)
    assert any(tasks[t].recipe_id == 'stew' for t in stage.task_ids)
    analysis = result.recipe_analysis[0]['tasks']['stir:marinate-rest']
    assert analysis['time']['origin'] == 'SOURCE' and analysis['time']['quote'] == '30분 재운'


def test_hygiene_violation_puts_the_other_menus_clean_cut_before_the_raw_cut():
    from types import SimpleNamespace as N
    from agent.planning.parallel import hygiene_violations
    raw = N(task_id='a:prep', recipe_id='a', required_resources={'tool:knife': 1})
    clean = N(task_id='b:veg', recipe_id='b', required_resources={'tool:knife': 1})
    noted = N(task_id='b:garnish', recipe_id='b', required_resources={'tool:knife': 1})
    stages = [N(task_ids=['a:prep']), N(task_ids=['b:veg']), N(task_ids=['b:garnish'])]
    details = {'b:garnish': {'hygiene': {'reason': 'RAW_CUT_TOOL_REUSE'}}}
    assert hygiene_violations([raw, clean, noted], stages, ['a:prep'], details) == [('a:prep', 'b:veg')]
    stages = [N(task_ids=['b:veg']), N(task_ids=['a:prep']), N(task_ids=['b:garnish'])]
    assert hygiene_violations([raw, clean, noted], stages, ['a:prep'], details) == []

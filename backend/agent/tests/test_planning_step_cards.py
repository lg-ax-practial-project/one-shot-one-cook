"""G2 step cards (planning-step-card/v1): title and per-step ingredients. Fake LLM, no DB, no API call."""
from copy import deepcopy

import pytest

from agent.cooking.validator import fingerprint
from agent.entrypoints import start_cooking_session
from agent.planning.cards import source_amount, valid_title
from agent.planning.graph import run_planning
from agent.planning.schemas import CookingTask, DetailedPlanningOutput
from agent.tests.test_autogen import Provider, request, runtime
from agent.tests.test_planning_thermometer import Repo

RID = 'unit-veg'


def veg():
    return {'recipe_id': RID, 'dish_id': 'unit-dish', 'version': 1, 'title': '감자볶음', 'base_servings': None,
            'verification': 'imported', 'source': {'kind': 'unit_test_not_real_recipe'},
            'ingredients': [{'key': 'potato', 'name': '감자', 'amount_text': '2개'},
                            {'key': 'salt', 'name': '소금', 'amount_text': '1큰술'},
                            {'key': 'oil', 'name': '식용유', 'amount_text': '원문에 분량 명시 없음'},
                            {'key': 'pepper', 'name': '후추', 'amount_text': '약간'}],
            'steps': [{'instruction': '감자를 채 썬다.'},
                      {'instruction': '팬에 식용유를 두르고 감자와 소금 1/2큰술을 넣어 볶는다.'},
                      {'instruction': '소금 1/2큰술과 후추로 간을 하고 그릇에 담는다.'}]}


def veg_proposal(titles=('감자 채 썰기', '감자 볶기', '간하고 담기')):
    def task(key, step, action, text, keys, tools, parents, title):
        return {'local_id': key, 'source_step': step, 'action': action, 'instruction': text, 'ingredient_keys': keys,
                'tools': tools, 'depends_on': parents, 'estimated_min_sec': None, 'estimated_max_sec': None,
                'completion_condition': '원문에서 요구한 상태', 'completion_quote': None, 'title': title}
    return {'recipe_id': RID, 'recipe_version': 1, 'extra_ingredients': [], 'tasks': [
        task('prep', 1, 'PREP', '감자를 채 썰어 별도 용기에 담으세요.', ['potato'], ['칼', '도마'], [], titles[0]),
        task('cook', 2, 'COOK', '팬에 식용유를 두르고 감자와 소금을 넣어 볶으세요.', ['oil', 'potato', 'salt'], ['팬'], ['prep'], titles[1]),
        task('serve', 3, 'SERVE', '소금과 후추로 간을 하고 그릇에 담으세요.', ['salt', 'pepper'], ['그릇'], ['cook'], titles[2])]}


def plan_for(titles=('감자 채 썰기', '감자 볶기', '간하고 담기'), base=4, servings=2):
    req = request(recipe_ids=[RID], servings=servings, base_servings=({RID: base} if base else {}))
    plan, trace = run_planning(req, repository=Repo(veg()), runtime=runtime(Provider([veg_proposal(titles)])))
    return plan, trace


def cards(plan):
    return {t.task_id.split(':', 1)[1]: (t.title, [(i.name, i.amount_text) for i in t.ingredients]) for t in plan.cooking_tasks}


def output(plan, trace):
    return DetailedPlanningOutput(plan=plan, plan_status=plan.plan_status, task_drafts=[], execution_trace=trace).model_dump(mode='json')


def test_normal_titles_split_reuse_qualitative_and_missing_amounts():
    plan, _ = plan_for()
    assert plan.plan_status == 'READY'
    got = cards(plan)
    assert got['prep'] == ('감자 채 썰기', [('감자', '1개')])                       # 2개 x (2/4 servings)
    assert got['cook'] == ('감자 볶기', [('식용유', None), ('감자', None), ('소금', '¼큰술')])  # no amount / reuse / split
    assert got['serve'] == ('간하고 담기', [('소금', '¼큰술'), ('후추', '약간')])        # split again / source wording
    assert got['prepare-tools'] == ('조리 도구 준비', [])                           # code task: no ingredient
    cook = next(t for t in plan.cooking_tasks if t.task_id.endswith(':cook'))
    # STEP 5-B B08: an ingredient without a source amount is listed once in the recipe notice, not on each step
    assert cook.instruction.endswith('사용량: 소금 ¼큰술')                          # instruction lists the same amounts
    assert cook.label == 'COOK'                                                      # label unchanged, never a title


def test_titles_failing_the_check_are_replaced_by_code_titles_without_changing_readiness():
    good, _ = plan_for()
    bad, _ = plan_for(titles=('감자 데치기', '감자 2개 볶기', None))   # added action, a number, none proposed
    got = cards(bad)
    # STEP 5-B B01: a rejected or missing title becomes a code-built action title (never a cut instruction).
    for key in ('prep', 'cook', 'serve'):
        assert got[key][0] and not any(ch.isdigit() for ch in got[key][0]) and '사용량' not in got[key][0]
    assert got['prep'][0] != '감자 데치기' and got['cook'][0] != '감자 2개 볶기'
    assert bad.plan_status == good.plan_status == 'READY'
    assert [t.instruction for t in bad.cooking_tasks] == [t.instruction for t in good.cooking_tasks]
    assert [t.task_id for t in bad.cooking_tasks] == [t.task_id for t in good.cooking_tasks]


def test_keep_original_amounts_without_base_servings():
    plan, _ = plan_for(base=None, servings=2)
    got = cards(plan)
    assert got['prep'][1] == [('감자', '2개')] and dict(got['serve'][1])['소금'] == '½큰술'


def test_new_output_always_has_the_card_keys():
    plan, trace = plan_for()
    for task in output(plan, trace)['plan']['cooking_tasks']:
        assert 'title' in task and isinstance(task['ingredients'], list)
        assert all(set(i) == {'name', 'amount_text'} for i in task['ingredients'])


def test_old_plan_without_card_keys_keeps_its_cooking_fingerprint():
    plan, trace = plan_for()
    new = output(plan, trace)
    old = deepcopy(new)
    for task in old['plan']['cooking_tasks']:
        task.pop('title'); task.pop('ingredients')
    reread = DetailedPlanningOutput.model_validate(old)
    assert all(t.title is None and t.ingredients == [] for t in reread.plan.cooking_tasks)  # read as null / []
    assert fingerprint(reread.plan) == fingerprint(old['plan'])                          # in-progress sessions survive
    assert fingerprint(DetailedPlanningOutput.model_validate(new).plan) == fingerprint(new['plan'])


def test_existing_cooking_receives_the_new_fields_and_starts():
    plan, trace = plan_for()
    case = {'session_id': 's', 'plan_id': 'p', 'plan_version': 1, 'plan': output(plan, trace),
            'context': {'data_origin': 'LIVE', 'capacities': {}, 'task_source_refs': {}}}
    response = start_cooking_session(case)
    assert response['event_result']['code'] == 'SESSION_STARTED'
    assert [t['task_id'] for t in response['proposed_state']['tasks']] == [t.task_id for t in plan.cooking_tasks]


def test_card_basis_is_recorded_for_review():
    plan, _ = plan_for()
    analysis = next(x for x in plan.recipe_analysis if x.get('kind') == 'autogenerated-plan/v1')
    basis = analysis['tasks'][f'{RID}:cook']['card']['ingredient_basis']
    assert [b['basis'] for b in basis] == ['NO_SOURCE_AMOUNT', 'REUSED', 'SOURCE_STEP']


def test_curated_cards_follow_quantity_templates(live_recipe, request_data, memory_repository):
    raw = deepcopy(live_recipe)
    raw['planning']['tasks'][0]['title'] = '테스트 재료 준비'
    rid = raw['recipe_id']
    plan, _ = run_planning({**request_data, 'recipe_ids': [rid]}, repository=memory_repository({rid: raw}))
    assert plan.plan_status == 'READY'
    got = cards(plan)
    assert got['prep'] == ('테스트 재료 준비', [('테스트 재료', '200g'), ('테스트 고정 물', '200mL'), ('테스트 정성 재료', '적당량')])
    assert got['wait'] == (None, [])
    prep = next(t for t in plan.cooking_tasks if t.task_id.endswith(':prep'))
    assert '200g' in prep.instruction and '200mL' in prep.instruction   # card amounts = rendered instruction amounts


@pytest.mark.parametrize('title,ok', [('양파 썰기', True), ('양파 볶기', False), ('양파 1개 썰기', False),
                                      ('속까지 익히기', False), ('안전 확인', False), ('', False), (None, False),
                                      ('아주 긴 제목' * 6, False)])
def test_title_check(title, ok):
    assert (valid_title(title, '양파를 먹기 좋게 썰어 주세요.', '양파를 썬다.') is not None) is ok


@pytest.mark.parametrize('name,source,expected', [('소금', '소금 1/2큰술을 넣는다', '1/2큰술'), ('소금', '소금을 약간 넣는다', '약간'),
                                                  ('감자', '감자와 소금을 넣는다', None), ('간장', '진간장 2큰술', '2큰술'),
                                                  ('설탕', '설탕, 소금 약간', None)])
def test_source_amount(name, source, expected):
    assert source_amount(name, source) == expected


def test_card_model_contract():
    task = CookingTask.model_validate({'task_id': 'r:t', 'seq': 1, 'label': 'PREP', 'instruction': '썰기'})
    assert task.title is None and task.ingredients == [] and 'title' not in task.model_dump()
    with pytest.raises(ValueError):
        CookingTask.model_validate({'task_id': 'r:t', 'seq': 1, 'label': 'PREP', 'instruction': '썰기',
                                    'ingredients': [{'name': '양파'}]})   # amount_text key is required (null allowed)


def test_list_total_is_not_shown_where_the_source_later_splits_the_ingredient():
    # TASK 4 (2026-12-12): salt first appears without an amount, then the source adds "소금 1/2큰술".
    # Showing the 1큰술 list total first would overlap the later split amount, so the unquoted step shows null.
    raw = veg()
    raw['steps'] = [{'instruction': '감자를 채 썬다.'},
                    {'instruction': '팬에 식용유를 두르고 감자와 소금을 넣어 볶는다.'},
                    {'instruction': '소금 1/2큰술과 후추로 간을 하고 그릇에 담는다.'}]
    req = request(recipe_ids=[RID], servings=2, base_servings={RID: 4})
    plan, _ = run_planning(req, repository=Repo(raw), runtime=runtime(Provider([veg_proposal()])))
    assert plan.plan_status == 'READY'
    got = cards(plan)
    assert got['cook'][1] == [('식용유', None), ('감자', None), ('소금', None)]   # split elsewhere: no list total
    assert got['serve'][1] == [('소금', '¼큰술'), ('후추', '약간')]                # the source split amount, scaled
    cook = next(t for t in plan.cooking_tasks if t.task_id.endswith(':cook'))
    # STEP 5-B B08: nothing on this step has its own amount, so there is no amount suffix to repeat the total
    assert '사용량' not in cook.instruction


# F06: positions and parts of an ingredient are never the title's food; the step's final 넣기 names what is added.
@pytest.mark.parametrize('instruction,names,expected', [
    ('양파는 껍질을 벗기고 가운데를 잘라 낸다.', ['양파'], '양파 손질하기'),
    ('양파의 밑동을 잘라 낸다.', ['양파'], '양파 자르기'),
    ('양파는 가운데를 썬다', [], '양파 썰기'),
    ('양배추의 심지를 도려낸다.', ['양배추'], '양배추 손질하기'),
    ('파프리카의 꼭지와 씨를 제거한다.', ['파프리카'], '파프리카 손질하기'),
    ('셀러리는 양 끝을 잘라 3cm 길이로 썬다.', ['셀러리'], '셀러리 손질하기'),
    ('냄비에 물을 붓고 카레와 고춧가루를 넣는다.', ['카레', '고춧가루'], '카레·고춧가루 넣기'),
    ('냄비에 물을 붓고 끓인다.', ['물'], '물 끓이기'),
])
def test_rule_title_names_the_food_not_its_part(instruction, names, expected):
    from agent.planning.cards import rule_title
    known = ['양파', '감자', '당근', '셀러리', '양배추', '파프리카', '카레', '고춧가루']
    assert rule_title('PREP', instruction, names, known=known) == expected


def test_grounded_title_must_name_this_tasks_food():
    from agent.planning.cards import title_fits_task
    recipe = ['양파', '당근', '감자']
    # the source step names both, the task cuts only the carrot
    assert not title_fits_task('양파 썰기', '당근을 3cm 길이로 썬다.', ['당근'], recipe)
    assert title_fits_task('당근 썰기', '당근을 3cm 길이로 썬다.', ['당근'], recipe)
    assert not title_fits_task('가운데 자르기', '양파는 가운데를 자른다.', ['양파'], recipe)


def test_f06_live_titles_with_conjugated_verbs_are_kept():
    """채소수프 MF-144-v2 and 닭고기카레튀김 MF-233-v2 live runs: correct model titles were replaced by
    「섬유질 손질하기」 and 「간 맞추기」 because 썰기/뜨기 appear only conjugated (썬다, 포를 뜬)."""
    from agent.planning.cards import rule_title, title_fits_task, valid_title
    src = '샐러리는 섬유질을 벗기고 3cm 길이로 어슷하게 썬다.'
    text = '샐러리의 섬유질을 벗기고 어슷하게 써세요.'
    assert valid_title('샐러리 썰기', text, src) == '샐러리 썰기'
    assert title_fits_task('샐러리 썰기', text, ['샐러리'], ['샐러리', '감자'])
    assert '섬유질' not in rule_title('PREP', text, ['샐러리'], source=src, dish='채소수프', known=['샐러리'])
    src = '닭고기는 부드러운 안심 부위를 선택하여 얇게 포를 뜬 다음 소금, 후춧가루 뿌려 밑간을 한다.'
    text = '닭고기 안심을 선택해 얇게 포를 뜬다.'
    assert valid_title('닭고기 포 뜨기', text, src) == '닭고기 포 뜨기'
    assert rule_title('PREP', text, ['닭'], source=src, dish='닭고기카레튀김', known=['닭', '소금']) != '간 맞추기'
    # a verb the texts do not contain is still rejected
    assert valid_title('샐러리 튀기기', text, src) is None

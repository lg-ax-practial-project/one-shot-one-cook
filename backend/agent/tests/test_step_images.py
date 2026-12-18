"""Step card example pictures (step-images/v1): fixed lookup after Planning, never part of the plan."""
import json
from copy import deepcopy

import pytest

from agent.step_images import image_for_task, local_file, step_images
from agent.step_images.actions import classify, task_action
from agent.step_images.match import ASSET_DIR, catalog, ingredient_key


def task(task_id, instruction, task_type='ACTIVE', ingredients=()):
    return {'task_id': task_id, 'recipe_id': task_id.split(':')[0], 'instruction': instruction, 'task_type': task_type,
            'ingredients': [{'name': n, 'amount_text': None} for n in ingredients]}


def curry_plan():
    r = 'MF-8-v3'
    tasks = [
        task(f'{r}:prepare-tools', '조리 전 필요한 도구를 확인하고 준비하세요: 칼, 도마', 'CHECK'),
        task(f'{r}:t1-veg', '감자, 양파, 당근부터 원문대로 손질해 다른 용기에 담아 두세요.', ingredients=['감자', '양파', '당근']),
        task(f'{r}:t1', '쇠고기와 감자, 양파, 당근을 도톰하게 깍둑썬다. 쇠고기만 손질하세요.', ingredients=['쇠고기']),
        task(f'{r}:wash-t1', '재료를 구분된 용기에 옮긴 뒤 사용한 칼·도마를 세척·소독하고 손을 씻으세요.', 'CHECK'),
        task(f'{r}:t2', '냄비에 버터를 넣고 썰어 둔 쇠고기와 채소를 볶는다.', 'MONITORED', ['버터']),
        task(f'{r}:t3', '카레에 찬물을 조금씩 넣어가며 풀어 놓는다. 사용량: 카레 35g, 찬물 1컵', ingredients=['카레', '찬물']),
        task(f'{r}:t4', '볶아 둔 재료가 담긴 냄비에 완두콩을 넣고 물을 자작하게 부어 끓인다.', 'MONITORED', ['완두콩', '물']),
        task(f'{r}:t5', '풀어 둔 카레를 냄비에 붓고 더 끓인다.', 'MONITORED'),
        task(f'{r}:t6', '통후추를 갈아 놓는다.', ingredients=['통후추']),
        task(f'{r}:safety-core-temperature', '쇠고기 속까지 충분히 익었는지 직접 확인하세요.', 'CHECK'),
        task(f'{r}:t8', '따뜻한 밥 위에 완성된 카레를 얹어 낸다.', ingredients=['밥']),
    ]
    steps = {'t1-veg': 1, 't1': 1, 't2': 1, 't3': 2, 't4': 3, 't5': 3, 't6': 4, 't8': 5}
    source = {1: '쇠고기와 채소는 도톰하게 깍뚝썰기하여 버터에 볶는다.', 2: '카레는 찬물 2컵에 물을 조금씩 넣어가며 풀어놓는다.',
              3: '①의 냄비에 완두를 넣고 물을 자작하게 붓고 끓이다가 ②를 붓고 더 끓인다.', 4: '간을 맞춘다.', 5: '얹어낸다.'}
    analysis = {f'{r}:{k}': {'source_step': v, 'source_instruction': source[v]} for k, v in steps.items()}
    return {'recipes': [{'recipe_id': r, 'version': 3}], 'cooking_tasks': tasks, 'recipe_analysis': [{'tasks': analysis}],
            'plan_status': 'READY'}


@pytest.mark.parametrize('text,action', [
    ('생강과 마늘을 잘게 다져요.', 'mince'),
    ('다진 생강과 마늘에 간장을 섞어 양념을 만들고 손질한 닭다리살을 버무려요.', 'marinate'),
    ('빼낸 양파 속을 잘게 다진다.', 'mince'),
    ('국물을 되직하게 졸 때까지 끓인 뒤 우유를 붓고 간을 맞춘다.', 'boil'),
    ('끓인 물을 부어 주세요.', None),
    ('그릇에 카레를 담고 찬물을 조금씩 넣어가며 풀어 놓는다.', 'dissolve'),  # G04: the bowl only holds the roux
    ('밥을 접시에 담고 카레를 얹어 낸다.', 'plate'),
    ('국물이 되직해질 때까지 졸인 다음 우유를 붓는다.', 'boil'),
    ('물기를 뺀 로메인을 큰 볼에 담고 드레싱을 넣어 버무려 주세요.', 'mix'),
    ('기름을 뺀 베이컨을 잘게 잘라 주세요.', None),
    ('재워둔 닭고기에 섞어둔 가루를 묻혀주세요.', 'coat'),
    ('강력분을 소금물에 넣고 걸게 반죽한 뒤 나머지는 남겨 둔다.', 'knead'),
    ('감자, 양파, 당근부터 원문대로 손질해 다른 용기에 담아 두세요.', None),
    ('섞어 놓은 가루를 닭에 고루 입혀요.', 'coat'),
    ('달걀을 그릇에 깨 넣고 풀어요.', 'beat_egg'),
    ('냄비에 튀김용 기름을 넣고 달군 뒤 가루를 입힌 닭을 넣어 겉이 노릇해질 때까지 튀겨요.', 'deep_fry'),
    ('튀긴 닭을 접시에 담아 내요.', 'plate'),
    ('팬에 기름을 두르고 옷을 입힌 양파를 올려 노릇하게 지진다.', 'pan_fry'),
    ('양파는 가늘게 채를 썬다.', 'julienne'),
    ('통후추를 갈아 놓는다.', None),
    # TASK 1.2: each named cut is its own action; a cut with no shape is 'cut' (no picture shows it)
    ('대파는 어슷하게 썬다.', 'bias_slice'),
    ('쪽파를 송송 썬다.', 'round_slice'),
    ('애호박은 반달 모양으로 썬다.', 'half_moon'),
    ('마늘은 편으로 썬다.', 'slice'),
    ('양배추를 먹기 좋게 썬다.', 'cut'),
    ('돼지고기를 먹기 좋은 크기로 썬다.', 'cut_meat'),
    ('졸인 카레에 우유를 붓고 소금과 후추로 간을 맞추세요.', 'season'),
])
def test_action_comes_from_the_step_text(text, action):
    assert classify(text) == action


def test_resting_task_shows_marinating_only_in_seasoning():
    assert task_action({'instruction': '양념에 버무린 닭다리살을 잠시 둬요.', 'task_type': 'PASSIVE'}) == 'marinate'
    assert task_action({'instruction': '반죽을 냉장고에 30분 둔다.', 'task_type': 'PASSIVE'}) is None
    assert task_action({'instruction': '속까지 익었는지 확인하세요. 1) 갈라 보세요.', 'task_type': 'CHECK'}) == 'check_doneness'
    assert task_action({'instruction': '재료가 모두 있는지 확인하세요.', 'task_type': 'CHECK'}) is None


@pytest.mark.parametrize('text,action', [
    # 12/18 live Planning (재패니즈 치킨 카레): the tasks below had no action or the wrong one.
    ('닭다리살의 지방을 제거하고 한 입 크기로 써세요.', 'cut_meat'),   # "써세요" is 썰다 without its ㄹ
    ('사과를 써세요.', 'cut'),
    ('생고기 전용 칼을 써요.', None),                                  # a tool that is used, not a cut
    ('손질한 닭다리살에 소금과 후추를 뿌리세요.', 'season'),          # 손질한 = the meat's past state, not trimming
    ('생강을 가세요.', 'grate'),
    ('썬 사과를 강판에 가세요.', 'grate'),
    ('카레 루를 넣고 저어 녹이세요.', 'dissolve'),
    ('불을 끄세요.', 'turn_off_heat'),
    ('불을 끄고 참기름을 넣어 섞는다.', 'mix'),                        # heat off only when the step does nothing else
    ('닭고기가 완전히 익었는지 확인해요.', 'check_doneness'),          # an ACTIVE doneness check, not only CHECK tasks
    ('가열은 다음 작업에서 해요. 이 작업에서는 아래 원문 중 가열 전 손질·밑준비까지만 하세요. 다진 마늘, 간 생강, 닭고기를 넣고 볶기',
     'prep_ready'),                                                    # never the heating the next task does
])
def test_live_plan_task_actions(text, action):
    assert task_action({'instruction': text, 'task_type': 'ACTIVE'}) == action


def test_generic_prep_reads_only_a_cutting_word_from_the_source_step():
    t = {'instruction': '감자, 양파, 당근부터 원문대로 손질해 두세요.', 'task_type': 'ACTIVE'}
    assert task_action(t, '쇠고기와 채소는 도톰하게 깍뚝썰기하여 버터에 볶는다.') == 'dice'
    assert task_action(t, '채소를 버터에 볶는다.') is None


def fake_assets(tmp_path, *assets):
    """Checked catalog rows: the picture's real content is recorded (content_review CHECKED)."""
    out = []
    for a in assets:
        (tmp_path / a['file']).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / a['file']).write_bytes(b'jpg')
        out.append({'usable': True, 'alt': a['asset_id'], 'content_review': {'status': 'CHECKED'},
                    'ingredient_neutral': False, **a})
    return tuple(out)


def ids(plan, assets, tmp_path):
    return {k: v['asset_id'] for k, v in step_images(plan, assets, tmp_path).items()}


def test_priority_menu_then_ingredient_then_neutral_then_none(tmp_path):
    plan = curry_plan()
    assets = fake_assets(tmp_path,
                         {'asset_id': 'src', 'kind': 'source', 'action': 'stir_fry', 'recipe_id': 'MF-8-v3', 'recipe_version': 3,
                          'source_step': 1, 'file': 's.jpg', 'depicted_ingredients': ['쇠고기', '감자', '양파', '당근', '버터']},
                         {'asset_id': 'menu-fry', 'kind': 'menu', 'action': 'stir_fry', 'recipe_id': 'MF-8-v3', 'recipe_version': 3,
                          'source_step': 1, 'file': 'm.jpg', 'depicted_ingredients': ['쇠고기', '감자', '양파', '당근', '버터']},
                         {'asset_id': 'menu-curry', 'kind': 'menu', 'action': 'boil', 'recipe_id': 'MF-8-v3', 'recipe_version': 3,
                          'source_step': 3, 'ingredients_any': ['카레'], 'file': 'm2.jpg',
                          'depicted_ingredients': ['쇠고기', '감자', '당근', '양파', '완두콩', '카레']},
                         {'asset_id': 'boil-neutral', 'kind': 'common', 'action': 'boil', 'file': 'b.jpg',
                          'depicted_ingredients': [], 'ingredient_neutral': True},
                         {'asset_id': 'dice-3', 'kind': 'common', 'action': 'dice', 'file': 'd3.jpg',
                          'depicted_ingredients': ['감자', '양파', '당근']},
                         {'asset_id': 'dice-beef', 'kind': 'common', 'action': 'dice', 'file': 'db.jpg',
                          'depicted_ingredients': ['소고기']})
    assert ids(plan, assets, tmp_path) == {'MF-8-v3:t1-veg': 'dice-3', 'MF-8-v3:t1': 'dice-beef', 'MF-8-v3:t2': 'src',
                                           'MF-8-v3:t4': 'boil-neutral', 'MF-8-v3:t5': 'menu-curry'}
    pic, _ = image_for_task(plan['cooking_tasks'][1], plan, assets, tmp_path)
    assert pic['match'] == 'ingredient' and pic['task_targets'] == ['감자', '당근', '양파']
    _, why = image_for_task(plan['cooking_tasks'][0], plan, assets, tmp_path)
    assert why == 'NO_MATCHING_ASSET'  # final G04: the tools check has its own picture; none in these fake assets
    _, why = image_for_task(plan['cooking_tasks'][3], plan, assets, tmp_path)
    assert why == 'CHECK_OR_SAFETY_TEXT_ONLY'  # wash check: text only
    _, why = image_for_task(plan['cooking_tasks'][8], plan, assets, tmp_path)
    assert why == 'NO_PICTURED_ACTION'


def test_a_picture_of_some_of_the_ingredients_is_never_shown_for_all_of_them(tmp_path):
    """A potato-and-carrot dice is neither the onion-potato-carrot step nor the potato-only step."""
    assets = fake_assets(tmp_path, {'asset_id': 'dice-2', 'kind': 'common', 'action': 'dice', 'file': 'd.jpg',
                                    'depicted_ingredients': ['감자', '당근']})
    plan = curry_plan()
    assert image_for_task(plan['cooking_tasks'][1], plan, assets, tmp_path) == (None, 'NO_MATCHING_ASSET')
    potato = task('web-x:t1', '감자를 깍둑썬다.', ingredients=['감자'])
    assert image_for_task(potato, {'cooking_tasks': [potato]}, assets, tmp_path) == (None, 'NO_MATCHING_ASSET')
    both = task('web-x:t1', '감자와 당근을 깍둑썬다.', ingredients=['감자', '당근', '소금'])
    assert image_for_task(both, {'cooking_tasks': [both]}, assets, tmp_path)[0]['asset_id'] == 'dice-2'


def test_another_cut_of_the_same_ingredient_is_not_shown(tmp_path):
    assets = fake_assets(tmp_path, {'asset_id': 'carrot-julienne', 'kind': 'common', 'action': 'julienne', 'file': 'j.jpg',
                                    'depicted_ingredients': ['당근']},
                         {'asset_id': 'radish-half-moon', 'kind': 'common', 'action': 'half_moon', 'file': 'h.jpg',
                          'depicted_ingredients': ['무']})
    for text in ('당근을 깍둑썬다.', '당근을 어슷하게 썬다.', '당근을 먹기 좋게 썬다.'):
        t = task('web-x:t1', text, ingredients=['당근'])
        assert image_for_task(t, {'cooking_tasks': [t]}, assets, tmp_path) == (None, 'NO_MATCHING_ASSET'), text
    t = task('web-x:t1', '무는 반달 모양으로 썬다.', ingredients=['무'])
    assert image_for_task(t, {'cooking_tasks': [t]}, assets, tmp_path)[0]['asset_id'] == 'radish-half-moon'
    t = task('web-x:t1', '애호박은 반달 모양으로 썬다.', ingredients=['애호박'])
    assert image_for_task(t, {'cooking_tasks': [t]}, assets, tmp_path) == (None, 'NO_MATCHING_ASSET')


def test_menu_picture_is_checked_against_the_step_ingredients(tmp_path):
    plan = curry_plan()
    assets = fake_assets(tmp_path, {'asset_id': 'menu-wrong', 'kind': 'menu', 'action': 'boil', 'recipe_id': 'MF-8-v3',
                                    'recipe_version': 3, 'source_step': 3, 'file': 'm.jpg',
                                    'depicted_ingredients': ['쇠고기', '감자', '당근']})
    # 완두콩 is the step's food and the picture does not show it
    assert image_for_task(plan['cooking_tasks'][6], plan, assets, tmp_path) == (None, 'NO_MATCHING_ASSET')


def test_unchecked_or_unidentified_pictures_are_never_used(tmp_path):
    plan = curry_plan()
    checked = fake_assets(tmp_path, {'asset_id': 'dice-3', 'kind': 'common', 'action': 'dice', 'file': 'd.jpg',
                                     'depicted_ingredients': ['감자', '양파', '당근']})[0]
    unchecked = {**checked, 'content_review': {'status': 'NOT_CHECKED'}}
    untagged = {k: v for k, v in checked.items() if k != 'depicted_ingredients'}
    unknown_meat = {**checked, 'depicted_ingredients': ['고기(종류 확인 불가)'], 'depicted_unidentified': True}
    for bad in (unchecked, untagged):
        assert image_for_task(plan['cooking_tasks'][1], plan, [bad], tmp_path) == (None, 'NO_MATCHING_ASSET')
    beef = task('web-x:t1', '쇠고기를 깍둑썬다.', ingredients=['쇠고기'])
    assert image_for_task(beef, {'cooking_tasks': [beef]}, [unknown_meat], tmp_path) == (None, 'NO_MATCHING_ASSET')


def test_other_recipe_version_does_not_get_the_menu_picture(tmp_path):
    plan = curry_plan(); plan['recipes'][0]['version'] = 4
    assets = fake_assets(tmp_path,
                         {'asset_id': 'menu-curry', 'kind': 'menu', 'action': 'boil', 'recipe_id': 'MF-8-v3', 'recipe_version': 3,
                          'source_step': 3, 'ingredients_any': ['카레'], 'file': 'm2.jpg',
                          'depicted_ingredients': ['쇠고기', '감자', '당근', '양파', '완두콩', '카레']})
    assert 'MF-8-v3:t5' not in step_images(plan, assets, tmp_path)


def test_web_recipe_without_source_steps_uses_common_pictures(tmp_path):
    plan = {'recipes': [{'recipe_id': 'web-abc'}], 'cooking_tasks': [
        task('web-abc:t1', '강력분과 물을 넣고 반죽이 매끈해질 때까지 치댄다.', ingredients=['강력분', '물']),
        task('web-abc:t2', '반죽을 오븐에 넣어 12~15분 굽는다.')]}
    assets = fake_assets(tmp_path, {'asset_id': 'knead', 'kind': 'common', 'action': 'knead', 'file': 'k.jpg',
                                    'depicted_ingredients': ['밀가루']})
    assert {k: v['image_source'] for k, v in step_images(plan, assets, tmp_path).items()} == {'web-abc:t1': 'common'}


def test_missing_file_bad_catalog_and_bad_plan_mean_text_only(tmp_path):
    plan = curry_plan()
    assets = ({'asset_id': 'boil', 'kind': 'common', 'action': 'boil', 'file': 'none.jpg', 'alt': 'x', 'usable': True,
               'content_review': {'status': 'CHECKED'}, 'depicted_ingredients': [], 'ingredient_neutral': True},)
    assert step_images(plan, assets, tmp_path) == {}
    assert image_for_task(plan['cooking_tasks'][6], plan, assets, tmp_path) == (None, 'ASSET_FILE_MISSING')
    bad = tmp_path / 'bad.json'; bad.write_text('{', encoding='utf-8')
    assert catalog(bad) == ()
    assert step_images({'cooking_tasks': 'oops'}) == {}
    assert step_images(None) == {}


def test_lookup_never_changes_the_plan():
    plan = curry_plan(); before = deepcopy(plan)
    step_images(plan)
    assert plan == before


def test_local_file_refuses_other_paths():
    assert local_file('https://example.com/a.jpg') is None
    assert local_file('step-images/../../match.py') is None
    assert local_file('step-images/common/nothing.jpg') is None
    assert local_file(None) is None


def _catalog():
    return json.loads((ASSET_DIR.parent / 'catalog.json').read_text(encoding='utf-8'))


def test_bundled_catalog_lists_files_that_exist_and_were_reviewed():
    data = _catalog()
    assert data['contract'] == 'step-images/v1'
    for a in data['assets']:
        assert a['kind'] in {'source', 'menu', 'common'}
        assert a['human_review'] in {'NOT_REVIEWED', 'APPROVED', 'REJECTED'}
        if a['usable']:
            assert (ASSET_DIR / a['file']).is_file(), a['asset_id']
            assert a['auto_review']['verdict'] == 'PASS', a['asset_id']
            assert a.get('human_review') != 'REJECTED'


def test_bundled_catalog_records_what_each_checked_picture_shows():
    """TASK 1.1: content checked against the current file; neutral only when no food is shown."""
    import hashlib
    review = json.loads((ASSET_DIR.parent / 'content_review.json').read_text(encoding='utf-8'))['assets']
    for a in _catalog()['assets']:
        status = a['content_review']['status']
        assert status in {'CHECKED', 'NOT_CHECKED'}, a['asset_id']
        if status == 'CHECKED':
            record = review[a['asset_id']]
            assert record['sha256'] == hashlib.sha256((ASSET_DIR / a['file']).read_bytes()).hexdigest() == a['sha256']
            assert a['action'] == record['action'] and a['depicted_ingredients'] == record['depicted_ingredients']
            assert not a['ingredient_neutral'] or not a['depicted_ingredients'], a['asset_id']
            assert a['menu_specific'] == (a['kind'] != 'common')
        else:
            assert 'depicted_ingredients' not in a
        assert a['human_review'] != 'APPROVED' or status == 'CHECKED'  # nobody approves an unchecked picture


def test_bundled_pictures_fit_the_representative_menus():
    plan = curry_plan()
    got = step_images(plan)
    assert got['MF-8-v3:t1']['asset_id'] == 'common-dice-beef'
    assert got['MF-8-v3:t5']['image_source'] == 'menu'
    # Final G04: the doneness check shows the cut-open beef (method picture); the hygiene wash stays text only.
    assert got['MF-8-v3:safety-core-temperature']['asset_id'] == 'common-check-doneness-beef'
    assert 'MF-8-v3:wash-t1' not in got
    for pic in got.values():  # the step's targets are always shown
        shown = {ingredient_key(n) for n in pic['depicted_ingredients']}
        assert set(pic['task_targets']) <= shown, pic


def test_playground_card_shows_picture_or_nothing(monkeypatch):
    from playground import step_image_view

    class St:
        def __init__(self): self.calls = []
        def image(self, *a, **k): self.calls.append((a, k))

    st = St()
    assert step_image_view.render_step_image(st, curry_plan(), 'MF-8-v3:t5') is True
    assert '참고용 예시 그림' in st.calls[0][1]['caption']
    # P0 TASK 3: a step without a picture shows its guide drawing (no API key here, so nothing is generated)
    monkeypatch.delenv('OPENAI_API_KEY', raising=False)
    assert step_image_view.render_step_image(st, curry_plan(), 'MF-8-v3:t6') is True
    assert st.calls[-1][1]['caption'].startswith('단계 안내 그림')

    class Broken(St):
        def image(self, *a, **k): raise OSError('cannot read')
    assert step_image_view.render_step_image(Broken(), curry_plan(), 'MF-8-v3:t5') is False
    monkeypatch.setattr(step_image_view, 'complete_step_images', lambda plan: 1 / 0)
    assert step_image_view.render_step_image(St(), curry_plan(), 'MF-8-v3:t5') is False


# F22/F23 kept: one meat's photo is never shown for another meat, and no vegetable photo on a meat step.
def _bundled(t):
    return image_for_task(t, {'recipes': [{'recipe_id': 'web-x'}], 'cooking_tasks': [t]})


def test_beef_dicing_shows_only_the_beef_photo():
    pic, why = _bundled(task('web-x:t1', '소고기를 도톰하게 깍둑썬다.', ingredients=['소고기']))
    assert why == 'MATCHED' and pic['asset_id'] == 'common-dice-beef'
    pic, _ = image_for_task(curry_plan()['cooking_tasks'][2], curry_plan())
    assert pic['asset_id'] == 'common-dice-beef'  # 'MF-8-v3:t1' cuts the beef only


def test_vegetable_dicing_keeps_the_vegetable_picture():
    pic, _ = _bundled(task('web-x:t1', '감자와 당근을 깍둑썬다.', ingredients=['감자', '당근']))
    assert pic['asset_id'] == 'common-dice'


def test_other_meat_or_seafood_without_its_own_picture_is_text_only():
    for name in ('닭다리살', '돼지고기', '오징어'):
        pic, why = _bundled(task('web-x:t1', f'{name}을 깍둑썬다.', ingredients=[name]))
        assert pic is None and why == 'NO_MATCHING_ASSET', name


def test_unidentified_pictures_are_not_shown_for_a_similar_step():
    for text, names in (('돼지고기를 양념에 버무려 재운다.', ['돼지고기']), ('애호박을 팬에 올려 노릇하게 지진다.', ['애호박']),
                        ('냄비에 감자와 당근을 넣고 끓인다.', ['감자', '당근']), ('반죽을 오븐에 넣어 굽는다.', ['강력분'])):
        pic, why = _bundled(task('web-x:t1', text, ingredients=names))
        assert pic is None and why == 'NO_MATCHING_ASSET', text


def test_instruction_names_the_food_when_the_task_lists_no_ingredient():
    pic, _ = _bundled(task('web-x:t1', '튀김용 기름을 달군 뒤 가루를 입힌 닭을 넣고 튀기세요.', ingredients=['튀김용 기름']))
    assert pic['asset_id'] == 'common-deep-fry' and pic['task_targets'] == ['닭고기']
    pic, _ = _bundled(task('web-x:t1', '오징어를 기름에 튀긴다.'))
    assert pic is None


def test_every_answer_carries_the_review_state():
    pic, _ = _bundled(task('web-x:t1', '감자와 당근을 깍둑썬다.', ingredients=['감자', '당근']))
    assert pic['human_review'] == 'NOT_REVIEWED'


def test_bundled_catalog_tags_every_asset():
    allowed = {'meat', 'seafood', 'egg', 'vegetable', 'grain', 'batter', 'dough', 'any'}
    for a in _catalog()['assets']:
        assert a['category_tags'] and set(a['category_tags']) <= allowed, a['asset_id']
        assert isinstance(a['ingredient_tags'], list)


def _replayed(rid, live_id, version):
    """Recorded real-model plan of the representative recipe, renamed to the live DB recipe version."""
    from glob import glob
    from agent.planning.evaluation.recorder import ReplayProvider
    from agent.planning.evaluation.snapshot import SnapshotRepository
    from agent.planning.graph import run_planning
    from agent.planning.runtime import BudgetLimits, RequestRuntime
    from agent.planning.schemas import DetailedPlanningOutput
    from agent.planning.servings import ANALYSIS_CACHE
    ANALYSIS_CACHE.clear()
    records = sorted(glob(str(ASSET_DIR.parents[1] / 'planning' / 'evaluation' / 'data' / 'recordings' / '*.jsonl')))
    rt = RequestRuntime(llm=ReplayProvider(records, 'replay', allow_loose=True),
                        limits=BudgetLimits(llm_calls=2, recipe_calls=2, evidence_calls=0, retries=0, search_calls=0,
                                            extract_calls=0, documents=0))
    plan, _ = run_planning({'recipe_ids': [rid], 'servings': 2, 'preferences': {}, 'appliance_ids': ['catalog:BEF3WBQT'],
                            'guide_mode': 'detailed', 'auto_generate': True}, repository=SnapshotRepository(), runtime=rt)
    ANALYSIS_CACHE.clear()
    out = DetailedPlanningOutput(plan=plan, plan_status=plan.plan_status, task_drafts=[], execution_trace=[]).model_dump(mode='json')
    text = json.dumps(out['plan'], ensure_ascii=False).replace(rid + ':', live_id + ':').replace(f'"{rid}"', f'"{live_id}"')
    plan = json.loads(text)
    for r in plan['recipes']:
        if r.get('recipe_id') == live_id:
            r['version'] = version
    return plan


@pytest.mark.parametrize('rid,live_id,version,count', [('MF-8-v1', 'MF-8-v3', 3, 11),
                                                         ('maff-chicken-karaage-v1', 'maff-chicken-karaage-v2', 2, 12)])
def test_every_pictured_step_of_the_representative_menus_has_one_fitting_picture(rid, live_id, version, count):
    """Final G04: every task of curry (11) and karaage (12), the tools and doneness checks included, has one checked picture."""
    from agent.step_images.match import image_report
    plan = _replayed(rid, live_id, version)
    rows = [r for r in image_report(plan) if r['action']]
    assert len(rows) == count
    assert [r['task_id'] for r in rows if not r['asset_id']] == []
    checked = {a['asset_id']: a for a in _catalog()['assets']}
    for r in rows:
        asset = checked[r['asset_id']]
        assert asset['action'] == r['action'] and asset['content_review']['status'] == 'CHECKED'
        assert set(r['targets']) <= {ingredient_key(n) for n in asset['depicted_ingredients']}


def test_dissolving_roux_in_a_bowl_shows_the_dissolve_picture_not_plating():
    # G04: a live plan wrote "그릇에 카레를 담고 찬물을 ... 풀어 놓는다"; it was read as plating and got no picture.
    plan = curry_plan()
    t3 = next(t for t in plan['cooking_tasks'] if t['task_id'] == 'MF-8-v3:t3')
    t3['instruction'] = '그릇에 카레를 담고 찬물을 조금씩 넣어가며 풀어 놓는다. 사용량: 카레 35g, 찬물 1컵'
    got = step_images(plan)['MF-8-v3:t3']
    assert (got['action'], got['asset_id']) == ('dissolve', 'menu-MF-8-v3-s2-dissolve')


def test_check_pictures_are_common_and_show_the_same_meat(tmp_path):
    # Final G04: the doneness check shows the cut-open piece of the task's own meat; the tools check a neutral picture.
    plan = curry_plan()
    assets = fake_assets(tmp_path,
                         {'asset_id': 'tools', 'file': 'c/tools.jpg', 'kind': 'common', 'action': 'prepare_tools', 'ingredient_neutral': True,
                          'depicted_ingredients': []},
                         {'asset_id': 'done-chicken', 'file': 'c/dc.jpg', 'kind': 'common', 'action': 'check_doneness',
                          'depicted_ingredients': ['닭고기']},
                         {'asset_id': 'done-beef', 'file': 'c/db.jpg', 'kind': 'common', 'action': 'check_doneness',
                          'depicted_ingredients': ['쇠고기']})
    got = ids(plan, assets, tmp_path)
    assert got['MF-8-v3:prepare-tools'] == 'tools'
    assert got['MF-8-v3:safety-core-temperature'] == 'done-beef'
    assert 'MF-8-v3:wash-t1' not in got


# P0 TASK 3-A: every step the user sees has a picture (existing, else a guide drawing standing in for a generated one).
def test_every_step_of_the_representative_menus_gets_a_picture():
    from agent.step_images.fallback import GROUPS, complete_step_images
    plan = curry_plan()
    pictures = complete_step_images(plan)
    assert set(pictures) == {t['task_id'] for t in plan['cooking_tasks']}
    for task_id, pic in pictures.items():
        assert local_file(pic['image_url']) is not None, task_id
    existing = step_images(plan)
    assert {k for k, p in pictures.items() if p['image_source'] != 'fallback'} == set(existing)
    checks = [k for k in pictures if k.endswith(('safety-core-temperature', 'prepare-tools')) or ':wash-' in k]
    assert all(not pictures[k]['needs_generation'] for k in checks)  # checks never get a generated picture
    for group in GROUPS:  # every guide drawing ships
        assert local_file('step-images/fallback/' + group + '.svg') is not None


def test_generation_key_follows_step_content_and_model():
    from agent.step_images.generation import cache_key, spec_for
    plan = curry_plan()
    task = next(t for t in plan['cooking_tasks'] if t['task_id'] == 'MF-8-v3:t6')
    key = cache_key(task, plan)
    assert key == cache_key({**task, 'title': 'other title', 'duration_sec': 99}, plan)  # display fields do not matter
    assert key != cache_key({**task, 'instruction': task['instruction'] + ' 더'}, plan)
    assert key != cache_key(task, plan, model='other-image-model')
    spec = spec_for(task, plan)
    assert spec['instruction'] and spec['ingredients'] and spec['tools']

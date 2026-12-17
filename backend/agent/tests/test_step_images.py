"""Step card example pictures (step-images/v1): fixed lookup after Planning, never part of the plan."""
import json
from copy import deepcopy

import pytest

from agent.step_images import image_for_task, local_file, step_images
from agent.step_images.actions import classify, task_action
from agent.step_images.match import ASSET_DIR, catalog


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
])
def test_action_comes_from_the_step_text(text, action):
    assert classify(text) == action


def test_resting_task_shows_marinating_only_in_seasoning():
    assert task_action({'instruction': '양념에 버무린 닭다리살을 잠시 둬요.', 'task_type': 'PASSIVE'}) == 'marinate'
    assert task_action({'instruction': '반죽을 냉장고에 30분 둔다.', 'task_type': 'PASSIVE'}) is None
    assert task_action({'instruction': '속까지 익었는지 확인하세요. 1) 갈라 보세요.', 'task_type': 'CHECK'}) is None


def test_generic_prep_reads_only_a_cutting_word_from_the_source_step():
    t = {'instruction': '감자, 양파, 당근부터 원문대로 손질해 두세요.', 'task_type': 'ACTIVE'}
    assert task_action(t, '쇠고기와 채소는 도톰하게 깍뚝썰기하여 버터에 볶는다.') == 'dice'
    assert task_action(t, '채소를 버터에 볶는다.') is None


def fake_assets(tmp_path, *assets):
    for a in assets:
        (tmp_path / a['file']).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / a['file']).write_bytes(b'jpg')
    return tuple({'usable': True, 'alt': a['asset_id'], **a} for a in assets)


def test_priority_source_then_menu_then_common_then_none(tmp_path):
    plan = curry_plan()
    assets = fake_assets(tmp_path,
                         {'asset_id': 'src', 'kind': 'source', 'action': 'stir_fry', 'recipe_id': 'MF-8-v3', 'recipe_version': 3,
                          'source_step': 1, 'file': 's.jpg'},
                         {'asset_id': 'menu-fry', 'kind': 'menu', 'action': 'stir_fry', 'recipe_id': 'MF-8-v3', 'recipe_version': 3,
                          'source_step': 1, 'file': 'm.jpg'},
                         {'asset_id': 'menu-curry', 'kind': 'menu', 'action': 'boil', 'recipe_id': 'MF-8-v3', 'recipe_version': 3,
                          'source_step': 3, 'ingredients_any': ['카레'], 'file': 'm2.jpg'},
                         {'asset_id': 'boil', 'kind': 'common', 'action': 'boil', 'file': 'b.jpg'},
                         {'asset_id': 'dice', 'kind': 'common', 'action': 'dice', 'file': 'd.jpg'})
    got = {k: v['asset_id'] for k, v in step_images(plan, assets, tmp_path).items()}
    assert got == {'MF-8-v3:t1-veg': 'dice', 'MF-8-v3:t1': 'dice', 'MF-8-v3:t2': 'src',
                   'MF-8-v3:t4': 'boil', 'MF-8-v3:t5': 'menu-curry'}
    _, why = image_for_task(plan['cooking_tasks'][0], plan, assets, tmp_path)
    assert why == 'CHECK_OR_SAFETY_TEXT_ONLY'
    _, why = image_for_task(plan['cooking_tasks'][8], plan, assets, tmp_path)
    assert why == 'NO_PICTURED_ACTION'


def test_other_recipe_version_falls_back_to_common_picture(tmp_path):
    plan = curry_plan(); plan['recipes'][0]['version'] = 4
    assets = fake_assets(tmp_path,
                         {'asset_id': 'menu-curry', 'kind': 'menu', 'action': 'boil', 'recipe_id': 'MF-8-v3', 'recipe_version': 3,
                          'source_step': 3, 'ingredients_any': ['카레'], 'file': 'm2.jpg'},
                         {'asset_id': 'boil', 'kind': 'common', 'action': 'boil', 'file': 'b.jpg'})
    assert step_images(plan, assets, tmp_path)['MF-8-v3:t5']['asset_id'] == 'boil'


def test_web_recipe_without_source_steps_uses_common_pictures(tmp_path):
    plan = {'recipes': [{'recipe_id': 'web-abc'}], 'cooking_tasks': [
        task('web-abc:t1', '밀가루와 물을 넣고 반죽이 매끈해질 때까지 치댄다.'),
        task('web-abc:t2', '반죽을 오븐에 넣어 12~15분 굽는다.')]}
    assets = fake_assets(tmp_path, {'asset_id': 'knead', 'kind': 'common', 'action': 'knead', 'file': 'k.jpg'})
    assert {k: v['image_source'] for k, v in step_images(plan, assets, tmp_path).items()} == {'web-abc:t1': 'common'}


def test_missing_file_bad_catalog_and_bad_plan_mean_text_only(tmp_path):
    plan = curry_plan()
    assets = ({'asset_id': 'boil', 'kind': 'common', 'action': 'boil', 'file': 'none.jpg', 'alt': 'x', 'usable': True},)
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


def test_bundled_catalog_lists_files_that_exist_and_were_reviewed():
    data = json.loads((ASSET_DIR.parent / 'catalog.json').read_text(encoding='utf-8'))
    assert data['contract'] == 'step-images/v1'
    for a in data['assets']:
        assert a['kind'] in {'source', 'menu', 'common'}
        assert a['human_review'] in {'NOT_REVIEWED', 'APPROVED', 'REJECTED'}
        if a['usable']:
            assert (ASSET_DIR / a['file']).is_file(), a['asset_id']
            assert a['auto_review']['verdict'] == 'PASS', a['asset_id']
            assert a.get('human_review') != 'REJECTED'


def test_bundled_pictures_cover_the_representative_menus():
    plan = curry_plan()
    got = {k: v['image_source'] for k, v in step_images(plan).items()}
    assert got.get('MF-8-v3:t5') == 'menu' and got.get('MF-8-v3:t4') == 'common'
    assert 'MF-8-v3:safety-core-temperature' not in got and 'MF-8-v3:wash-t1' not in got


def test_playground_card_shows_picture_or_nothing(monkeypatch):
    from playground import step_image_view

    class St:
        def __init__(self): self.calls = []
        def image(self, *a, **k): self.calls.append((a, k))

    st = St()
    assert step_image_view.render_step_image(st, curry_plan(), 'MF-8-v3:t5') is True
    assert '참고용 예시 그림' in st.calls[0][1]['caption']
    assert step_image_view.render_step_image(st, curry_plan(), 'MF-8-v3:t6') is False

    class Broken(St):
        def image(self, *a, **k): raise OSError('cannot read')
    assert step_image_view.render_step_image(Broken(), curry_plan(), 'MF-8-v3:t5') is False
    monkeypatch.setattr(step_image_view, 'step_images', lambda plan: 1 / 0)
    assert step_image_view.render_step_image(St(), curry_plan(), 'MF-8-v3:t5') is False


# F22/F23: the picture must fit the step's ingredient, not only its action.
def _bundled(t):
    return image_for_task(t, {'recipes': [{'recipe_id': 'web-x'}], 'cooking_tasks': [t]})


def _beef_dice_asset():
    """common-dice-beef once its reviewed-or-not photo is in the catalog and on disk, else the generic meat cut."""
    data = json.loads((ASSET_DIR.parent / 'catalog.json').read_text(encoding='utf-8'))
    beef = next((a for a in data['assets'] if a['asset_id'] == 'common-dice-beef'), None)
    return 'common-dice-beef' if beef and (ASSET_DIR / beef['file']).is_file() else 'common-cut-meat'


def test_beef_dicing_never_shows_the_vegetable_dice_picture():
    pic, why = _bundled(task('web-x:t1', '쇠고기를 도톰하게 깍둑썬다.', ingredients=['쇠고기']))
    assert why == 'MATCHED' and pic['asset_id'] == _beef_dice_asset()
    pic, _ = image_for_task(curry_plan()['cooking_tasks'][2], curry_plan())
    assert pic['asset_id'] == _beef_dice_asset()  # 'MF-8-v3:t1' cuts the beef only


def test_vegetable_dicing_keeps_the_vegetable_picture():
    pic, _ = _bundled(task('web-x:t1', '감자와 당근을 깍둑썬다.', ingredients=['감자', '당근']))
    assert pic['asset_id'] == 'common-dice'
    pic, _ = image_for_task(curry_plan()['cooking_tasks'][1], curry_plan())
    assert pic['asset_id'] == 'common-dice'


def test_seafood_cut_without_a_fitting_picture_is_text_only():
    pic, why = _bundled(task('web-x:t1', '오징어를 깍둑썬다.', ingredients=['오징어']))
    assert pic is None and why == 'ASSET_CONFLICTS_WITH_INGREDIENT'


def test_meat_picture_is_not_shown_for_a_vegetable_marinade_or_pan_fry():
    pic, why = _bundled(task('web-x:t1', '고기를 팬에 올려 노릇하게 지진다.', ingredients=['돼지고기']))
    assert pic is None and why == 'ASSET_CONFLICTS_WITH_INGREDIENT'  # the pan-fry picture is a batter
    pic, _ = _bundled(task('web-x:t1', '애호박을 팬에 올려 노릇하게 지진다.', ingredients=['애호박']))
    assert pic['asset_id'] == 'common-pan-fry'


def test_instruction_names_the_food_when_the_task_lists_no_ingredient():
    pic, _ = _bundled(task('web-x:t1', '닭다리살을 깍둑썬다.'))
    assert pic['asset_id'] == 'common-cut-meat'


def test_every_answer_carries_the_review_state():
    pic, _ = _bundled(task('web-x:t1', '감자와 당근을 깍둑썬다.', ingredients=['감자', '당근']))
    assert pic['human_review'] == 'NOT_REVIEWED'


def test_bundled_catalog_tags_every_asset():
    data = json.loads((ASSET_DIR.parent / 'catalog.json').read_text(encoding='utf-8'))
    allowed = {'meat', 'seafood', 'egg', 'vegetable', 'grain', 'batter', 'dough', 'any'}
    for a in data['assets']:
        assert a['category_tags'] and set(a['category_tags']) <= allowed, a['asset_id']
        assert isinstance(a['ingredient_tags'], list)


def test_f22_one_meat_photo_is_never_shown_for_another_meat(tmp_path):
    """PC check: with common-dice-beef present, 닭다리살 dicing got the beef photo (category match only)."""
    beef = {'asset_id': 'common-dice-beef', 'kind': 'common', 'action': 'dice', 'file': 'common/dice-beef.jpg',
            'alt': '쇠고기 깍둑썰기 예시', 'ingredient_tags': ['쇠고기'], 'category_tags': ['meat']}
    meat = {'asset_id': 'common-cut-meat', 'kind': 'common', 'action': 'cut_meat', 'file': 'common/cut-meat.jpg',
            'alt': '생고기 자르기 예시', 'ingredient_tags': ['닭다리살'], 'category_tags': ['meat']}
    veg = {'asset_id': 'common-dice', 'kind': 'common', 'action': 'dice', 'file': 'common/dice.jpg',
           'alt': '채소 깍둑썰기 예시', 'ingredient_tags': ['감자', '당근'], 'category_tags': ['vegetable']}
    for a in (beef, meat, veg):
        (tmp_path / a['file']).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / a['file']).write_bytes(b'jpg')
    assets = [beef, meat, veg]
    chicken = task('web-x:t1', '닭다리살을 깍둑썬다.', ingredients=['닭다리살'])
    assert image_for_task(chicken, {'recipes': [{'recipe_id': 'web-x'}], 'cooking_tasks': [chicken]}, assets, tmp_path)[0]['asset_id'] == 'common-cut-meat'
    pork = task('web-x:t1', '돼지고기를 깍둑썬다.', ingredients=['돼지고기'])
    assert image_for_task(pork, {'recipes': [{'recipe_id': 'web-x'}], 'cooking_tasks': [pork]}, assets, tmp_path)[0]['asset_id'] == 'common-cut-meat'
    cow = task('web-x:t1', '쇠고기를 도톰하게 깍둑썬다.', ingredients=['쇠고기'])
    assert image_for_task(cow, {'recipes': [{'recipe_id': 'web-x'}], 'cooking_tasks': [cow]}, assets, tmp_path)[0]['asset_id'] == 'common-dice-beef'

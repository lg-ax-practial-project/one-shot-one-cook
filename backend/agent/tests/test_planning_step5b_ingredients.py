"""STEP 5-B B07·B08: load-time ingredient normalization and grouped quantity notices (no recipe-specific code)."""
import pytest

from agent.planning.ingredients import normalize_ingredients, relink_split_keys
from agent.planning.quantity import parse_quantity
from playground import planning_replay
from playground.test_users import user_context


def rows(*items):
    return [{'key': f'ing-{i}', 'group': '재료', 'name': n, 'amount_text': a} for i, (n, a) in enumerate(items, 1)]


def test_group_header_glued_into_a_name_is_split_and_later_rows_take_the_group():
    out, changes = normalize_ingredients(rows(('달걀물', '5g'), ('빵가루 4g[크루퉁]파슬리다진것', '2g'), ('식빵', '20g')))
    got = [(r['key'], r['name'], r['amount_text'], r['group']) for r in out]
    assert got == [('ing-1', '달걀물', '5g', '재료'), ('ing-2-a', '빵가루', '4g', '재료'),
                   ('ing-2', '파슬리다진것', '2g', '크루퉁'), ('ing-3', '식빵', '20g', '크루퉁')]
    assert out[2]['source_name'] == '빵가루 4g[크루퉁]파슬리다진것' and out[1]['split_from'] == 'ing-2'
    assert changes[0]['rule'] == 'GROUP_HEADER_SPLIT'


@pytest.mark.parametrize('name', ['소금 적당량', '소금적당량'])
def test_qualitative_amount_glued_into_the_name_is_the_amount(name):
    out, _ = normalize_ingredients(rows((name, '')))
    assert (out[0]['name'], out[0]['amount_text']) == ('소금', '적당량')
    assert parse_quantity(out[0]['amount_text'])['kind'] == 'qualitative'


def test_amount_in_the_name_and_descriptions_in_the_amount_column():
    out, _ = normalize_ingredients(rows(('밥 180g', '1컵'), ('파프리카', '빨강, 노랑, 청색'), ('튀김용 기름', '원문에 분량 명시 없음')))
    assert (out[0]['name'], out[0]['amount_text'], out[0]['amount_note']) == ('밥', '180g', '1컵')
    assert (out[1]['name'], out[1]['amount_text'], out[1]['amount_note']) == ('파프리카', '', '빨강, 노랑, 청색')
    assert out[2]['amount_text'] == '원문에 분량 명시 없음'  # the source says it is missing: kept as is


def test_clean_rows_are_unchanged():
    original = rows(('닭다리살', '150g'), ('소금', '한 꼬집'))
    out, changes = normalize_ingredients(original)
    assert out == original and changes == []


def test_split_keys_follow_the_names_in_the_task_text():
    out, _ = normalize_ingredients(rows(('빵가루 4g[크루퉁]파슬리다진것', '2g')))
    assert relink_split_keys(['ing-1'], '따로 남겨 둔 빵가루를 묻힌다.', out) == ['ing-1-a']
    assert relink_split_keys(['ing-1'], '다진 파슬리와 오레가노를 섞는다.', out) == ['ing-1']
    assert relink_split_keys(['ing-1'], '재료를 준비한다.', out, fallback_text='빵가루와 다진 파슬리') == ['ing-1-a', 'ing-1']


@pytest.mark.parametrize('text', ['소량', '기호에 따라', '약간씩'])
def test_normal_qualitative_amounts_are_not_missing(text):
    assert parse_quantity(text)['kind'] == 'qualitative'


def test_pinch_stays_a_count():
    assert parse_quantity('한 꼬집')['kind'] == 'numeric'


def caesar():
    run = planning_replay.run('FS-1042-v1', 2, user_context('C'))
    return run['output']['plan']


def test_caesar_list_has_no_glued_rows_and_no_false_egg():
    plan = caesar()
    names = [i['name'] for i in plan['ingredients']]
    assert not any('[' in n or n.endswith('적당량') for n in names)
    assert '빵가루' in names and '파슬리다진것' in names and '달걀' not in names
    fish = next(t for t in plan['cooking_tasks'] if t['task_id'].endswith(':t11'))
    assert '빵가루' in [x['name'] for x in fish['ingredients']]


def test_quantity_notices_are_grouped_once_per_recipe():
    plan = caesar()
    notices = plan['recipe_analysis'][0]['notices']
    assert notices
    for code in ('QUANTITY_NOT_NUMERIC', 'SEASON_TO_TASTE'):
        assert len([n for n in notices if n['code'] == code]) <= 1
    assert not any('원문량 미기재' in t['instruction'] for t in plan['cooking_tasks'])

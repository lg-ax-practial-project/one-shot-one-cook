"""R03 (no blank ingredient amount) and R05 (induction line in user words). Display only: no Planning change."""
import re

import pytest

from agent.planning.appliance.guidance import load_guides, stovetop_guidance
from playground.plan_view import appliance_text, ingredient_row

GUIDE = load_guides()['BEF3WBQT']


def guide_for(instruction, source=None):
    # Display wording without approved similar-cooking rules (F16 rules are covered in their own test).
    found = stovetop_guidance(instruction, GUIDE, instruction if source is None else source, similar_rules=())
    if found:
        found['model_code'] = 'BEF3WBQT'
    return found


# ---- R03 --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('item,amount', [
    ({'key': 'ing-1', 'name': '쇠고기', 'display_text': '200g', 'scale': 'linear', 'calculable': True}, '200g'),
    ({'key': 'ing-2', 'name': '당근', 'display_text': '1과 ½개', 'scale': 'linear'}, '1과 ½개'),
    ({'key': 'ing-3', 'name': '소금', 'display_text': '약간', 'scale': 'qualitative'}, '약간'),
    ({'key': 'ing-4', 'name': '참기름', 'amount_text': '적당량', 'scale': 'qualitative'}, '적당량'),
    ({'key': 'ing-5', 'name': '튀김용 기름', 'display_text': '원문에 분량 명시 없음'}, '튀김에 쓸 만큼'),
    ({'key': 'ing-6', 'name': '설탕(기호에 따라)', 'display_text': ''}, '기호에 맞게'),
    ({'key': 'extra-1', 'name': '버터', 'display_text': ''}, '조리 단계에서 안내'),
    ({'key': 'extra-2', 'name': '물', 'display_text': ''}, '조리 단계에서 안내'),
    ({'key': 'ing-7', 'name': '간장', 'display_text': ''}, '분량 정보 없음 · 맛을 보며 조절'),
    ({'key': 'ing-8', 'name': '식용유', 'display_text': ''}, '분량 정보 없음'),
    ({'key': 'ing-9', 'name': '카레', 'display_text': ''}, '분량 확인 필요'),
    ({'key': 'ing-10', 'name': '양파', 'display_text': '원문 미기재'}, '분량 확인 필요'),
])
def test_every_ingredient_has_an_amount_text_and_no_new_number(item, amount):
    row = ingredient_row(item)
    assert row['분량'] == amount and row['분량'].strip()
    source = (item.get('display_text') or item.get('amount_text') or '')
    assert set(re.findall(r'\d+', row['분량'])) <= set(re.findall(r'\d+', source))
    assert not any(word in row['분량'] for word in ('미기재', '명시', 'extra', 'None'))


# ---- R05 --------------------------------------------------------------------------------------------------

def test_a_level_range_shows_the_official_range_and_the_source_heat_word():
    text = appliance_text(guide_for('팬에 기름을 두르고 중불에서 양파를 볶는다.'))
    # G03: one decided level, never the range; the source heat word stays beside it.
    assert text.startswith('인덕션 BEF3WBQT · 6단 · 근거: 제조사 가이드') and "원문 '중불'" in text
    assert '권장' not in text and '~' not in text and '참고 범위' not in text


def test_the_start_value_and_its_rule_are_shown_apart_from_the_official_range():
    setting = {'final_setting': {'heat_level': 6}, 'candidate_setting': {'heat_level': 6, 'origin': 'OFFICIAL_RANGE_START'}}
    text = appliance_text(guide_for('팬에 버터를 넣고 양파를 볶는다.'), setting=setting)
    assert text == '인덕션 BEF3WBQT · 6단 · 근거: 제조사 가이드 · 승인하면 설정 전송(Mock)'
    picked = {'final_setting': {'heat_level': 7}, 'candidate_setting': {'heat_level': 7, 'origin': 'USER_SELECTED'}}
    # The shown value is always the Mock setting's own value (G03: shown == transferred).
    assert appliance_text(guide_for('팬에 버터를 넣고 양파를 볶는다.'), setting=picked).startswith('인덕션 BEF3WBQT · 7단 · ')


def test_an_approved_similar_rule_is_labelled_as_the_team_rule():
    rule = {'rule_id': 'induction-thick-simmer', 'rule_version': 1, 'models': ['BEF3WBQT'], 'source_action': '카레 졸이기',
            'official_category': 'PORRIDGE_SOUP', 'supported_range': [4, 7], 'approval': {'approved_by': 'x', 'approved_on': 'y'},
            'compiled': re.compile('카레[^.]{0,25}?끓'), 'excluded': None}
    guide = stovetop_guidance('풀어 둔 카레를 냄비에 붓고 더 끓인다.', GUIDE, '풀어 둔 카레를 냄비에 붓고 더 끓인다.', similar_rules=(rule,))
    guide['model_code'] = 'BEF3WBQT'
    text = appliance_text(guide, setting={'final_setting': {'heat_level': 4}, 'candidate_setting': {'origin': 'OFFICIAL_RANGE_START'}})
    assert text.startswith('인덕션 BEF3WBQT · 4단 · 개발팀 승인 대응 규칙(induction-thick-simmer)') or \
        text.startswith('인덕션 BEF3WBQT · 4단 · 근거: 개발팀 승인 대응 규칙(induction-thick-simmer)')
    assert '4~7단' not in text and '권장' not in text


def test_no_level_shows_the_source_heat_word_and_the_reason_in_user_words():
    text = appliance_text(guide_for('중불에서 국물이 되직해질 때까지 끓인다.'))
    assert text == ('인덕션 BEF3WBQT · 원문 불 세기: 중불 · 이 조리 동작(끓이기)은 제조사 가이드에 단수 기준이 없어 '
                    '직접 맞춰 주세요')


def test_the_reported_curry_simmer_step_no_longer_says_no_heat_category():
    # R05 reproduction: 카레라이스 task-5 "풀어 둔 카레를 냄비에 붓고 더 끓인다." (MANUAL_GUIDANCE, 끓 unmapped).
    guide = guide_for('풀어 둔 카레를 냄비에 붓고 더 끓인다.')
    assert guide['heat']['status'] == 'MANUAL_GUIDANCE' and guide['heat']['phases'] == []
    text = appliance_text(guide)
    assert '끓이기' in text and '직접 맞춰 주세요' in text
    for hidden in ('가열 구분 없음', '직접 설정', '원격 가열', '직접 조절', 'MANUAL'):
        assert hidden not in text


def test_a_heat_change_in_the_source_is_explained_without_a_number():
    text = appliance_text(guide_for('센불에서 볶다가 약불로 줄여 익힌다.'))
    assert '단 ·' not in text and '~' not in text and "'센불'" in text and '불 세기를 바꾸라고' in text  # no number


def test_validated_source_level_and_turbo_stay_as_before():
    assert appliance_text(guide_for('인덕션 5단에서 볶는다.')).startswith('인덕션 BEF3WBQT · 5단 · 근거: 원문 단계')
    turbo = appliance_text(guide_for('끓는 물에 시금치를 데친다.'))
    assert '터보' in turbo and '~' not in turbo


def test_a_step_without_heating_shows_no_appliance_line():
    assert guide_for('양파를 채 썬다.') is None and appliance_text(None, '양파를 채 썬다.') is None
    manual = {'kind': 'STOVETOP', 'status': 'MANUAL_GUIDANCE', 'reasons': [{'code': 'STOVETOP_APPLIANCE_NOT_SELECTED', 'message': 'x'}]}
    assert appliance_text(manual, '달걀을 그릇에 풀어요.') is None
    assert '수동 조절' in appliance_text(manual, '팬에 달걀을 부친다.')


def test_oven_mock_target_says_it_is_sent_from_the_app_as_mock():
    text = appliance_text({'kind': 'OVEN', 'model_code': 'MLJ39KR', 'mode_label': '오븐', 'temperature': {'value_c': 180},
                           'time': {'duration_sec': 900}, 'mock_command': {'transport': 'MOCK'}})
    assert text.endswith('앱에서 설정 전송(Mock)') and '180℃' in text


@pytest.mark.parametrize('step', ['팬에 반죽을 한 국자씩 올려 앞뒤로 부친다.', '두부를 노릇하게 지진다.'])
def test_buchinda_and_jijinda_reach_the_official_pan_range(step):
    assert appliance_text(guide_for(step)).startswith('인덕션 BEF3WBQT · 6단 · 근거: 제조사 가이드')  # G03: one level


def test_a_finished_participle_is_not_this_steps_pan_action():
    assert guide_for('부친 전을 접시에 담는다.') is None

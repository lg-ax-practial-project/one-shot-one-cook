from types import SimpleNamespace

from agent.planning.appliance.guidance import (load_guides, mock_send, oven_guidance, plan_appliance_guidance,
                                               resolve_appliances, stovetop_guidance)
from agent.planning.graph import run_planning
from agent.tests.test_autogen import Repository, request, runtime


def induction():
    return load_guides()['BEF3WWQT']


def oven():
    return load_guides()['MLJ39KR']


def codes(result):
    heat = result.get('heat') or result
    return [r['code'] for r in heat.get('reasons', [])]


def test_guides_are_manufacturer_evidence_and_keep_team_experiments_separate():
    guides = load_guides()
    assert {'BEF3WWQT', 'BEF3WBQT', 'MLJ39KR', 'MLJ39ER'} <= set(guides)
    for guide in guides.values():
        assert guide['source']['kind'] == 'manufacturer' and guide['source']['document_version']
        assert '서비스 실행 중 재검색하지 않는다' in guide['source']['retrieval']
    assert all(o['tier'] == 'TEAM_EXPERIMENT' for o in induction()['team_observations'])
    assert {row['category_id'] for row in induction()['usage_guide']} >= {'STIR_GRILL_PAN', 'STEW_FRY'}


def test_unsupported_model_is_reported_without_settings():
    rows = resolve_appliances(['catalog:BEF3WWQT', 'catalog:BEI3MQT'])
    assert [r['status'] for r in rows] == ['SUPPORTED', 'UNSUPPORTED_MODEL']
    task = SimpleNamespace(task_id='r:cook', recipe_id='r', instruction='팬에 양파를 넣고 볶는다.')
    result = plan_appliance_guidance([task], {'r:cook': {'action': 'COOK', 'source_step': 1}},
                                     [{'recipe_id': 'r', 'steps': [{'instruction': '양파를 볶는다.'}]}], ['catalog:BEI3MQT'])
    guidance = result['tasks']['r:cook']
    assert guidance['status'] == 'MANUAL_GUIDANCE' and codes(guidance) == ['MODEL_GUIDE_UNAVAILABLE']
    assert 'heat' not in guidance and guidance['unsupported_models'] == ['BEI3MQT']


def test_stir_fry_gets_official_range_as_ai_suggestion_and_manual_execution():
    result = stovetop_guidance('팬에 버터를 녹이고 양파를 볶는다.', induction(), '버터를 녹이고 양파를 볶는다.')
    assert result['status'] == 'AI_SUGGESTED'
    assert [(p['category_id'], p['level_min'], p['level_max']) for p in result['heat']['phases']] == [
        ('MELT', 2, 3), ('STIR_GRILL_PAN', 6, 8)]
    assert result['execution'] == {'type': 'MANUAL', 'device_command': None,
                                   'note': '사용자가 조작부에서 직접 설정합니다. 원격 가열 시작은 지원하지 않습니다.'}


def test_simmer_and_heat_change_are_manual_without_numbers():
    # Without an approved F16 similar-cooking rule (the approved case is in test_appliance_similar_rules_f16).
    simmer = stovetop_guidance('국물이 걸쭉해질 때까지 끓인다.', induction(), '걸쭉해질 때까지 끓인다.', similar_rules=())
    assert simmer['status'] == 'MANUAL_GUIDANCE' and not simmer['heat']['phases']
    assert 'USAGE_CATEGORY_NOT_IN_OFFICIAL_GUIDE' in codes(simmer)
    change = stovetop_guidance('물이 끓으면 무를 넣고 불을 줄여 끓인다.', induction(), '물이 끓으면 무를 넣고 불을 줄여 끓인다.')
    assert change['status'] == 'MANUAL_GUIDANCE' and 'SOURCE_HEAT_CHANGE_NOT_MAPPED' in codes(change)


def test_source_heat_word_conflict_downgrades_and_ai_heat_word_is_flagged():
    fry = stovetop_guidance('달군 기름에 닭을 넣고 중불로 튀긴다.', induction(), '중불로 튀긴다.')
    assert fry['status'] == 'MANUAL_GUIDANCE' and 'SOURCE_HEAT_WORD_CONFLICTS_WITH_USAGE_RANGE' in codes(fry)
    assert [n['code'] for n in fry['safety_notes']] == ['OIL_UNATTENDED']
    added = stovetop_guidance('팬을 중간불로 올리고 채소를 볶는다.', induction(), '채소를 볶는다.')
    assert added['heat']['ai_added_heat_words'] == ['중간불'] and added['heat']['source_heat_words'] == []
    assert 'AI_HEAT_WORD_NOT_IN_SOURCE' in codes(added)


def test_participles_and_batter_are_not_actions():
    assert stovetop_guidance('볶은 재료가 담긴 냄비에 물을 붓는다.', induction(), '') is None
    result = stovetop_guidance('튀김옷 묻힌 닭을 튀긴다.', induction(), '튀긴다.')
    assert [p['matched_text'] for p in result['heat']['phases']] == ['튀긴']


def test_blanching_uses_turbo_with_single_burner_condition():
    result = stovetop_guidance('끓는 물에 낙지를 살짝 데친다.', induction(), '끓는 물에 데친다.')
    phase = result['heat']['phases'][0]
    assert phase['level'] == 'TURBO' and phase['fallback_level'] == 9
    assert '단독 버너' in phase['conditions'][0]


def test_source_level_validated_and_out_of_range_or_forbidden_turbo_blocked():
    ok = stovetop_guidance('인덕션 7단에서 양파를 볶는다.', induction(), '인덕션 7단에서 볶는다.')
    assert ok['status'] == 'VALIDATED' and ok['heat']['source_level'] == 7
    out = stovetop_guidance('화력 12단으로 볶는다.', induction(), '화력 12단으로 볶는다.')
    assert out['status'] == 'BLOCKED' and 'LEVEL_OUT_OF_RANGE' in codes(out)
    turbo = stovetop_guidance('터보로 고기를 볶는다.', induction(), '터보로 볶는다.')
    assert turbo['status'] == 'BLOCKED' and 'TURBO_FORBIDDEN_FOR_STIR_GRILL' in codes(turbo)


def test_timer_limit_is_checked_per_level_and_time_is_not_scaled():
    long = stovetop_guidance('채소를 2시간 볶는다.', induction(), '채소를 2시간 볶는다.')
    assert long['timer']['max_minutes_at_level'] == 60 and long['timer']['status'] == 'BLOCKED'
    assert long['status'] == 'BLOCKED'
    short = stovetop_guidance('채소를 약 5분 볶는다.', induction(), '채소를 약 5분 볶는다.')
    assert short['timer']['status'] == 'AI_SUGGESTED' and short['timer']['source_time'] == {
        'minutes': 5.0, 'text': '약 5분', 'approximate': True}


def test_salmon_oven_200c_is_validated_and_mock_needs_user_confirmation():
    source = '접시에 볶은 야채를 담고, 200℃ 오븐에서 10분 정도 구운 연어를 담은 뒤 크림소스를 올린다.'
    result = oven_guidance('연어를 오븐용 그릇에 넣고 예열된 오븐에 넣어 굽는다.', source, oven(), 'MLJ39KR')
    assert result['temperature']['status'] == 'VALIDATED' and result['temperature']['value_c'] == 200
    assert result['time']['duration_sec'] == 600 and result['time']['status'] == 'MANUAL_GUIDANCE'
    assert result['status'] == 'MANUAL_GUIDANCE'
    assert [r['code'] for r in result['preheat']['reasons']] == ['PREHEAT_SOURCE_UNSPECIFIED', 'AI_PREHEAT_NOT_IN_SOURCE']
    assert result['accessories']['required'] == ['회전 유리접시']
    command = result['mock_command']
    assert command['transport'] == 'MOCK' and command['start_heating'] is False
    assert mock_send(command)['reason'] == 'USER_CONFIRMATION_REQUIRED'
    sent = mock_send(command, confirmed_fields=['duration_sec', 'preheat'])
    assert sent['accepted'] and sent['device_contacted'] is False and sent['heating_started'] is False
    assert mock_send({**command, 'start_heating': True}, ['duration_sec', 'preheat'])['accepted'] is False


def test_oven_unconfirmed_ambiguous_missing_and_unsupported_mode():
    unconfirmed = oven_guidance('오븐에서 굽는다.', '230℃ 오븐에서 15분 굽는다.', oven(), 'MLJ39KR')
    assert unconfirmed['temperature']['status'] == 'MANUAL_GUIDANCE' and unconfirmed['mock_command'] is None
    ambiguous = oven_guidance('오븐에서 굽는다.', '180℃에서 10분, 200℃에서 5분 굽는다.', oven(), 'MLJ39KR')
    assert ambiguous['status'] == 'MANUAL_GUIDANCE' and codes(ambiguous) == ['SOURCE_VALUES_AMBIGUOUS']
    missing = oven_guidance('오븐에서 굽는다.', '오븐에서 노릇하게 굽는다.', oven(), 'MLJ39KR')
    assert codes(missing) == ['SOURCE_TEMPERATURE_MISSING']
    steam = oven_guidance('오븐 스팀 기능으로 찐다.', '스팀 오븐에서 찐다.', oven(), 'MLJ39KR')
    assert steam['status'] == 'BLOCKED' and codes(steam) == ['MODE_UNSUPPORTED']


def test_generated_plan_attaches_guidance_without_changing_tasks():
    plain, _ = run_planning(request(), repository=Repository(), runtime=runtime())
    guided, _ = run_planning(request(appliance_ids=['catalog:BEF3WWQT']), repository=Repository(), runtime=runtime())
    assert guided.plan_status == plain.plan_status == 'READY'
    assert [t.model_dump() for t in guided.cooking_tasks] == [t.model_dump() for t in plain.cooking_tasks]
    analysis = guided.recipe_analysis[0]
    guidance = analysis['appliance_guidance']
    assert guidance['policy']['remote_heat_start'] is False and guidance['policy']['time_scaled_from_power'] is False
    cook = guidance['tasks']['unit-source:cook']
    assert cook['status'] == 'AI_SUGGESTED' and cook['heat']['phases'][0]['category_id'] == 'STIR_GRILL_PAN'
    assert analysis['tasks']['unit-source:cook']['appliance_guidance'] is cook
    assert 'appliance_guidance' not in plain.recipe_analysis[0]


def test_heat_noun_in_source_note_is_not_an_unmapped_action():
    text = '기름에 튀겨요. 원문에서 가열 온도와 시간을 확인할 수 없어 실조리 검수가 필요해요.'
    fry = stovetop_guidance(text, induction(), text)
    assert fry['heat']['status'] == 'AI_SUGGESTED' and 'unmapped_heat_verbs' not in fry['heat']
    assert [(p['category_id'], p['level_min'], p['level_max']) for p in fry['heat']['phases']] == [('STEW_FRY', 8, 9)]
    heated = stovetop_guidance('냄비를 가열한 뒤 튀긴다.', induction(), '냄비를 가열한 뒤 튀긴다.')
    assert heated['heat']['unmapped_heat_verbs'] == ['가열']


def test_warming_the_frying_oil_is_part_of_the_fry_phase():
    text = '튀김용 기름을 데우고 옷을 입힌 닭을 넣어 겉이 노릇해질 때까지 지켜보며 튀겨요.'
    fry = stovetop_guidance(text, induction(), text)
    assert fry['heat']['status'] == 'AI_SUGGESTED' and 'unmapped_heat_verbs' not in fry['heat']
    soup = stovetop_guidance('냄비에 물을 데워 두고 두부를 튀긴다.', induction(), '냄비에 물을 데워 두고 두부를 튀긴다.')
    assert soup['heat']['status'] == 'MANUAL_GUIDANCE'
    oil_only = stovetop_guidance('기름을 데워 둔다.', induction(), '기름을 데워 둔다.')
    assert oil_only['heat']['unmapped_heat_verbs'] == ['데워']

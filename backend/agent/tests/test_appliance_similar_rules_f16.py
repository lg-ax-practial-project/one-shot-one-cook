"""F16/F19: similar-cooking rules are used only after a person approves them; pending rules change nothing."""
import json

import pytest

from agent.planning.appliance.guidance import (SIMILAR_RULES, approved_similar_rules, induction_level_choices,
                                               load_guides, stovetop_guidance)

CURRY = '풀어 둔 카레를 냄비에 붓고 걸쭉해질 때까지 저으며 끓인다.'


def induction():
    return load_guides()['BEF3WWQT']


def approved(tmp_path, **changes):
    raw = json.loads(SIMILAR_RULES.read_text(encoding='utf-8'))
    for rule in raw['rules']:
        rule['approval'] = {'status': 'APPROVED', 'approved_by': 'test-reviewer', 'approved_on': '2026-12-17'}
        rule.update(changes)
    path = tmp_path / 'rules.json'
    path.write_text(json.dumps(raw, ensure_ascii=False), encoding='utf-8')
    approved_similar_rules.cache_clear()
    return approved_similar_rules(str(path))


def test_bundled_table_approves_only_the_thick_simmer_rule():
    """12/18 김민 approved induction-thick-simmer for the curry demo; the other rules stay pending."""
    approved_similar_rules.cache_clear()
    assert [rule['rule_id'] for rule in approved_similar_rules()] == ['induction-thick-simmer']
    raw = json.loads(SIMILAR_RULES.read_text(encoding='utf-8'))
    fields = {'rule_id', 'models', 'source_action', 'official_category', 'supported_range', 'start_setting',
              'evidence', 'exclusions', 'verification_status', 'approval'}
    for rule in raw['rules']:
        assert fields <= set(rule) and rule['start_setting'] is None
        expected = 'APPROVED' if rule['rule_id'] == 'induction-thick-simmer' else 'PENDING'
        assert rule['approval']['status'] == expected
    [phase] = stovetop_guidance(CURRY, induction(), CURRY)['heat']['phases']
    assert (phase['rule_id'], phase['level_min'], phase['level_max']) == ('induction-thick-simmer', 4, 7)
    soup = '멸치 육수를 끓인다.'
    assert stovetop_guidance(soup, induction(), soup)['heat']['status'] == 'MANUAL_GUIDANCE'


def test_approved_rule_gives_the_official_category_range_not_a_value(tmp_path):
    rules = approved(tmp_path)
    result = stovetop_guidance(CURRY, induction(), CURRY, similar_rules=rules)
    heat = result['heat']
    assert heat['status'] == 'AI_SUGGESTED'
    [phase] = heat['phases']
    assert (phase['category_id'], phase['level_min'], phase['level_max']) == ('PORRIDGE_SOUP', 4, 7)
    assert phase['origin'] == 'APPROVED_SIMILAR_RULE' and phase['rule_id'] == 'induction-thick-simmer'
    assert 'level' not in phase and 'TURBO' not in json.dumps(phase)
    bundle = {'tasks': {'r:t5': {**result, 'model_code': 'BEF3WWQT'}}}
    choice = induction_level_choices(bundle, {'catalog:BEF3WWQT': True})['r:t5']
    assert choice['origin'] == 'APPROVED_SIMILAR_RULE' and choice['allowed_levels'] == [4, 5, 6, 7]


def test_rule_without_reviewer_or_with_a_start_value_is_not_used(tmp_path):
    assert approved(tmp_path, approval={'status': 'APPROVED', 'approved_by': None, 'approved_on': None}) == ()
    assert approved(tmp_path, start_setting=6) == ()


@pytest.mark.parametrize('text', ['달군 기름에 닭을 넣고 튀긴다.', '팬에 양파를 볶는다.'])
def test_official_categories_keep_priority(tmp_path, text):
    rules = approved(tmp_path)
    result = stovetop_guidance(text, induction(), text, similar_rules=rules)
    assert all(p.get('origin') is None for p in result['heat']['phases'])


def test_conflicting_rules_keep_manual_guidance(tmp_path):
    rules = approved(tmp_path)
    text = '카레 국물이 끓으면 불을 유지하며 걸쭉하게 끓인다.'  # thick simmer and soup boil both match
    result = stovetop_guidance(text, induction(), text, similar_rules=rules)
    assert result['heat']['status'] == 'MANUAL_GUIDANCE'


def test_f16_review_live_curry_steps_and_narrowed_braise(tmp_path):
    """MF-8-v3 live plan (BEF3WBQT): the reduce step matched two rules and fell back to manual; "조리" matched braise."""
    rules = approved(tmp_path)
    reduce_step = '국물이 되직해질 때까지 끓여 졸인 뒤 우유를 붓고 소금과 준비한 후춧가루로 간을 맞추세요.'
    [phase] = stovetop_guidance(reduce_step, induction(), reduce_step, similar_rules=rules)['heat']['phases']
    assert phase['rule_id'] == 'induction-thick-simmer'
    # a plain boil with water and no thick sauce stays manual (no rule; BOIL_BLANCH needs turbo, never automatic)
    boil = '볶은 재료가 든 냄비에 완두콩을 넣고 물을 자작하게 부은 뒤 끓이세요.'
    assert stovetop_guidance(boil, induction(), boil, similar_rules=rules)['heat']['status'] == 'MANUAL_GUIDANCE'
    # braise: the general verb 조리하다 no longer matches; a real braise still does
    braise = [r for r in rules if r['rule_id'] == 'induction-braise-reduce']
    general = '냄비에 재료를 넣고 조리하세요.'
    result = stovetop_guidance(general, induction(), general, similar_rules=braise)
    assert result is None or not result['heat']['phases']
    real = '감자를 넣고 간장 양념이 졸아들 때까지 조린다.'
    [phase] = stovetop_guidance(real, induction(), real, similar_rules=braise)['heat']['phases']
    assert phase['rule_id'] == 'induction-braise-reduce'

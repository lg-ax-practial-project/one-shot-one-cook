"""Pure checks of the role/popularity loader (no DB, no network)."""
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
from load_recommendation_data import (collect, guarded_connection, normalize, popularity_template,  # noqa: E402
                                      role_rows, validate_popularity)
from agent.recommendation.labels import content_hash  # noqa: E402


def recipes():
    r = {'recipe_id': 'R1', 'dish_id': 'D1', 'version': 1, 'title': '감자볶음', 'steps': [{'instruction': '볶는다'}],
         'ingredients': [{'key': 'p', 'name': '감자'}, {'key': 's', 'name': '소금'}]}
    return {'R1': r}


def labels(**change):
    r = recipes()['R1']
    result = {'recipe_id': 'R1', 'recipe_version': 1, 'recipe_content_hash': content_hash(r), 'label_version': 'v1',
              'ingredients': [{'ingredient_key': 'p', 'role': 'MAIN', 'is_required': True, 'reason': '주재료'},
                              {'ingredient_key': 's', 'role': 'SEASONING', 'is_required': False, 'reason': '간'}]}
    result.update(change)
    return {'results': [result]}


def test_role_rows_validate_identity_and_never_self_verify_llm():
    rows = role_rows(labels(), recipes(), source='LLM')
    assert [r['role'] for r in rows] == ['MAIN', 'SEASONING'] and not any(r['role_verified'] for r in rows)
    human = role_rows({'recipes': labels()['results'], 'independently_labeled': True}, recipes(), source='MANUAL')
    assert all(r['role_verified'] for r in human)
    with pytest.raises(ValueError):
        role_rows(labels(recipe_content_hash='0' * 64), recipes(), source='LLM')
    with pytest.raises(ValueError):
        role_rows(labels(recipe_id='R9'), recipes(), source='LLM')


def test_popularity_is_anchor_indexed_log_scaled_and_missing_data_is_never_measured():
    recipes = {'A': {'dish_id': 'D1', 'title': '감자볶음'}, 'B': {'dish_id': 'D2', 'title': '김치전'},
               'C': {'dish_id': 'D3', 'title': '감자  볶음'}, 'E': {'dish_id': 'D4', 'title': '호박전'}}
    terms = popularity_template(recipes)
    assert [t['menu_ids'] for t in terms if t['search_terms'] == ['감자 볶음']] == [['D3']]
    ids = {t['search_terms'][0]: t['term_id'] for t in terms}
    def transport(body):
        data = {'카레': [50, 50], ids['감자볶음']: [25, 25], ids['김치전']: [], ids['감자 볶음']: [100, 100], ids['호박전']: [0, 0]}
        return {'results': [{'title': g['groupName'], 'data': [{'ratio': v} for v in data[g['groupName']]]}
                            for g in body['keywordGroups']]}
    raw = collect(terms, anchor='카레', start='2025-12-01', end='2026-11-30', region='KR', transport=transport)
    rows = normalize(raw, terms)
    by = {r['menu_id']: r for r in rows}
    assert by['D3']['score'] == 100 and 0 < by['D1']['score'] < 100 and by['D1']['raw_data']['index'] == 50
    assert by['D2']['status'] == by['D4']['status'] == 'INSUFFICIENT_DATA' and by['D2']['score'] is None
    assert validate_popularity(rows, {'D1', 'D2', 'D3', 'D4'})['measured'] == 2
    assert collect(terms, anchor='카레', start='2025-12-01', end='2026-11-30', region='KR',
                   transport=lambda body: 1 / 0, previous=raw) is raw  # resume: nothing requested again
    with pytest.raises(ValueError):
        validate_popularity(rows, {'D1'})
    with pytest.raises(ValueError):
        validate_popularity([{**by['D2'], 'score': 10}], {'D2'})


def test_non_local_database_requires_cp1_flag():
    with pytest.raises(SystemExit):
        guarded_connection('postgresql://user@db.example.com/oneshot', cp1_approved=False)

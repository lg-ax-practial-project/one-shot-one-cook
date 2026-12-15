"""Hotfix v4 T1: the environment check names what is missing or malformed and never prints a secret."""
from playground.env_check import lines, report


def test_missing_and_malformed_settings_are_named_without_secrets():
    env = {'OPENAI_API_KEY': 'sk-secret-value', 'PLANNING_LLM_MODEL': 'GPT-6.1 Terra',
           'DATABASE_URL': 'postgresql://user:pw@host/db'}
    rows = {r['name']: r for r in report(env)}
    assert rows['OPENAI_API_KEY']['status'] == 'SET' and rows['OPENAI_API_KEY']['value'] is None
    assert rows['PLANNING_LLM_MODEL']['status'] == 'INVALID_FORMAT' and 'gpt-6.1-terra' in rows['PLANNING_LLM_MODEL']['fix']
    assert rows['REFERENCE_VIDEO_MODEL']['status'] == 'MISSING'
    assert 'REFERENCE_VIDEO_MODEL=gemini-3.5-flash-lite' in rows['REFERENCE_VIDEO_MODEL']['fix']
    assert '다른 경로는 그대로' in rows['REFERENCE_VIDEO_MODEL']['fix']
    assert rows['RECOGNITION_VISION_MODEL'] == {**rows['RECOGNITION_VISION_MODEL'], 'status': 'DEFAULT', 'value': 'gpt-4.1-mini'}
    text = '\n'.join(lines(report(env)))
    assert 'sk-secret-value' not in text and 'pw@host' not in text and 'postgresql' not in text


def test_team_values_pass():
    env = {'PLANNING_LLM_MODEL': 'gpt-6.1-terra', 'REFERENCE_VIDEO_MODEL': 'gemini-3.5-flash-lite'}
    rows = {r['name']: r for r in report(env)}
    assert rows['PLANNING_LLM_MODEL']['status'] == 'SET' and not rows['PLANNING_LLM_MODEL']['fix']
    assert rows['REFERENCE_VIDEO_MODEL']['status'] == 'SET'


def test_database_parts_count_as_a_database_setting():
    env = {'DB_HOST': 'h', 'DB_NAME': 'n', 'DB_USER': 'u', 'DB_PASSWORD': 'secret-pw'}
    row = next(r for r in report(env) if r['name'] == 'DATABASE_URL')
    assert row['status'] == 'SET' and row['value'] is None
    assert 'secret-pw' not in '\n'.join(lines(report(env)))

"""G15 (D-008, D3 TC-E2E-04): first photo + at most 2 consecutive retakes, then the user is asked.

Pins the default behaviour of the existing Cooking photo-check rules without changing them: the
COOKING_RETAKE_LIMIT default (3) counts photo attempts, so 3 = first photo + 2 retakes.
"""
from agent.cooking.check_rules import retake_limit
from agent.tests.test_cooking_vision import adapter, boiling, check


def test_default_limit_counts_first_photo_plus_two_retakes(monkeypatch):
    monkeypatch.delenv('COOKING_RETAKE_LIMIT', raising=False)
    assert retake_limit() == 3
    a = adapter('F1', 'blur'); wait = boiling(a)
    first = check(a, wait)['check_result']           # first photo (poor) -> retake 1 requested
    assert first['recommended_action'] == 'RETAKE' and first['consecutive_retakes'] == 1
    second = check(a, wait)['check_result']          # retake 1 (poor) -> retake 2 requested
    assert second['recommended_action'] == 'RETAKE' and second['consecutive_retakes'] == 2
    third = check(a, wait)['check_result']           # retake 2 (poor) -> no 3rd retake: ask the user
    assert third['recommended_action'] == 'ASK_USER' and third['assessment'] == 'UNCERTAIN'
    assert third['user_confirmation_required'] is True

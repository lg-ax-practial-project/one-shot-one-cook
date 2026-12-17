"""F01/F02: valid Vision answers from Issue #73 must not become PROVIDER_RESPONSE_INVALID (no API calls)."""
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from agent.recognition.errors import RecognitionPermanentError
from agent.recognition.validator import finalize_observation

FIXTURES = json.loads((Path(__file__).parent / "fixtures" / "issue73_vision_observations.json").read_text("utf-8"))


def raw(name, **changes):
    return {**json.loads(json.dumps(FIXTURES[name])), **changes}


def test_nonfood_photo_is_not_ingredient_not_retake():
    result = finalize_observation(raw("nonfood_lamp"))
    assert result.status == "NOT_INGREDIENT" and result.retake.reason_code == "NOT_INGREDIENT"
    assert not result.ingredients and "식재료" in result.retake.reason


def test_nonfood_with_unidentifiable_is_not_ingredient():
    result = finalize_observation(raw("nonfood_unidentifiable"))
    assert result.status == "NOT_INGREDIENT" and result.retake.reason_code == "NOT_INGREDIENT"


def test_partial_ingredients_with_retake_suggestion_keeps_what_was_seen():
    result = finalize_observation(raw("blurry_hand_with_ingredients"))
    assert result.status == "SUCCESS" and result.retake is None
    assert [x.name for x in result.ingredients] == ["당근", "대파", "양파"]
    assert [x.name for x in result.uncertain_ingredients] == ["버섯"]


def test_mostly_unreadable_with_retake_suggestion_is_quality_retake():
    result = finalize_observation(raw("blurry_hand_with_ingredients", ingredients=[{"name": "당근"}],
        uncertain_ingredients=[{"name": "버섯", "reason": "흐림"}, {"name": "대파", "reason": "흐림"}]))
    assert result.status == "RETAKE_REQUIRED" and result.retake.reason_code == "BLUR"


def test_blurry_photo_where_nonfood_cannot_be_judged_is_quality_retake():
    # Retake counting applies only to a real photo-quality problem; this one is.
    result = finalize_observation(raw("nonfood_lamp", quality_issues=["NOT_INGREDIENT", "BLUR"], analysis_possible=False))
    assert result.status == "RETAKE_REQUIRED" and result.retake.reason_code == "BLUR"


@pytest.mark.parametrize("name,changes", [
    ("nonfood_lamp", {"ingredients": [{"name": "감자"}], "has_ingredients": True}),   # "no food" next to an ingredient
    ("nonfood_lamp", {"uncertain_ingredients": [{"name": "감자", "reason": "가림"}]}),
    ("blurry_hand_with_ingredients", {"has_ingredients": False}),
    ("blurry_hand_with_ingredients", {"uncertain_ingredients": [{"name": "당근", "reason": "가림"}]}),
    ("blurry_hand_with_ingredients", {"proposed_status": "SUCCESS"}),                 # success with a retake
    ("blurry_hand_with_ingredients", {"proposed_status": "RETAKE_REQUIRED", "retake": None, "quality_issues": []}),
    ("nonfood_lamp", {"proposed_status": "SUCCESS", "quality_issues": [], "has_ingredients": True}),
])
def test_real_contradictions_still_fail(name, changes):
    with pytest.raises((RecognitionPermanentError, ValidationError)):
        finalize_observation(raw(name, **changes))

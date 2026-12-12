"""Synthetic catalog data only. No connection to a shared database."""

from io import BytesIO
from zipfile import ZipFile

import pytest

from scripts.restore_mf_servings import load_export, recovery_row


def source_zip(servings="4인분", copies=1):
    payload = BytesIO()
    with ZipFile(payload, "w") as z:
        z.writestr(
            "data/recipes.csv",
            "\ufeffrecipe_key,source,source_recipe_id,name,servings\n"
            + f"MF-100,농정원,100,시험 요리,{servings}\n" * copies,
        )
        z.writestr("data/recipe_ingredients.csv", "recipe_key,name,amount_text\nMF-100,감자,2개\n")
        z.writestr("data/recipe_steps.csv", "recipe_key,step_no,instruction\nMF-100,1,익힌다\n")
    return payload


@pytest.fixture
def row():
    return {
        "family_key": "MF-100", "recipe_id": "MF-100-v1", "has_newer": False,
        "title": "시험 요리", "recipe_title": "시험 요리",
        "stage_source": "농정원", "stage_id": "100", "servings_source": "원본",
        "source": {"name": "농정원", "source_recipe_id": "100"},
        "base_servings": 4, "scaling_mode": "고정", "content_hash": None, "checked_on": None,
        "ingredients": [{"name": "감자", "amount_text": "2개"}], "steps": [{"instruction": "익힌다"}],
    }


def test_restores_korean_suffix_and_keeps_evidence(row):
    change = recovery_row(row, load_export(source_zip()), "a" * 64)
    assert change["servings"] == 4
    evidence = change["evidence"].obj
    assert evidence["scaling_mode"] == "고정"
    assert evidence["servings_evidence"]["servings_text"] == "4인분"
    assert evidence["servings_evidence"]["previous_recipe_id"] == row["recipe_id"]


@pytest.mark.parametrize("raw", ["", "2인분", "4~6인분", "약 4인분", "0인분"])
def test_ambiguous_or_conflicting_source_is_rejected(row, raw):
    with pytest.raises(ValueError, match="serving evidence"):
        recovery_row(row, load_export(source_zip(raw)), "a" * 64)


@pytest.mark.parametrize("conflict", [
    {"has_newer": True}, {"stage_id": "101"}, {"servings_source": "기본값"},
    {"ingredients": [{"name": "감자", "amount_text": "1개"}]}, {"steps": []},
    {"scaling_mode": None}, {"content_hash": "b" * 64},
])
def test_conflicting_recipe_is_rejected(row, conflict):
    with pytest.raises(ValueError):
        recovery_row({**row, **conflict}, load_export(source_zip()), "a" * 64)


def test_duplicate_source_is_rejected():
    with pytest.raises(ValueError, match="Duplicate recipe key"):
        load_export(source_zip(copies=2))

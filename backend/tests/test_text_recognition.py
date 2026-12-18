import pytest

from app.core import config
from app.repositories.db import Failure
from app.services import text_recognition
from tests.test_contract import api  # noqa: F401  (pytest fixture reuse)


def row(recipe_id, version=1):
    return {"recipe_id": recipe_id, "version": version, "dish_id": "d", "title": recipe_id + " 제목",
            "dish_name": "요리", "verification": "imported", "ingredients": [], "steps": [{"seq": 1}],
            "source": {}}


def candidate(recipe_id, version=1):
    return {"recipe_id": recipe_id, "recipe_version": version, "menu_name": recipe_id,
            "matched_ingredients": ["닭고기"], "additional_ingredients": []}


@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setattr(config, "TEXT_RECOGNITION_ENABLED", True)


def flow(result, *, decision="NO_FALLBACK", menu=None, reason=None):
    return {"recognition": result, "decision": decision, "menu": menu, "decision_reason": reason}


def recognize(text, result, rows=None):
    return text_recognition.recognize(
        text, runner=lambda t: flow(result), originals=lambda ids: rows if rows is not None else {i: row(i) for i in ids}
    )


def test_off_by_default_so_the_app_keeps_title_search():
    assert config.TEXT_RECOGNITION_ENABLED is False
    with pytest.raises(Failure) as exc:
        text_recognition.recognize("닭고기로 안 매운 요리", runner=lambda t: pytest.fail("called"))
    assert exc.value.code == "FEATURE_DISABLED"


def test_candidates_become_catalog_recipes_in_recognition_order(enabled):
    out = recognize("닭고기로 안 매운 요리 추천해줘", {"status": "CANDIDATES", "issues": [],
                    "candidates": [candidate("b"), candidate("a")]})
    assert out["status"] == "CANDIDATES"
    assert [i["recipe_id"] for i in out["items"]] == ["b", "a"]
    assert out["items"][0]["matched_ingredients"] == ["닭고기"]
    assert "version" not in out["items"][0] and out["message"] is None


def test_changed_or_missing_recipe_is_not_offered(enabled):
    out = recognize("두부 애호박", {"status": "CANDIDATES", "issues": [],
                    "candidates": [candidate("a"), candidate("b", version=2)]}, rows={"b": row("b", 1)})
    assert out["items"] == [] and out["status"] == "NO_MATCH"


@pytest.mark.parametrize("issue", ["RECOMMENDATION_DETAILS_REQUIRED", "UNRELATED_INPUT", "TEXT_INTENT_UNAVAILABLE"])
def test_limited_input_gets_guidance_instead_of_results(enabled, issue):
    out = recognize("아무거나", {"status": "LIMITED", "issues": [issue], "candidates": []})
    assert out["status"] == "LIMITED" and out["items"] == []
    assert out["message"] == text_recognition.MESSAGES[issue]


def test_unknown_menu_is_no_match_for_external_search(enabled):
    out = recognize("마라샹궈 만들고 싶어", {"status": "NO_MATCH", "issues": [], "candidates": []})
    assert out["status"] == "NO_MATCH" and out["message"] is None


def test_allergy_unconfirmed_recipes_keep_a_safety_notice(enabled):
    out = recognize("땅콩 알레르기 있는데 닭고기 요리", {"status": "CANDIDATES", "issues": ["ALLERGY_CHECK_REQUIRED"],
                    "candidates": [candidate("a")]})
    assert out["safety_notice"] == text_recognition.ALLERGY_NOTICE


def test_blank_text_is_rejected(enabled):
    with pytest.raises(Failure) as exc:
        recognize("   ", {"status": "NO_MATCH", "issues": [], "candidates": []})
    assert exc.value.code == "INVALID_INPUT"


def test_endpoint_requires_the_feature_flag(api):  # noqa: F811
    response = api.post("/v1/recognitions/text", json={"text": "닭고기 요리"})
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "FEATURE_DISABLED"


def test_endpoint_returns_recognized_recipes(api, enabled, monkeypatch):  # noqa: F811
    monkeypatch.setattr(text_recognition, "_run", lambda t: flow(
        {"status": "CANDIDATES", "issues": [], "candidates": [candidate("a")]},
        decision="DB_MATCH", menu="닭고기 요리", reason="IDENTICAL_DB_MENU",
    ))
    monkeypatch.setattr(text_recognition, "_originals", lambda ids: {i: row(i) for i in ids})
    response = api.post("/v1/recognitions/text", json={"text": " 닭고기로 안 매운 요리 "})
    assert response.status_code == 200
    assert {k: response.json()[k] for k in ("decision", "menu", "decision_reason")} == {
        "decision": "DB_MATCH", "menu": "닭고기 요리", "decision_reason": "IDENTICAL_DB_MENU",
    }
    assert [i["recipe_id"] for i in response.json()["items"]] == ["a"]
    assert api.post("/v1/recognitions/text", json={"text": "x" * 201}).status_code == 422


def test_sentence_naming_an_unregistered_menu_offers_the_web_search(enabled):
    """P0 TASK 2: "마라샹궈 만드는 법 알려줘" names one menu the catalog lacks. The search still runs only after the
    user's consent in the app (allow_external stays False here)."""
    out = text_recognition.recognize(
        "마라샹궈 만드는 법 알려줘",
        runner=lambda t: flow({"status": "NO_MATCH", "issues": [], "candidates": []}, menu="마라샹궈",
                              reason="EXTERNAL_SEARCH_DISABLED"),
        originals=lambda ids: {})
    assert out["web_search_available"] is True and out["menu"] == "마라샹궈"
    other = text_recognition.recognize(
        "닭고기 요리", runner=lambda t: flow({"status": "NO_MATCH", "issues": [], "candidates": []},
                                         reason="NOT_A_SPECIFIC_MENU"), originals=lambda ids: {})
    assert other["web_search_available"] is False

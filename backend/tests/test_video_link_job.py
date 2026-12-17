"""Shared link → Worker → Agent video identity (faked). No external call."""
import agent.entrypoints as entrypoints
from agent.recognition.video_link import VideoLinkError
from app.core import config
from app.workers.jobs import process
from tests.test_contract import api, post  # noqa: F401  (fixture reuse)

LINK = {"kind": "link", "url": "https://www.youtube.com/watch?v=LNE6AgxoMfo"}


def submit(api):
    accepted = post(api, "/v1/menu-recognitions", LINK).json()
    process.run("user_demo_01", accepted["job_id"], 0)
    return api.get(f"/v1/jobs/{accepted['job_id']}").json()


def test_link_returns_same_identity_menus_for_the_user_to_choose(api, monkeypatch):
    monkeypatch.setattr(config, "VIDEO_LINK_RECOGNITION_ENABLED", True)
    calls = []

    def recognize(data, **options):
        calls.append((data, options))
        return {"identity": {"menu_name": "치킨 가라아게 카레"}, "notice": "DB 레시피는 다를 수 있어요.",
                "db_lookup": {"status": "CANDIDATES", "lookup_basis": "COMPONENT_DISHES", "candidates": [
                    {"recipe_id": "karaage-1", "recipe_version": 1, "menu_name": "치킨 가라아게"},
                    {"recipe_id": "MF-8-v1", "recipe_version": 1, "menu_name": "카레라이스"}]}}

    monkeypatch.setattr(entrypoints, "run_video_link_recognition", recognize)
    job = submit(api)
    assert calls == [({"url": LINK["url"]}, {"extract_recipe": True})] and job["status"] == "completed"
    result = job["result"]
    assert result["dish_name"] == "치킨 가라아게 카레" and result["next_action"] == "confirm_menu"
    assert result["recipe_ids"] == ["karaage-1", "MF-8-v1"] and result["lookup_basis"] == "COMPONENT_DISHES"
    assert [c["title"] for c in result["candidates"]] == ["치킨 가라아게", "카레라이스"]
    assert result["notice"]


def test_link_failure_is_reported_once_without_retry(api, monkeypatch):
    monkeypatch.setattr(config, "VIDEO_LINK_RECOGNITION_ENABLED", True)
    calls = []

    def fail(data, **options):
        calls.append(data)
        raise VideoLinkError("VIDEO_IDENTITY_UNCONFIRMED", api_counts={"gemini_calls": 1})

    monkeypatch.setattr(entrypoints, "run_video_link_recognition", fail)
    job = submit(api)
    assert len(calls) == 1 and job["status"] == "failed"
    assert job["error"]["code"] == "VIDEO_IDENTITY_UNCONFIRMED"


def test_link_keeps_the_existing_fixture_path_when_disabled(api, monkeypatch):
    monkeypatch.setattr(config, "VIDEO_LINK_RECOGNITION_ENABLED", False)
    monkeypatch.setattr(entrypoints, "run_video_link_recognition", lambda data, **o: (_ for _ in ()).throw(AssertionError))
    job = submit(api)
    assert job["status"] == "completed" and job["result"]["source"] == "fixture"


def test_link_is_refused_outside_local_when_analysis_is_off(api, monkeypatch):
    # PR #130 backend review: on dev the fixture would answer every link with the sample curry.
    monkeypatch.setattr(config, "VIDEO_LINK_RECOGNITION_ENABLED", False)
    monkeypatch.setattr(config, "ENV", "dev")
    response = post(api, "/v1/menu-recognitions", LINK)
    assert response.status_code == 503 and response.json()["error"]["code"] == "FEATURE_DISABLED"


def video_source(recipe_id="ext-0123456789abcdef"):
    """The Agent shared_video planning_source shape (agent/reference_video/video_recipe.video_recipe_source)."""
    return {
        "recipe_id": recipe_id, "version": 1, "title": "치킨 가라아게", "base_servings": None,
        "ingredients": [{"key": "ing-1", "name": "닭다리살", "amount_text": "300g", "group": "영상 재료"},
                        {"key": "ing-2", "name": "간장", "amount_text": "", "group": "영상 재료"}],
        "steps": [{"seq": 1, "instruction": "닭다리살을 한입 크기로 자른다"},
                  {"seq": 2, "instruction": "간장에 재운 뒤 튀긴다 (영상: 중불)"}],
        "source": {"kind": "shared_video", "schema_version": "external-recipe/v1", "url": LINK["url"],
                   "page_title": "가라아게 만들기", "retrieved_at": "2026-12-17T06:00:00+00:00",
                   "content_sha256": "a" * 64, "db_registered": False, "human_reviewed": False,
                   "revision_semantics": "external_snapshot_not_db_version", "servings_origin": "UNKNOWN",
                   "step_times": [{"seq": 1, "video_start_sec": 10, "video_end_sec": 40},
                                  {"seq": 2, "video_start_sec": 40, "video_end_sec": 90}],
                   "video_duration_sec": 300},
        "verification": "external_unreviewed",
    }


def found_with(recipe):
    return lambda data, **options: {
        "identity": {"menu_name": "치킨 가라아게"}, "notice": "DB 레시피는 다를 수 있어요.",
        "db_lookup": {"status": "NO_MATCH", "candidates": []}, "video_recipe": recipe}


def test_video_recipe_is_shown_and_kept_on_the_users_account(api, monkeypatch):
    monkeypatch.setattr(config, "VIDEO_LINK_RECOGNITION_ENABLED", True)
    source = video_source()
    monkeypatch.setattr(entrypoints, "run_video_link_recognition",
                        found_with({"origin": "shared_video", "planning_source": source, "report": {"issues": []}}))
    job = submit(api)
    result = job["result"]
    assert job["status"] == "completed" and result["next_action"] == "confirm_menu"
    assert result["external_recipe_id"] == source["recipe_id"]
    recipe = result["video_recipe"]
    assert recipe["found"] and recipe["origin"] == "shared_video" and recipe["title"] == "치킨 가라아게"
    assert recipe["source_url"] == LINK["url"] and recipe["source_title"] == "가라아게 만들기"
    assert recipe["ingredients"] == [{"name": "닭다리살", "amount_text": "300g"}, {"name": "간장", "amount_text": ""}]
    assert [s["video_start_sec"] for s in recipe["steps"]] == [10, 40]
    saved = api.get("/v1/external-recipes").json()["items"]
    assert [(i["recipe_id"], i["origin"]) for i in saved] == [(source["recipe_id"], "video")]


def test_video_recipe_starts_a_detailed_session(api, monkeypatch):
    monkeypatch.setattr(config, "VIDEO_LINK_RECOGNITION_ENABLED", True)
    monkeypatch.setattr(config, "DETAILED_PLANNING_ENABLED", True)
    source = video_source()
    monkeypatch.setattr(entrypoints, "run_video_link_recognition",
                        found_with({"origin": "shared_video", "planning_source": source, "report": {}}))
    submit(api)
    created = post(api, "/v1/sessions", {"recipe_ids": [source["recipe_id"]], "servings": 2,
                                         "guide_mode": "detailed", "auto_generate": True,
                                         "appliance_ids": []})
    assert created.status_code == 202, created.text
    session = api.get(f"/v1/sessions/{created.json()['session_id']}").json()
    [shown] = session["external_sources"]
    # The app labels the plan source by this origin ("영상 레시피 출처", not the web one).
    assert (shown["recipe_id"], shown["origin"]) == (source["recipe_id"], "video")


def test_no_video_recipe_keeps_the_menu_result_without_an_id(api, monkeypatch):
    monkeypatch.setattr(config, "VIDEO_LINK_RECOGNITION_ENABLED", True)
    monkeypatch.setattr(entrypoints, "run_video_link_recognition", found_with(
        {"origin": None, "planning_source": None, "report": {"issues": ["STEPS_INSUFFICIENT"]}}))
    result = submit(api)["result"]
    assert result["video_recipe"] == {**result["video_recipe"], "found": False, "issues": ["STEPS_INSUFFICIENT"]}
    assert result["external_recipe_id"] is None and result["next_action"] == "search_by_name"
    assert api.get("/v1/external-recipes").json()["items"] == []

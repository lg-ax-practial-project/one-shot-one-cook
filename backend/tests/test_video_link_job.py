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

    def recognize(data):
        calls.append(data)
        return {"identity": {"menu_name": "치킨 가라아게 카레"}, "notice": "DB 레시피는 다를 수 있어요.",
                "db_lookup": {"status": "CANDIDATES", "lookup_basis": "COMPONENT_DISHES", "candidates": [
                    {"recipe_id": "karaage-1", "recipe_version": 1, "menu_name": "치킨 가라아게"},
                    {"recipe_id": "MF-8-v1", "recipe_version": 1, "menu_name": "카레라이스"}]}}

    monkeypatch.setattr(entrypoints, "run_video_link_recognition", recognize)
    job = submit(api)
    assert calls == [{"url": LINK["url"]}] and job["status"] == "completed"
    result = job["result"]
    assert result["dish_name"] == "치킨 가라아게 카레" and result["next_action"] == "confirm_menu"
    assert result["recipe_ids"] == ["karaage-1", "MF-8-v1"] and result["lookup_basis"] == "COMPONENT_DISHES"
    assert [c["title"] for c in result["candidates"]] == ["치킨 가라아게", "카레라이스"]
    assert result["notice"]


def test_link_failure_is_reported_once_without_retry(api, monkeypatch):
    monkeypatch.setattr(config, "VIDEO_LINK_RECOGNITION_ENABLED", True)
    calls = []

    def fail(data):
        calls.append(data)
        raise VideoLinkError("VIDEO_IDENTITY_UNCONFIRMED", api_counts={"gemini_calls": 1})

    monkeypatch.setattr(entrypoints, "run_video_link_recognition", fail)
    job = submit(api)
    assert len(calls) == 1 and job["status"] == "failed"
    assert job["error"]["code"] == "VIDEO_IDENTITY_UNCONFIRMED"


def test_link_keeps_the_existing_fixture_path_when_disabled(api, monkeypatch):
    monkeypatch.setattr(config, "VIDEO_LINK_RECOGNITION_ENABLED", False)
    monkeypatch.setattr(entrypoints, "run_video_link_recognition", lambda data: (_ for _ in ()).throw(AssertionError))
    job = submit(api)
    assert job["status"] == "completed" and job["result"]["source"] == "fixture"


def test_link_is_refused_outside_local_when_analysis_is_off(api, monkeypatch):
    # PR #130 backend review: on dev the fixture would answer every link with the sample curry.
    monkeypatch.setattr(config, "VIDEO_LINK_RECOGNITION_ENABLED", False)
    monkeypatch.setattr(config, "ENV", "dev")
    response = post(api, "/v1/menu-recognitions", LINK)
    assert response.status_code == 503 and response.json()["error"]["code"] == "FEATURE_DISABLED"

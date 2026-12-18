"""Reference video → per-step scenes for an Agent cooking session (fake YouTube/Gemini, no external call)."""
import hashlib
from types import SimpleNamespace
from uuid import uuid4

from agent.reference_video.analysis import reference_from_recipe
from app.services import video_links
from app.workers.jobs import process
from tests.test_agent_cooking import generated, planned_session  # noqa: F401  (fixture reuse)
from tests.test_contract import api, post  # noqa: F401  (fixture reuse)

URL = "https://www.youtube.com/watch?v=abcdefghijk"


def fake_analysis(recipe, start=30, end=95):
    reference = reference_from_recipe(recipe)
    return {"recipe_id": recipe["recipe_id"], "recipe_version": recipe["version"],
            "recipe_fingerprint": hashlib.sha256(reference.model_dump_json().encode()).hexdigest(),
            "schema_version": "reference-video-map/v1.2", "prompt_version": "x", "model": "fake", "cache_key": "k",
            "video": {"video_id": "abcdefghijk", "url": URL},
            "step_map": [{"recipe_step_id": "step-1", "video_start_sec": start, "video_end_sec": end, "evidence": "볶는 장면"},
                         {"recipe_step_id": "step-2", "video_start_sec": None, "video_end_sec": None,
                          "evidence": "대응 장면 미확인"}],
            # G02 (reference-video-map/v1.3): what each scene shows; the cutting and the stir-fry task of step 1 each
            # get their own scene instead of sharing the stir-fry segment.
            "observation": {"video_steps": [
                scene("v1", 10, 30, ["cut"]), scene("v2", start, end, ["stir_fry"])],
                "step_map": [{"recipe_step_id": "step-1", "video_step_id": "v2", "confidence": "HIGH", "evidence": "볶음"}]}}


def scene(video_step_id, start, end, actions):
    stamp = lambda sec: f"{sec // 60:02d}:{sec % 60:02d}"
    return {"video_step_id": video_step_id, "start_timestamp": stamp(start), "end_timestamp": stamp(end),
            "action": "쇠고기·감자·당근", "visual_evidence": "화면", "audio_evidence": None,
            "ingredients": ["쇠고기", "감자", "당근"], "actions": actions, "confidence": "HIGH"}


def submit(api, path, session, url=URL):
    return post(api, path + "/video-links", {"recipe_id": "unit-source", "url": url})


def test_picked_video_scene_is_attached_to_the_matching_steps_only(api, monkeypatch, generated):
    path = planned_session(api, monkeypatch, generated)
    session = api.get(path).json()
    session = post(api, path + "/start", {"plan_version": session["plan_version"]}).json()
    monkeypatch.setattr(video_links, "analyze", lambda owner, data: fake_analysis(
        video_links.originals(generated["plan"])[0]))
    accepted = submit(api, path, session)
    assert accepted.status_code == 202
    job_id = accepted.json()["job_id"]
    process.run("user_demo_01", job_id, 0)
    job = api.get(f"/v1/jobs/{job_id}").json()
    assert job["status"] == "completed" and job["result"]["status"] == "LINKED"
    after = api.get(path).json()
    assert after["plan_version"] == session["plan_version"]  # links never bump the plan
    linked = {t["task_id"]: (t.get("video_start_sec"), t.get("video_end_sec")) for t in after["tasks"]
              if t.get("video_start_sec") is not None}
    assert linked and set(linked.values()) == {(10, 30), (30, 95)}
    assert "unit-source:serve" not in linked and "unit-source:safety-core-temperature" not in linked
    assert all(t.get("video_url") == URL for t in after["tasks"] if t["task_id"] in linked)


def test_result_for_a_changed_plan_links_nothing(api, monkeypatch, generated):
    path = planned_session(api, monkeypatch, generated)
    session = api.get(path).json()
    session = post(api, path + "/start", {"plan_version": session["plan_version"]}).json()
    monkeypatch.setattr(video_links, "analyze", lambda owner, data: fake_analysis(
        video_links.originals(generated["plan"])[0]))
    job_id = submit(api, path, session).json()["job_id"]
    task = session["cooking"]["current_actions"][0]["task_id"]
    post(api, path + "/events", {"type": "task_completed", "event_id": str(uuid4()), "task_id": task,
                                 "plan_version": session["plan_version"]})
    process.run("user_demo_01", job_id, 0)
    assert api.get(f"/v1/jobs/{job_id}").json()["result"]["status"] == "STALE_PLAN"
    assert all(t.get("video_start_sec") is None for t in api.get(path).json()["tasks"])


def test_video_failure_fails_only_the_link_job(api, monkeypatch, generated):
    from agent.reference_video.search import VideoError

    path = planned_session(api, monkeypatch, generated)
    session = api.get(path).json()
    monkeypatch.setattr("agent.recognition.video_link.youtube_video",
                        lambda client, url: (_ for _ in ()).throw(VideoError("VIDEO_UNAVAILABLE")))
    monkeypatch.setattr("agent.reference_video.search.YouTubeClient", lambda timeout: SimpleNamespace())
    job_id = submit(api, path, session).json()["job_id"]
    process.run("user_demo_01", job_id, 0)
    job = api.get(f"/v1/jobs/{job_id}").json()
    assert job["status"] == "failed" and job["error"]["code"] == "VIDEO_UNAVAILABLE"
    assert api.get(path).json()["state"] == "ready"


def test_only_agent_sessions_and_known_recipes(api, monkeypatch, generated):
    path = planned_session(api, monkeypatch, generated)
    session = api.get(path).json()
    other = post(api, path + "/video-links", {"recipe_id": "other", "url": URL})
    assert other.status_code == 404
    assert post(api, path + "/video-links", {"recipe_id": "unit-source", "url": "http://x"}).status_code == 422
    assert session["state"] == "ready"


def test_automatic_video_uses_recipe_and_links_after_cooking_starts(api, monkeypatch, generated):
    path = planned_session(api, monkeypatch, generated)
    before = api.get(path).json()

    def select(recipe, provider, *, plan, **options):
        assert recipe["recipe_id"] == "unit-source"
        assert plan["cooking_tasks"]
        return {"analysis": fake_analysis(recipe)}

    monkeypatch.setattr("agent.reference_video.selection.select_reference_video", select)
    accepted = post(api, path + "/video-links", {"recipe_id": "unit-source"})
    assert accepted.status_code == 202
    job_id = accepted.json()["job_id"]
    started = post(api, path + "/start", {"plan_version": before["plan_version"]}).json()
    process.run("user_demo_01", job_id, 0)

    job = api.get(f"/v1/jobs/{job_id}").json()
    assert job["session_id"] == started["session_id"]
    result = job["result"]
    assert result["status"] == "LINKED" and result["video_url"] == URL
    after = api.get(path).json()
    assert after["state"] == "cooking" and after["plan_version"] == started["plan_version"]
    assert any(task.get("video_start_sec") == 30 for task in after["tasks"])


def test_no_automatic_video_keeps_cooking_available(api, monkeypatch, generated):
    path = planned_session(api, monkeypatch, generated)
    monkeypatch.setattr("agent.reference_video.selection.select_reference_video",
                        lambda *args, **kwargs: {"analysis": None})
    job_id = post(api, path + "/video-links", {"recipe_id": "unit-source"}).json()["job_id"]
    process.run("user_demo_01", job_id, 0)
    job = api.get(f"/v1/jobs/{job_id}").json()
    assert job["status"] == "completed" and job["result"]["status"] == "NO_MATCH"
    assert job["result"]["video_url"] is None
    assert api.get(path).json()["state"] == "ready"


def test_newer_manual_pick_supersedes_automatic_job(api, monkeypatch, generated):
    path = planned_session(api, monkeypatch, generated)
    monkeypatch.setattr(video_links, "analyze", lambda owner, data: fake_analysis(
        video_links.originals(generated["plan"])[0]))
    pending = post(api, path + "/video-links", {"recipe_id": "unit-source"}).json()["job_id"]
    manual = post(api, path + "/video-links", {"recipe_id": "unit-source", "url": URL}).json()["job_id"]
    process.run("user_demo_01", manual, 0)
    process.run("user_demo_01", pending, 0)
    assert api.get(f"/v1/jobs/{manual}").json()["result"]["status"] == "LINKED"
    assert api.get(f"/v1/jobs/{pending}").json()["result"]["status"] == "STALE_PLAN"

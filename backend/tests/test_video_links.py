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


def test_moving_to_the_next_step_during_analysis_keeps_the_result(api, monkeypatch, generated):
    """P0 TASK 1: completing a step while the video is analysed bumps plan_version but changes no step,
    so the scenes are still mapped (was STALE_PLAN)."""
    path = planned_session(api, monkeypatch, generated)
    session = api.get(path).json()
    session = post(api, path + "/start", {"plan_version": session["plan_version"]}).json()
    monkeypatch.setattr(video_links, "analyze", lambda owner, data: fake_analysis(
        video_links.originals(generated["plan"])[0]))
    job_id = submit(api, path, session).json()["job_id"]
    task = session["cooking"]["current_actions"][0]["task_id"]
    moved = post(api, path + "/events", {"type": "task_completed", "event_id": str(uuid4()), "task_id": task,
                                         "plan_version": session["plan_version"]}).json()
    assert moved["plan_version"] > session["plan_version"]
    process.run("user_demo_01", job_id, 0)
    assert api.get(f"/v1/jobs/{job_id}").json()["result"]["status"] == "LINKED"
    after = api.get(path).json()
    assert after["plan_version"] == moved["plan_version"]
    assert {(t["video_start_sec"], t["video_end_sec"]) for t in after["tasks"]
            if t.get("video_start_sec") is not None} == {(10, 30), (30, 95)}


def test_result_for_another_recipe_content_links_nothing(api, monkeypatch, generated):
    path = planned_session(api, monkeypatch, generated)
    session = api.get(path).json()
    recipe = video_links.originals(generated["plan"])[0]
    stale = {**fake_analysis(recipe), "recipe_fingerprint": "0" * 64}
    monkeypatch.setattr(video_links, "analyze", lambda owner, data: stale)
    job_id = submit(api, path, session).json()["job_id"]
    process.run("user_demo_01", job_id, 0)
    assert api.get(f"/v1/jobs/{job_id}").json()["result"]["status"] == "STALE_RECIPE"
    assert all(t.get("video_start_sec") is None for t in api.get(path).json()["tasks"])


def test_changed_step_is_mapped_again_from_the_same_scenes(api, monkeypatch, generated):
    """Scene analysis is reused; only the task mapping follows the plan. A step whose content changed after the job
    started is matched again (here its action no longer fits a scene, so it loses its segment)."""
    from app.repositories.db import read, transaction, write_session

    path = planned_session(api, monkeypatch, generated)
    session = api.get(path).json()
    monkeypatch.setattr(video_links, "analyze", lambda owner, data: fake_analysis(
        video_links.originals(generated["plan"])[0]))
    job_id = submit(api, path, session).json()["job_id"]
    with transaction(owner="user_demo_01") as db:
        stored = read(db, "session", "user_demo_01", session["session_id"])
        plan_tasks = stored["planning_result"]["plan"]["cooking_tasks"]
        changed = next(t for t in plan_tasks if t["instruction"] and "볶" in t["instruction"])
        changed["instruction"] = "그릇에 담아 낸다."
        write_session(db, "user_demo_01", stored, bump=False)
    process.run("user_demo_01", job_id, 0)
    result = api.get(f"/v1/jobs/{job_id}").json()["result"]
    assert result["status"] in {"LINKED", "NO_MATCH"}
    after = {t["task_id"]: t for t in api.get(path).json()["tasks"]}
    assert after[changed["task_id"]].get("video_start_sec") is None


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


def test_automatic_selection_prefers_verified_video_and_keeps_analysis_server_wide(api, monkeypatch, generated):
    """The verified video registry is consulted by recipe family; scene analyses go to shared records so the same
    recipe+video is analysed once for every user and after restarts."""
    from app.repositories.shared_cache import RecordCache

    path = planned_session(api, monkeypatch, generated)
    seen = []

    def select(recipe, provider, *, plan, cache, selection_cache, verified_url, verified_info, **options):
        seen.append(verified_url)
        assert isinstance(cache, RecordCache) and cache.kind == "video_analysis"
        return {"analysis": fake_analysis(recipe), "status": "SELECTED",
                "selected_video": {"origin": "VERIFIED" if verified_url else "SEARCH", "video_id": "abcdefghijk",
                                   "url": URL, "title": "t", "channel": "c", "duration_sec": 300}}

    monkeypatch.setattr("agent.reference_video.selection.select_reference_video", select)
    monkeypatch.setattr("agent.reference_video.verified.for_recipe",
                        lambda recipe: {"url": URL, "video_id": "abcdefghijk"} if recipe["recipe_id"] == "unit-source" else None)
    job_id = post(api, path + "/video-links", {"recipe_id": "unit-source"}).json()["job_id"]
    process.run("user_demo_01", job_id, 0)
    assert seen == [URL]
    assert api.get(f"/v1/jobs/{job_id}").json()["result"]["status"] == "LINKED"


def test_record_cache_round_trip_and_miss(api):
    from app.repositories.shared_cache import RecordCache

    cache = RecordCache("video_analysis_test")
    key = uuid4().hex * 2
    assert cache.get(key) is None
    cache.put(key, {"cache_key": key, "video": {"video_id": "abcdefghijk"}})
    assert cache.get(key)["video"]["video_id"] == "abcdefghijk"
    assert RecordCache("video_analysis_test", ttl_seconds=-1).get(key) is None


def test_searched_video_is_remembered_for_the_next_request(api, monkeypatch, generated):
    path = planned_session(api, monkeypatch, generated)
    calls = []

    def select(recipe, provider, *, verified_url, **options):
        calls.append(verified_url)
        origin = "VERIFIED" if verified_url else "SEARCH"
        return {"analysis": fake_analysis(recipe), "status": "SELECTED", "match": {"grade": grades.pop(0)},
                "selected_video": {"origin": origin, "video_id": "abcdefghijk", "url": URL, "title": "t",
                                   "channel": "c", "duration_sec": 300}}

    monkeypatch.setattr("agent.reference_video.selection.select_reference_video", select)
    # TASK 2: a variant (B) is not remembered, so the next request still looks for an A; an A is remembered.
    grades = ["B", "A", "A"]
    for _ in range(3):
        job_id = post(api, path + "/video-links", {"recipe_id": "unit-source"}).json()["job_id"]
        process.run("user_demo_01", job_id, 0)
    assert calls == [None, None, URL]
    assert api.get(f"/v1/jobs/{job_id}").json()["result"]["metrics"]["grade"] == "A"


def test_new_plan_is_mapped_again_from_the_kept_analysis(api, monkeypatch, generated):
    from app.repositories.db import read, transaction
    from app.services import agent_cooking

    path = planned_session(api, monkeypatch, generated)
    session = api.get(path).json()
    monkeypatch.setattr(video_links, "analyze", lambda owner, data: fake_analysis(
        video_links.originals(generated["plan"])[0]))
    job_id = submit(api, path, session).json()["job_id"]
    process.run("user_demo_01", job_id, 0)
    with transaction(owner="user_demo_01") as db:
        stored = read(db, "session", "user_demo_01", session["session_id"])
    before = {t["task_id"]: t.get("video_start_sec") for t in stored["tasks"]}
    assert stored["video_analyses"]["unit-source"]
    # A replan stores a new plan: tasks are rebuilt without segments, then mapped again from the kept scenes.
    agent_cooking.prepare(stored, {"job_id": "job_replan"}, stored["planning_result"])
    assert {t["task_id"]: t.get("video_start_sec") for t in stored["tasks"]} == before

"""v7 (12/19 second pass): what the first production check of v6 still got wrong.
Hand-made scenes and a mocked YouTube only: nothing calls YouTube or Gemini."""
import httpx

from agent.planning.video_link import match_tasks
from agent.reference_video import selection
from agent.reference_video.search import VideoError, YouTubeClient
from agent.reference_video.selection import select_reference_video
from agent.tests.test_final_reference_video import FakeProvider, MemoryCache, curry, plan
from agent.tests.test_video_recommendation_v6 import analysis, scene, task

SCOPE = {"ingredient_keys": ["파스타", "베이컨", "양파", "생크림", "마늘", "물"], "core_keys": ["파스타", "생크림"],
         "actions": ["boil", "stir_fry", "julienne", "dice", "mix"]}


def rows_by_id(rows):
    return {r["task_id"]: r for r in rows}


# --- YouTube 429 -----------------------------------------------------------------------------------------------------

def _limited(always):
    calls = []

    def respond(request):
        calls.append(request.url.path)
        if always or len(calls) == 1:
            return httpx.Response(429, json={"error": {"errors": [{"reason": "rateLimitExceeded"}]}})
        return httpx.Response(200, json={"items": []})
    return calls, respond


def test_a_429_is_retried_once_and_then_reported_as_a_rate_limit():
    pauses = []
    calls, respond = _limited(always=False)
    client = YouTubeClient(client=httpx.Client(transport=httpx.MockTransport(respond)), api_key="t", sleep=pauses.append)
    assert client.get("search", {"q": "카레라이스"}) == [] and len(calls) == 2 and pauses == [2.0]
    calls, respond = _limited(always=True)
    client = YouTubeClient(client=httpx.Client(transport=httpx.MockTransport(respond)), api_key="t", sleep=pauses.append)
    try:
        client.get("search", {"q": "카레라이스"})
        raise AssertionError("expected a rate limit error")
    except VideoError as exc:
        assert exc.code == "YOUTUBE_RATE_LIMITED" and len(calls) == 2


def test_searches_that_all_answered_429_are_never_stored_as_no_video(monkeypatch):
    monkeypatch.setattr(selection, "sleep", lambda s: None)
    _, respond = _limited(always=True)

    def factory():
        return YouTubeClient(client=httpx.Client(transport=httpx.MockTransport(respond)), api_key="t",
                             sleep=lambda s: None)
    cache = MemoryCache()
    result = select_reference_video(curry(), FakeProvider({}), plan=plan(), client_factory=factory,
                                    selection_cache=cache)
    assert result["unselected_reason"] == "SEARCH_FAILED" and not result["search_complete"]
    assert all(s.get("error") == "YOUTUBE_RATE_LIMITED" for s in result["searches"])
    again = select_reference_video(curry(), FakeProvider({}), plan=plan(), client_factory=factory,
                                   selection_cache=cache)
    assert not again.get("cache_hit")  # searched again, not the stored failure


# --- one segment per step --------------------------------------------------------------------------------------------

PASTA = [scene(1, 20, 50, ["boil"], ["물"]),
         scene(2, 60, 120, ["boil"], ["파스타", "물"]),
         scene(3, 200, 240, ["stir_fry", "mix"], ["파스타", "생크림", "베이컨"])]


def test_water_boiling_pasta_boiling_and_tossing_get_their_own_segments():
    # 12/19 prod (크림소스파스타 10, 11, 14): all three were linked to the pasta-boiling clip
    rows = rows_by_id(match_tasks(analysis(PASTA, [("s10", "s2"), ("s11", "s2"), ("s14", "s2")]), [
        task("water", "boil", ["물"], step="s10"),
        task("pasta", "boil", ["파스타"], step="s11"),
        task("toss", "stir_fry", ["파스타", "생크림"], step="s14")], recipe_scope=SCOPE))
    assert (rows["pasta"]["video_start_sec"], rows["pasta"]["video_end_sec"]) == (60, 120)
    assert (rows["water"]["video_start_sec"], rows["water"]["video_end_sec"]) == (20, 50)
    assert (rows["toss"]["video_start_sec"], rows["toss"]["video_end_sec"]) == (200, 240)


def test_a_step_with_no_segment_of_its_own_stays_unmatched_instead_of_borrowing_one():
    rows = rows_by_id(match_tasks(analysis(PASTA[1:2], [("s10", "s2"), ("s11", "s2")]), [
        task("water", "boil", ["물"], step="s10"),
        task("pasta", "boil", ["파스타"], step="s11")], recipe_scope=SCOPE))
    assert rows["pasta"]["video_start_sec"] == 60
    assert rows["water"]["video_start_sec"] is None
    assert rows["water"]["unmatched_reason"] == "SCENE_USED_BY_ANOTHER_STEP"


# --- cut shape and later steps ---------------------------------------------------------------------------------------

def test_a_julienne_step_is_never_shown_by_a_dice_scene():
    cuts = [scene(1, 30, 45, ["dice"], ["양파"]), scene(2, 50, 70, ["julienne"], ["양파"])]
    rows = match_tasks(analysis(cuts, [("s1", "s1")]), [task("t", "julienne", ["양파"], step="s1")], recipe_scope=SCOPE)
    assert (rows[0]["video_start_sec"], rows[0]["video_end_sec"]) == (50, 70)
    only_dice = match_tasks(analysis(cuts[:1], [("s1", "s1")]), [task("t", "julienne", ["양파"], step="s1")],
                            recipe_scope=SCOPE)
    assert only_dice[0]["video_start_sec"] is None


def test_a_scene_already_showing_a_later_steps_food_is_not_this_step():
    # 12/19 prod (규동 4): onion going into a pan that already had the beef added in a later step
    gyu = [scene(1, 40, 60, ["stir_fry"], ["양파", "쇠고기"]), scene(2, 30, 40, ["stir_fry"], ["양파"])]
    scope = {"ingredient_keys": ["양파", "쇠고기", "간장"], "core_keys": ["쇠고기"], "actions": ["stir_fry"]}
    onion = {**task("onion", "stir_fry", ["양파"], step="s4"), "mentions": ["양파"]}
    beef = {**task("beef", "stir_fry", ["쇠고기"], step="s5"), "mentions": ["쇠고기"]}
    rows = rows_by_id(match_tasks(analysis(gyu, [("s4", "s1")]), [onion, beef], recipe_scope=scope))
    assert (rows["onion"]["video_start_sec"], rows["onion"]["video_end_sec"]) == (30, 40)


def test_boiling_water_with_no_food_named_does_not_take_a_core_ingredient_scene():
    scenes = [scene(1, 60, 120, ["boil"], ["파스타", "물"])]
    water = {**task("w", "boil", [], step="s9"), "generic_food": False}
    assert match_tasks(analysis(scenes), [water], recipe_scope=SCOPE)[0]["video_start_sec"] is None
    meat = {**task("m", "boil", [], step="s9"), "generic_food": True}
    assert match_tasks(analysis(scenes), [meat], recipe_scope=SCOPE)[0]["video_start_sec"] == 60


# --- v8: scenes outside the task's own step --------------------------------------------------------------------------

GYUDON = [scene(1, 100, 130, ["stir_fry"], ["양파"]),
          scene(2, 140, 160, ["cut_meat"], ["쇠고기"]),
          scene(3, 166, 189, ["boil"], ["양파", "쇠고기"])]
GYU_SCOPE = {"ingredient_keys": ["양파", "쇠고기", "간장"], "core_keys": ["쇠고기"], "actions": ["boil", "stir_fry"]}


def test_a_scene_mapped_to_another_step_is_not_borrowed():
    # 12/19 prod (규동 4·6): the beef simmer, mapped to step 6, was also linked to step 4 (onion simmer)
    rows = rows_by_id(match_tasks(analysis(GYUDON, [("s6", "s3")]), [
        task("onion", "boil", ["양파"], step="s4"),
        task("beef", "boil", ["쇠고기"], step="s6")], recipe_scope=GYU_SCOPE))
    assert rows["beef"]["video_start_sec"] == 166
    assert rows["onion"]["video_start_sec"] is None
    assert rows["onion"]["unmatched_reason"] == "SCENE_BELONGS_TO_ANOTHER_STEP"


def test_a_scene_found_elsewhere_needs_the_task_action_as_its_main_action():
    # 12/19 prod (프렌치토스트 5): soaking bread, then an empty pan, was linked to "식빵을 굽는다"
    soak = [scene(1, 194, 212, ["soak", "pan_fry"], ["식빵", "달걀"]), scene(2, 230, 260, ["pan_fry"], ["식빵"])]
    scope = {"ingredient_keys": ["식빵", "달걀", "우유", "버터"], "core_keys": ["식빵"], "actions": ["pan_fry"]}
    rows = match_tasks(analysis(soak), [task("t5", "pan_fry", ["식빵"], step="s5")], recipe_scope=scope)
    assert (rows[0]["video_start_sec"], rows[0]["video_end_sec"]) == (230, 260)
    only_soak = match_tasks(analysis(soak[:1]), [task("t5", "pan_fry", ["식빵"], step="s5")], recipe_scope=scope)
    assert only_soak[0]["video_start_sec"] is None


def test_only_a_cutting_clip_is_shared_by_two_steps():
    both = [scene(1, 10, 40, ["boil"], ["양파", "쇠고기"])]
    rows = rows_by_id(match_tasks(analysis(both, [("s4", "s1"), ("s6", "s1")]), [
        task("onion", "boil", ["양파"], step="s4"),
        task("beef", "boil", ["쇠고기"], step="s6")], recipe_scope=GYU_SCOPE))
    assert sum(r["video_start_sec"] is not None for r in rows.values()) == 1


def test_coarse_salt_is_still_salt():
    from agent.planning.video_link import foreign_in_scene
    assert foreign_in_scene({"ingredients": ["꽃소금", "새우"], "actions": []},
                            {"ingredient_keys": ["새우"], "actions": []}) is None

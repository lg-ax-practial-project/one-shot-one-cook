"""Reference-video recommendation and timeline v6 (12/19): A/B/C grade, search budget, failure cache, daily quota,
scene rules. Scenes below are the production analyses read on 12/19 (제육불고기 Ih0YtdaXofA, 미소된장국 E4_U-W6TWB8,
카레 cnuOYJDGceA), so the rules are checked on what Gemini really returned. Offline: no YouTube or Gemini call."""
import httpx

from agent.planning.video_link import foreign_in_scene, match_tasks, other_actions
from agent.reference_video import selection
from agent.reference_video.languages import SearchLanguages, search_languages
from agent.reference_video.quota import DailyQuota
from agent.reference_video.search import SearchConfig, SearchService, filter_candidate
from agent.reference_video.selection import judge, select_reference_video
from agent.step_images.actions import classify
from agent.tests.test_final_reference_video import (DEFAULT_ITEMS, GOOD, IDS, FakeProvider, FakeYouTube, MemoryCache,
                                                    curry, item, observation, plan, poor)

VIDEO = {"video_id": "Ih0YtdaXofA", "url": "https://www.youtube.com/watch?v=Ih0YtdaXofA", "duration_sec": 483}


def scene(n, start, end, actions, foods, confidence="HIGH"):
    stamp = lambda s: f"{s // 60:02d}:{s % 60:02d}"  # noqa: E731
    return {"video_step_id": f"s{n}", "start_timestamp": stamp(start), "end_timestamp": stamp(end), "action": "x",
            "visual_evidence": f"장면 {n}", "audio_evidence": None, "ingredients": foods, "actions": actions,
            "confidence": confidence}


def analysis(scenes, step_map=(), video=VIDEO):
    return {"video": video, "step_map": [], "observation": {
        "media_observed": True, "menu_matched": True, "ingredients": [], "video_steps": scenes,
        "step_map": [{"recipe_step_id": k, "video_step_id": v, "confidence": "HIGH", "evidence": "x"} for k, v in step_map]}}


def task(task_id, action, targets, step="step-1", alt=()):
    return {"task_id": task_id, "step_key": step, "action": action, "targets": targets, "alt_actions": list(alt),
            "explainable": True}


# --- TASK 3: scene rules on real production scenes ------------------------------------------------------------------

JEYUK = [scene(6, 16, 17, ["cut_meat"], ["돼지고기"]),            # intro montage, 1 s
         scene(16, 172, 185, ["cut_meat"], ["돼지고기"]),
         scene(18, 196, 227, ["pan_fry"], ["돼지고기"])]
JEYUK_SCOPE = {"ingredient_keys": ["돼지고기", "고추장", "대파", "마늘"], "core_keys": ["돼지고기"],
               "actions": ["cut_meat", "pan_fry", "mix", "marinate"]}


def test_a_one_second_intro_cut_is_never_a_step_segment():
    rows = match_tasks(analysis(JEYUK, [("step-1", "s6")]), [task("t1", "cut_meat", ["돼지고기"])], recipe_scope=JEYUK_SCOPE)
    assert (rows[0]["video_start_sec"], rows[0]["video_end_sec"]) == (172, 185)  # was 16-17 on prod


def test_a_task_without_its_own_food_is_shown_by_a_core_ingredient_scene_of_its_action():
    # 제육 t6 "양념된 고기를 굽는다": no target food read from the text, and its mapped scene was UNCERTAIN on prod
    rows = match_tasks(analysis(JEYUK), [task("t6", "pan_fry", [], step="step-3")], recipe_scope=JEYUK_SCOPE)
    assert (rows[0]["video_start_sec"], rows[0]["video_end_sec"]) == (196, 227)
    unknown = match_tasks(analysis(JEYUK), [task("t6", "pan_fry", [], step="step-3")], recipe_scope=None)
    assert unknown[0]["video_start_sec"] is None  # no scope: still only its own mapped scene


MISO_VIDEO = {"video_id": "E4_U-W6TWB8", "url": "https://www.youtube.com/watch?v=E4_U-W6TWB8", "duration_sec": 198}
MISO = [scene(5, 77, 82, ["dice", "cut"], ["두부"]), scene(10, 132, 142, ["dissolve", "season"], ["미소된장"])]


def test_boiling_and_dissolving_named_in_one_task_and_food_names_that_contain_each_other():
    text = "냄비에 물5컵과 다시마를 넣고 물이 끓으면 미소된장을 체를 이용해 풀어준다."
    assert classify(text) == "boil" and other_actions(text, "boil") == ["dissolve"]
    rows = match_tasks(analysis(MISO, video=MISO_VIDEO), [task("task-5", "boil", ["미소"], alt=["dissolve"])],
                       recipe_scope={"ingredient_keys": ["미소", "두부", "다시마"], "actions": ["boil", "dice"]})
    assert (rows[0]["video_start_sec"], rows[0]["video_end_sec"]) == (132, 142)
    assert other_actions("감자를 깍둑썰고 쇠고기와 볶는다", "dice") == []  # a cut is shown by its cut only


def test_prepared_is_this_steps_own_cut():
    # 미소된장국 task-1 had no action on prod: "준비한다" was read as an earlier state ("준비한 두부")
    assert classify("두부는 사방 1.5cm의 크기로 깍둑썰어 준비한다.") == "dice"
    assert classify("깍둑썰어 준비한 두부를 넣는다") is None


CURRY_VIDEO = {"video_id": "cnuOYJDGceA", "url": "https://www.youtube.com/watch?v=cnuOYJDGceA", "duration_sec": 459}
CURRY = [scene(2, 15, 34, ["dice", "cut"], ["당근"]), scene(3, 44, 52, ["dice", "cut"], ["호박"]),
         scene(4, 55, 90, ["dice", "cut"], ["감자"]), scene(5, 91, 100, ["dice", "cut"], ["양파"]),
         scene(10, 182, 227, ["stir_fry"], ["돼지고기", "맛술"]),
         scene(11, 228, 266, ["stir_fry", "season"], ["감자", "당근", "호박", "소금", "후춧가루"])]
CURRY_SCOPE = {"ingredient_keys": ["감자", "당근", "양파", "쇠고기", "버터", "카레가루", "밥"], "core_keys": ["쇠고기", "감자"],
               "actions": ["dice", "stir_fry", "boil", "dissolve", "plate"]}


def test_foods_cut_one_per_scene_form_one_segment_and_scenes_with_other_foods_are_skipped():
    tasks = [task("t1-veg", "dice", ["감자", "양파"]), task("t2", "stir_fry", ["감자", "당근"], step="step-2")]
    rows = {r["task_id"]: r for r in match_tasks(analysis(CURRY, video=CURRY_VIDEO), tasks, recipe_scope=CURRY_SCOPE)}
    # 감자 55-90 then 양파 91-100: one run of consecutive dicing scenes, start of the first to end of the last
    assert (rows["t1-veg"]["video_start_sec"], rows["t1-veg"]["video_end_sec"]) == (55, 100)
    assert rows["t1-veg"]["match_basis"] == "CONSECUTIVE_SCENES"
    # the only stir-fry of potato and carrot also tips in zucchini, which the recipe does not use
    assert rows["t2"]["video_start_sec"] is None
    assert rows["t2"]["unmatched_reason"].startswith("SCENE_ADDS_FOOD_NOT_IN_RECIPE")


def test_a_run_never_crosses_a_scene_with_a_food_the_recipe_lacks():
    tasks = [task("t1-veg", "dice", ["당근", "감자"])]  # 당근 15-34, then 호박 (not in recipe), then 감자
    rows = match_tasks(analysis(CURRY, video=CURRY_VIDEO), tasks, recipe_scope=CURRY_SCOPE)
    assert rows[0]["video_start_sec"] is None


def test_foreign_scene_rule_ignores_seasonings_and_unknown_scope():
    assert foreign_in_scene({"ingredients": ["감자", "소금", "후춧가루", "식용유", "물"], "actions": ["boil"]}, CURRY_SCOPE) is None
    assert foreign_in_scene({"ingredients": ["감자", "옥수수"], "actions": ["boil"]}, CURRY_SCOPE).startswith("SCENE_ADDS")
    assert foreign_in_scene({"ingredients": ["감자"], "actions": ["deep_fry"]}, CURRY_SCOPE) == "SCENE_USES_OTHER_METHOD:deep_fry"
    assert foreign_in_scene({"ingredients": ["옥수수"], "actions": ["boil"]}, None) is None


# --- TASK 2: grade ----------------------------------------------------------------------------------------------------

def _graded(obs):
    result = select_reference_video(curry(), FakeProvider({IDS[1]: obs}), plan=plan(),
                                    client_factory=FakeYouTube(items=[DEFAULT_ITEMS[1]]))
    entry = result["analyzed"][0]
    return entry["grade"], entry.get("grade_reasons"), {k: entry.get(k) for k in ("matched_tasks", "match_rate")}


def test_grades_a_b_c():
    assert _graded(observation(GOOD))[0] == "A"
    one_heat = observation([("step-1", None), ("step-2", "v3"), ("step-3", None)], high=("v3",))
    grade, reasons, verdict = _graded(one_heat)
    assert grade == "B" and "BELOW_MATCH_THRESHOLD" in reasons and verdict["matched_tasks"] == 1
    assert _graded(poor())[0] == "C"  # no stir-fry/boil scene clearly seen
    assert _graded(observation(GOOD, menu=False))[0] == "C"  # the analysis says another dish


def test_a_variant_with_another_main_ingredient_is_b_and_another_core_method_is_c():
    raw = observation(GOOD).model_dump()
    raw["ingredients"] = ["돼지고기", "감자", "카레"]
    for s in raw["video_steps"]:
        s["ingredients"] = [("돼지고기" if i == "쇠고기" else i) for i in s["ingredients"]]
    from agent.reference_video.analysis import VideoObservation
    grade, reasons, _ = _graded(VideoObservation.model_validate(raw))
    assert grade == "B" and any(r.startswith("CORE_INGREDIENT_NOT_SEEN") for r in reasons)
    fried = observation(GOOD).model_dump()
    fried["video_steps"][1]["actions"] = ["deep_fry"]
    fried["video_steps"][2]["actions"] = ["deep_fry"]
    fried["video_steps"][2]["ingredients"] = ["감자"]
    grade, reasons, _ = _graded(VideoObservation.model_validate(fried))
    assert grade == "C"


def test_threshold_alone_is_not_lowered():
    assert selection.MATCH_RATE_THRESHOLD == 0.30
    rows = [{"match_status": "MATCHED", "video_start_sec": 1, "action": "boil", "unmatched_reason": None}] + \
        [{"match_status": "UNMATCHED", "video_start_sec": None, "action": "mix", "unmatched_reason": "X"}] * 3
    assert judge(rows)["fit"] is False


# --- TASK 1: search, budget, caches -----------------------------------------------------------------------------------

def test_title_with_an_alias_or_a_related_word_is_kept_as_a_weaker_candidate():
    jeyuk = item("vidJ0000001", "제육볶음 황금레시피 만들기")
    assert filter_candidate(jeyuk, "제육불고기", (), SearchConfig())[1] == "MENU_MISMATCH"
    kept, _ = filter_candidate(jeyuk, "제육불고기", ("제육볶음",), SearchConfig())
    assert kept.menu_match is True
    weak, _ = filter_candidate(item("vidJ0000002", "돼지고기 고추장 볶음 만들기"), "제육불고기", (), SearchConfig(), ("돼지고기",))
    assert weak.menu_match is False and "RELATED_WORD" in weak.selection_reason


def test_an_empty_search_is_not_reused_for_a_whole_day():
    now = [1000.0]
    cache = MemoryCache()

    class Empty(FakeYouTube):
        pass

    youtube = Empty(items=[item("vidX0000001", "오늘 저녁 브이로그")])
    service = SearchService(youtube(), cache=cache, clock=lambda: now[0])
    first = service.search("카레라이스", empty_ttl=3600)
    assert first["candidates"] == [] and not first["cache_hit"]
    now[0] += 1800
    assert SearchService(youtube(), cache=cache, clock=lambda: now[0]).search("카레라이스", empty_ttl=3600)["cache_hit"]
    now[0] += 3600
    assert not SearchService(youtube(), cache=cache, clock=lambda: now[0]).search("카레라이스", empty_ttl=3600)["cache_hit"]


def test_a_failed_selection_is_retried_after_its_ttl_and_a_success_is_reused():
    now = [10_000.0]
    cache, videos = MemoryCache(), MemoryCache()
    provider = FakeProvider({i: poor() for i in IDS[:3]})
    first = select_reference_video(curry(), provider, plan=plan(), client_factory=FakeYouTube(), selection_cache=cache,
                                   cache=videos, clock=lambda: now[0])
    assert first["unselected_reason"] == "NO_FIT_VIDEO" and first["search_complete"]
    again = select_reference_video(curry(), provider, plan=plan(), client_factory=FakeYouTube(), selection_cache=cache,
                                   clock=lambda: now[0])
    assert again["cache_hit"]
    now[0] += selection.FAILURE_TTL_SEC + 1
    later = select_reference_video(curry(), FakeProvider({IDS[1]: observation(GOOD)}), plan=plan(),
                                   client_factory=FakeYouTube(), selection_cache=cache, clock=lambda: now[0])
    assert not later["cache_hit"] and later["match"]["grade"] == "A"
    reused = select_reference_video(curry(), FakeProvider({}), plan=plan(), client_factory=FakeYouTube(),
                                    selection_cache=cache, clock=lambda: now[0] + 10 * 86400)
    assert reused["cache_hit"] and reused["match"]["grade"] == "A"  # an A is kept


def test_daily_reserve_stops_new_searches_and_new_analyses():
    store = MemoryCache()
    quota = DailyQuota(store, youtube_units=1000, youtube_reserve=800, gemini_calls=0, day=lambda: "2026-12-19")
    provider = FakeProvider({IDS[1]: poor(), IDS[2]: observation(GOOD), IDS[0]: poor()})
    result = select_reference_video(curry(), provider, plan=plan(), client_factory=FakeYouTube(), quota=quota)
    # 1000 - 800 reserve leaves room for one search (101 units): the second is held back for the reserve
    assert result["api_counts"]["youtube_search_calls"] == 1 and result["quota_limited"]
    assert result["searches"][-1]["skipped"] == "DAILY_RESERVE" and quota.used()["youtube_units"] == 101
    assert result["daily_quota"]["remaining"]["youtube_units"] == 899
    gem = DailyQuota(MemoryCache(), youtube_units=0, gemini_calls=5, gemini_reserve=5, day=lambda: "d")
    held = select_reference_video(curry(), FakeProvider({IDS[1]: observation(GOOD)}), plan=plan(),
                                  client_factory=FakeYouTube(), quota=gem)
    assert held["api_counts"]["gemini_calls"] == 0 and held["status"] == "NO_VIDEO" and held["quota_limited"]


def test_the_same_selection_running_elsewhere_is_waited_for(monkeypatch):
    cache = MemoryCache()
    now = [100.0]
    key_holder = {}
    real_put = cache.put

    def put(key, value):
        real_put(key, value)
        if key.startswith("lease:"):
            key_holder["lease"] = key

    cache.put = put
    first = select_reference_video(curry(), FakeProvider({IDS[1]: observation(GOOD)}), plan=plan(),
                                   client_factory=FakeYouTube(), selection_cache=cache, clock=lambda: now[0])
    stored = cache[first["selection_key"]]
    del cache[first["selection_key"]]
    cache[key_holder["lease"]] = {"until": now[0] + 50}  # another worker holds it
    polls = []

    def sleep(seconds):
        polls.append(seconds)
        cache[first["selection_key"]] = stored  # the other worker finishes

    monkeypatch.setattr(selection, "sleep", sleep)
    youtube = FakeYouTube()
    waited = select_reference_video(curry(), FakeProvider({}), plan=plan(), client_factory=youtube, selection_cache=cache,
                                    clock=lambda: now[0])
    assert waited["waited_for_running_selection"] and polls and youtube.clients == []


def test_translation_gives_korean_aliases_from_the_recipe_content():
    asked = []

    def respond(request):
        import json
        asked.append(json.loads(request.content)["contents"][0]["parts"][0]["text"])
        text = json.dumps({"english": {"language": "en", "menu": "Spicy Pork Bulgogi", "ingredients": ["pork"]},
                           "native": None, "korean_aliases": ["제육볶음", "제육불고기", "돼지불고기"]}, ensure_ascii=False)
        return httpx.Response(200, json={"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": text}]}}]})

    recipe = {"ingredients": [{"name": "돼지고기"}, {"name": "고추장"}], "steps": [{"instruction": "고기를 양념에 재워 굽는다."}]}
    found, calls = search_languages("제육불고기", ["돼지고기"], model="m", client=httpx.Client(transport=httpx.MockTransport(respond)),
                                    recipe=recipe)
    assert calls == 1 and found.korean_aliases == ["제육볶음", "돼지불고기"]  # the menu itself is not an alias
    assert "고추장" in asked[0] and "재워 굽는다" in asked[0]
    assert SearchLanguages.model_validate({"english": {"language": "en", "menu": "x"}}).korean_aliases == []


def test_every_watched_video_is_recorded_with_its_grade_and_ten_at_most():
    many = [item(f"vidM{n:07d}", f"카레라이스 만들기 {n}") for n in range(15)]
    provider = FakeProvider({i["id"]: poor() for i in many})
    result = select_reference_video(curry(), provider, plan=plan(), client_factory=FakeYouTube(items=many))
    assert len(result["analyzed"]) == selection.MAX_ANALYSES and {a["grade"] for a in result["analyzed"]} == {"C"}
    assert len(set(provider.seen)) == len(provider.seen)  # never the same video twice
    assert DEFAULT_ITEMS  # fixture import kept for the shared fakes

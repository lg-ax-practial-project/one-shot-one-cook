"""v7 (12/19 second pass): what the first production check of v6 still got wrong.
Hand-made scenes and a mocked YouTube only: nothing calls YouTube or Gemini."""
import httpx

from agent.planning.video_link import match_tasks
from agent.reference_video import selection
from agent.reference_video.search import VideoError, YouTubeClient
from agent.reference_video.selection import select_reference_video
from agent.tests.test_final_reference_video import FakeProvider, MemoryCache, curry, plan
from agent.tests.test_video_recommendation_v6 import JEYUK_SCOPE, analysis, scene, task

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
    # not the analysis' own scene for step 4 (as on prod): the analysis' own HIGH scene may run on into the next step
    rows = rows_by_id(match_tasks(analysis(gyu), [onion, beef], recipe_scope=scope))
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


# --- v9: assembled dishes (12/19 prod 연어오픈샌드위치: every sandwich video was C on "toast the bread") ---------------

def test_spreading_layering_and_topping_steps_are_assembly():
    from agent.planning.video_link import ASSEMBLE
    for text in ["바게트 빵 위에 머스터드를 살짝 바르고 상추 등을 깔아 훈제연어를 보기 좋게 올려놓는다.",
                 "오픈샌드위치에 체리알, 사워크림으로 장식한다"]:
        assert ASSEMBLE.search(text)
    assert not ASSEMBLE.search("양파를 채 썬다")


SALMON_SCOPE = {"ingredient_keys": ["바게트", "훈제연어", "상추", "사워크림", "머스터드"],
                "core_keys": ["훈제연어", "바게트"], "actions": ["pan_fry", "plate"]}
SANDWICH = [scene(1, 196, 220, ["plate"], ["바게트", "훈제연어", "루콜라", "양파"])]  # IoBl1_Q6hj4 3:16-3:40


def _salmon_tasks():
    return [task("toast", "pan_fry", ["바게트"], step="s2"),
            task("top1", "plate", ["바게트", "상추", "훈제연어"], step="s3"),
            task("top2", "plate", ["바게트", "상추", "훈제연어"], step="s4"),
            task("deco", "plate", ["사워크림"], step="s5")]


def test_an_assembly_step_needs_the_base_foods_not_the_same_toppings():
    rows = rows_by_id(match_tasks(analysis(SANDWICH), _salmon_tasks(), recipe_scope=SALMON_SCOPE))
    assert sum(r["video_start_sec"] == 196 for r in rows.values()) == 1  # one step per segment
    assert rows["toast"]["video_start_sec"] is None


def test_an_assembled_dish_is_judged_by_its_assembly_not_by_a_light_toast():
    from agent.reference_video.selection import grade_video
    obs = analysis(SANDWICH)["observation"]
    obs["ingredients"] = ["바게트", "훈제연어"]
    tasks = _salmon_tasks()
    rows = match_tasks(analysis(SANDWICH), tasks, recipe_scope=SALMON_SCOPE)
    grade, reasons, _ = grade_video({"observation": obs}, rows, {}, tasks, core=["훈제연어", "바게트"])
    assert grade == "B" and not any(r.startswith("CORE_METHOD_NOT_SEEN") for r in reasons)
    no_assembly = analysis([scene(1, 10, 40, ["cut"], ["바게트"])])["observation"]
    assert grade_video({"observation": no_assembly}, [], {}, tasks, core=["훈제연어"])[0] == "C"
    cooked = [task("fry", "pan_fry", ["닭고기"]), task("plate", "plate", ["닭고기"])]  # an ordinary dish keeps its heat
    assert grade_video({"observation": obs}, [], {}, cooked, core=["닭고기"])[1][0].startswith("CORE_METHOD_NOT_SEEN:pan_fry")


# --- v10: the scene's own description, and which step a shared clip explains best -----------------------------------

def _texted(n, start, end, actions, foods, text):
    return {**scene(n, start, end, actions, foods), "action": text, "visual_evidence": text}


def test_when_the_analysis_own_scene_is_rejected_no_other_scene_is_guessed():
    # 12/19 replay (김치볶음밥 4 "밥을 넣고 볶는다"): its HIGH scene showed spam, and the next step's sesame-oil clip was used
    scenes = [_texted(7, 135, 152, ["stir_fry"], ["밥", "김치", "스팸"], "볶아진 김치와 스팸에 밥을 넣고 볶고 있습니다"),
              _texted(8, 156, 169, ["stir_fry"], ["참기름", "밥"], "불을 끄고 참기름을 넣은 뒤 볶음밥과 잘 섞이도록 볶고 있습니다")]
    scope = {"ingredient_keys": ["밥", "김치", "참기름", "햄"], "core_keys": ["밥", "김치"], "actions": ["stir_fry"]}
    obs = analysis(scenes, [("s4", "s7")])
    obs["step_map"] = []  # as stored on prod: the validated step map had no times ("전체 단계 일치 미확인")
    rows = match_tasks(obs, [task("t3", "stir_fry", ["밥"], step="s4")], recipe_scope=scope)
    assert rows[0]["video_start_sec"] is None and rows[0]["unmatched_reason"].startswith("SCENE_ADDS_FOOD_NOT_IN_RECIPE")


def test_a_cut_step_is_not_shown_by_hands_showing_the_cut_meat():
    # 12/19 prod (제육불고기 2): summary "돼지고기를 얇게 썰어 확인한다", but what is seen is hands showing the slices
    shown = {**scene(2, 21, 26, ["slice"], ["돼지고기"]), "action": "돼지고기를 얇게 썰어 확인한다.",
             "visual_evidence": "손으로 돼지고기 두께를 보여주며 만지는 모습."}
    rows = match_tasks(analysis([shown]), [task("t1", "cut_meat", ["돼지고기"], step="s2")], recipe_scope=JEYUK_SCOPE)
    assert rows[0]["video_start_sec"] is None and rows[0]["unmatched_reason"] == "SCENE_TEXT_SHOWS_OTHER_ACTION"


def test_a_scene_described_as_another_action_is_not_used_outside_the_step():
    scenes = [_texted(1, 156, 169, ["stir_fry"], ["밥", "김치"], "불을 끄고 참기름을 넣어 섞는다"),
              _texted(2, 120, 150, ["stir_fry"], ["밥", "김치"], "밥과 김치를 함께 볶고 있습니다")]
    scope = {"ingredient_keys": ["밥", "김치", "참기름"], "core_keys": ["밥", "김치"], "actions": ["stir_fry"]}
    rows = match_tasks(analysis(scenes), [task("t4", "stir_fry", ["밥"], step="s4")], recipe_scope=scope)
    assert (rows[0]["video_start_sec"], rows[0]["video_end_sec"]) == (120, 150)


def test_a_shared_clip_goes_to_the_step_whose_foods_explain_it():
    # 12/19 v9 replay (규동 4·6): the onion step took the beef-and-onion simmer the beef step explains fully
    clip = [scene(1, 166, 189, ["boil"], ["양파", "쇠고기"])]
    onion = {**task("onion", "boil", ["양파"], step="s4"), "mentions": ["양파"]}
    beef = {**task("beef", "boil", ["쇠고기"], step="s6"), "mentions": ["쇠고기", "양파"]}
    rows = rows_by_id(match_tasks(analysis(clip, [("s4", "s1"), ("s6", "s1")]), [onion, beef], recipe_scope=GYU_SCOPE))
    assert rows["beef"]["video_start_sec"] == 166 and rows["onion"]["video_start_sec"] is None


def test_layering_with_ni_is_assembly_and_a_sandwich_needs_no_toast_scene_for_its_verdict():
    from agent.planning.video_link import ASSEMBLE
    from agent.reference_video.selection import judge
    from agent.planning.video_link import COOKING_SETUP
    assert ASSEMBLE.search("바게트에 상추를 깔고 훈제연어를 보기 좋게 올리세요")
    gambas = "마늘 위에 밑간한 새우를 올리고 올리브유를 부어 새우가 잠기게 합니다."  # 12/19 replay: a pan set-up
    assert ASSEMBLE.search(gambas) and COOKING_SETUP.search(gambas)
    rows = [{"match_status": "MATCHED", "action": "plate", "video_start_sec": 1, "video_end_sec": 9},
            {"match_status": "UNMATCHED", "action": "pan_fry", "video_start_sec": None, "video_end_sec": None}]
    assert judge(rows)["unfit_reason"] == "MAIN_COOKING_SCENE_UNMATCHED"
    assert judge(rows, heat_required=False)["fit"]


def test_the_base_named_in_an_assembly_scene_counts_as_seen():
    # 12/19 replay (IoBl1_Q6hj4 3:16-3:40): the baguette is in the description, not in the ingredient list
    topped = {**scene(3, 196, 220, ["plate"], ["훈제연어", "루콜라", "양파"]),
              "visual_evidence": "크림치즈를 바른 바게트에 훈제연어, 루콜라, 양파를 올린다."}
    rows = match_tasks(analysis([topped]), [task("top", "plate", ["바게트", "상추", "훈제연어"], step="s3")],
                       recipe_scope=SALMON_SCOPE)
    assert rows[0]["video_start_sec"] == 196


def test_frying_oil_is_not_a_food_the_recipe_lacks():
    from agent.planning.video_link import foreign_in_scene
    assert foreign_in_scene({"ingredients": ["닭다리살", "튀김기름"], "actions": ["deep_fry"]},
                            {"ingredient_keys": ["닭고기"], "actions": ["deep_fry"]}) is None


def test_a_step_without_its_own_food_keeps_to_its_own_scene_when_the_analysis_mapped_one():
    # 12/19 replay (제육 6 "재워 둔 고기에 양념장을 넣고 버무려 두세요"): linked to the sugar-only clip by "pork + marinate"
    scenes = [_texted(4, 43, 53, ["marinate"], ["돼지고기", "백설탕"], "볼에 담긴 고기에 백설탕을 넣고 조물조물 무친다"),
              _texted(5, 60, 75, ["marinate"], ["돼지고기", "고추장"], "고기에 양념장을 넣고 버무린다")]
    rows = match_tasks(analysis(scenes, [("s6", "s5")]), [{**task("t5", "marinate", [], step="s6"), "generic_food": True}],
                       recipe_scope=JEYUK_SCOPE)
    assert (rows[0]["video_start_sec"], rows[0]["match_basis"]) == (60, "SOURCE_STEP_SCENE")


def test_a_step_without_its_own_food_leaves_the_clip_of_another_task_of_its_step():
    # 12/19 replay (크림소스파스타 t8 "더 끓인 뒤 소금과 후춧가루로 간한다"): took t7's cream-and-milk clip
    clip = [_texted(10, 230, 243, ["boil", "season"], ["생크림", "우유", "소금"], "생크림과 우유를 팬에 붓고 끓이는 모습")]
    rows = rows_by_id(match_tasks(analysis(clip, [("s3", "s10")]), [
        task("t7", "boil", ["우유", "생크림", "바질"], step="s3"),
        {**task("t8", "boil", [], step="s3"), "generic_food": False}], recipe_scope=SCOPE))
    assert rows["t8"]["video_start_sec"] is None


# --- v11: steps a video can show that had no action (12/20, 3rd prod check: 24 of 129) -----------------------------

def test_video_only_step_actions():
    from agent.planning.video_link import video_action
    cases = {"마늘을 얇게 편 썹니다.": "cut", "베이컨을 먹기 좋은 크기로 썬다": "cut", "체에 밭쳐 물기를 뺀다": "drain",
             "찬물에 헹군다": "wash", "물에 담근다": "soak", "숙주 꼬리를 다듬는다": "trim", "냄비에 넣는다": "add",
             "새우 껍질과 내장을 제거하세요": "peel", "도구를 준비하세요": None}
    assert {t: video_action(t) for t in cases} == cases


def test_pouring_oil_over_the_shrimp_is_shown_by_the_shrimp_going_in_not_by_plating():
    # 12/20 prod (감바스 10 "마늘 위에 밑간한 새우를 올리고 … 올리브유를 부으세요"): was linked to the plating clip
    from agent.planning.video_link import video_action
    assert video_action("마늘 위에 밑간한 새우를 올리고 새우가 잠길 정도로 올리브유를 부으세요.") == "add"
    scenes = [_texted(5, 237, 242, ["pan_fry"], ["새우", "마늘"], "마늘이 볶아지는 팬에 손질한 새우를 넣는 모습"),
              _texted(12, 348, 356, ["plate"], ["새우", "마늘", "바질"], "완성된 요리를 그릇에 붓고 바질 잎을 올리는 모습")]
    scope = {"ingredient_keys": ["새우", "마늘", "올리브유", "바질"], "core_keys": ["새우"], "actions": ["pan_fry"]}
    obs = analysis(scenes, [("s8", "s5")])
    rows = match_tasks(obs, [task("t9", "add", ["새우", "마늘"], step="s8")], recipe_scope=scope)
    assert (rows[0]["video_start_sec"], rows[0]["video_end_sec"]) == (237, 242)


def test_a_place_and_flip_step_gets_the_placing_and_the_flipping_clip():
    # 12/20 prod (햄버거 7 "팬에 패티를 올리고 앞뒤로 노릇해지도록 굽습니다"): only the placing clip, no flip
    scenes = [_texted(6, 393, 428, ["pan_fry"], ["소고기 다짐육", "양파"], "달궈진 팬에 패티를 올리고 양파를 올리고 있습니다"),
              _texted(7, 448, 462, ["pan_fry"], ["소고기 다짐육", "양파"], "뒤집개로 패티를 뒤집고 양파를 누르고 있습니다")]
    scope = {"ingredient_keys": ["소고기다짐육", "양파", "햄버거번"], "core_keys": ["소고기다짐육"], "actions": ["pan_fry"]}
    patty = {**task("t5", "pan_fry", [], step="s5"), "generic_food": True, "flip": True}
    rows = match_tasks(analysis(scenes, [("s5", "s6")]), [patty], recipe_scope=scope)
    assert (rows[0]["video_start_sec"], rows[0]["video_end_sec"]) == (393, 462)


def test_one_syllable_foods_and_food_synonyms():
    from agent.planning.video_link import foreign_in_scene, short_foods
    plan = {"ingredients": [{"name": "햄", "recipe_id": "r"}, {"name": "양파", "recipe_id": "r"}, {"name": "대파", "recipe_id": "r"}]}
    step = {"task_id": "r:t3", "recipe_id": "r", "instruction": "볶던 재료에 썰어 둔 햄과 양파를 넣고 볶는다."}
    assert "햄" in short_foods(step, plan)
    assert not short_foods({**step, "instruction": "햄버거 번을 굽는다"}, plan)
    assert foreign_in_scene({"ingredients": ["돈민찌", "녹말물"], "actions": []},
                            {"ingredient_keys": ["돼지고기", "전분"], "actions": []}) is None
    assert foreign_in_scene({"ingredients": ["대파"], "actions": []}, {"ingredient_keys": ["쪽파"], "actions": []}) is None
    assert foreign_in_scene({"ingredients": ["대파"], "actions": []}, {"ingredient_keys": ["양파"], "actions": []})


def test_v11_optional_foods_head_nouns_more_verbs_and_core_heat():
    from agent.planning.video_link import optional_foods, short_foods, video_action
    from agent.reference_video.selection import judge
    assert "월계수잎" in optional_foods("마늘과 페페론치노, 원하면 월계수잎도 넣어 주세요") or \
        "월계수" in optional_foods("마늘과 페페론치노, 원하면 월계수잎도 넣어 주세요")
    plan = {"ingredients": [{"name": "칵테일 새우 (냉동 또는 생새우)", "recipe_id": "r"}]}
    assert "새우" in short_foods({"task_id": "r:t9", "recipe_id": "r", "instruction": "마늘 위에 새우를 올리세요"}, plan)
    for text, want in {"양파를 채 써세요": "cut", "바게트를 토스트한다": "pan_fry", "반죽을 치댑니다": "knead",
                       "김치를 곁들여 내세요": "plate", "새우를 손질하세요": "trim"}.items():
        assert video_action(text) == want, text
    bun = {"match_status": "MATCHED", "action": "pan_fry", "targets": ["햄버거번"], "video_start_sec": 1, "video_end_sec": 9}
    patty = {"match_status": "UNMATCHED", "action": "pan_fry", "targets": [], "video_start_sec": None, "video_end_sec": None}
    assert judge([bun, patty], core={"소고기다짐육"})["unfit_reason"] == "MAIN_COOKING_SCENE_UNMATCHED"


def test_v11_toast_as_a_modifier_done_state_and_loosening_meat():
    from agent.planning.video_link import video_action
    assert video_action("토스트한 바게트 일부에 머스터드를 살짝 바른다") is None  # assembly, not a heat step
    assert video_action("바게트를 올려 살짝 토스트한다") == "pan_fry"
    # 12/20 replay (파스타 9 "파스타를 넣어 삶는다"): a clip of boiled pasta going into the sauce is after the step
    scenes = [_texted(1, 447, 451, ["boil"], ["파스타"], "끓고 있는 소스에 삶은 스파게티면 전량을 넣는 모습")]
    rows = match_tasks(analysis(scenes), [task("t9", "boil", ["파스타"], step="s9")], recipe_scope=SCOPE)
    assert rows[0]["video_start_sec"] is None and rows[0]["unmatched_reason"] == "SCENE_SHOWS_DONE_STATE"


# --- link v10: cooking steps keep plan order ---------------------------------------------------------------------------

CURRY_SCOPE = {"ingredient_keys": ["카레", "고형카레", "물"], "core_keys": ["카레"], "actions": ["boil", "add", "dissolve"]}
CURRY_POT = [{**scene(1, 169, 175, ["boil"], ["카레"]), "visual_evidence": "끓는 냄비에 카레 가루를 넣는다"},
             {**scene(2, 188, 207, ["dissolve"], ["고형카레", "물"]), "visual_evidence": "고형카레를 물에 녹인다"},
             {**scene(3, 208, 213, ["boil"], ["고형카레", "카레"]), "visual_evidence": "녹인 고형카레를 냄비에 붓는다"}]


def test_a_later_cooking_step_never_takes_a_clip_before_the_earlier_cooking_steps(monkeypatch):
    # 12/20 prod (카레라이스 9 "국물을 졸인다"): linked to 169-172, before the roux steps at 188 and 208
    tasks = [task("t5", "dissolve", ["고형카레"], step="s5"), task("t6", "add", ["고형카레"], step="s6"),
             task("t7", "boil", ["카레"], step="s7")]
    data = analysis(CURRY_POT, [("s5", "s2"), ("s6", "s3")])
    rows = rows_by_id(match_tasks(data, tasks, recipe_scope=CURRY_SCOPE))
    assert rows["t5"]["video_start_sec"] == 188 and rows["t6"]["video_start_sec"] == 208
    assert rows["t7"]["video_start_sec"] is None and rows["t7"]["unmatched_reason"] == "SCENE_BEFORE_EARLIER_STEP"
    from agent.planning import video_link
    monkeypatch.setattr(video_link, "_keep_pot_order", lambda *a, **k: None)
    assert rows_by_id(match_tasks(data, tasks, recipe_scope=CURRY_SCOPE))["t7"]["video_start_sec"] == 169

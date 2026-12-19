"""Reference-video search order (TASK 1-2, 12/19): Korean menu name, Korean aliases, English and the dish's own name,
then menu + core ingredients + method, at most six searches and ten watched videos. Offline fakes, no real API."""
import json
from urllib.parse import parse_qs, urlparse

import httpx

from agent.reference_video.languages import LanguageWords, SearchLanguages, search_languages
from agent.reference_video.search import YouTubeClient
from agent.reference_video.selection import GEMINI_CALL_CAP, MAX_ANALYSES, MAX_SEARCHES, select_reference_video
from agent.tests.test_final_reference_video import (GOOD, IDS, DEFAULT_ITEMS, FakeProvider, MemoryCache, curry, item,
                                                    observation, plan, poor)

EN = [item("vidE0000005", "Japanese Curry Rice Recipe with beef and potato", description="easy recipe")]
JA = [item("vidJ0000006", "カレーライスの作り方 牛肉 じゃがいも", description="レシピ")]


class LanguageYouTube:
    """Answers each search with the videos of its relevanceLanguage."""

    def __init__(self, by_language):
        self.by_language, self.searches = by_language, []

    def respond(self, request):
        params = parse_qs(urlparse(str(request.url)).query)
        pool = [i for items in self.by_language.values() for i in items]
        if request.url.path.endswith("/search"):
            language = params["relevanceLanguage"][0]
            self.searches.append((language, params["q"][0], params["regionCode"][0]))
            return httpx.Response(200, json={"items": [{"id": {"videoId": i["id"]}} for i in self.by_language.get(language, [])]})
        wanted = params["id"][0].split(",")
        return httpx.Response(200, json={"items": [i for i in pool if i["id"] in wanted]})

    def __call__(self):
        return YouTubeClient(client=httpx.Client(transport=httpx.MockTransport(self.respond)), api_key="test-only")


def words(native=True, aliases=()):
    return SearchLanguages(english=LanguageWords(language="en", menu="Curry Rice", ingredients=["beef", "potato"]),
                           native=LanguageWords(language="ja", menu="カレーライス", ingredients=["牛肉"]) if native else None,
                           korean_aliases=list(aliases))


def test_korean_fit_never_searches_another_language():
    youtube = LanguageYouTube({"ko": DEFAULT_ITEMS, "en": EN})
    provider = FakeProvider({IDS[1]: observation(GOOD)})
    result = select_reference_video(curry(), provider, plan=plan(), client_factory=youtube,
                                    languages=lambda m, c: (words(), 1))
    assert result["status"] == "SELECTED" and result["match"]["grade"] == "A"
    assert [s[0] for s in youtube.searches] == ["ko"] and youtube.searches[0][1] == "카레라이스 만드는 법"


def test_no_korean_fit_then_english_video_is_selected():
    youtube = LanguageYouTube({"ko": DEFAULT_ITEMS, "en": EN, "ja": JA})
    provider = FakeProvider({IDS[0]: poor(), IDS[1]: poor(), IDS[2]: poor(), "vidE0000005": observation(GOOD)})
    result = select_reference_video(curry(), provider, plan=plan(), client_factory=youtube, languages=lambda m, c: (words(), 1))
    assert [s[0] for s in youtube.searches] == ["ko", "en"]
    assert all(s[2] == "KR" for s in youtube.searches)  # the video must be playable in Korea
    assert youtube.searches[1][1] == "Curry Rice recipe"
    assert result["status"] == "SELECTED" and result["selected_video"]["video_id"] == "vidE0000005"
    assert result["selected_video"]["origin"] == "SEARCH_EN"
    assert next(a for a in result["analyzed"] if a["video_id"] == "vidE0000005")["language"] == "en"
    assert result["api_counts"]["translation_calls"] == 1
    assert any(r["video_start_sec"] is not None for r in result["task_matches"])


def test_full_search_order_and_nothing_forced_when_none_fits():
    youtube = LanguageYouTube({"ko": DEFAULT_ITEMS, "en": EN, "ja": JA})
    provider = FakeProvider({IDS[0]: poor(), IDS[1]: poor(), IDS[2]: poor(), "vidE0000005": poor(), "vidJ0000006": poor()})
    result = select_reference_video(curry(), provider, plan=plan(), client_factory=youtube,
                                    languages=lambda m, c: (words(aliases=["카레밥", "일본식 카레"]), 1))
    # menu, two Korean aliases, English, the dish's own language, then menu + core ingredients (six at most)
    assert [r["kind"] for r in result["searches"]] == ["MENU", "ALIAS", "ALIAS", "ENGLISH", "NATIVE", "MENU_INGREDIENT_METHOD"]
    assert [q for _, q, _ in youtube.searches][:3] == ["카레라이스 만드는 법", "카레밥 만드는 법", "일본식 카레 만드는 법"]
    assert result["status"] == "NO_VIDEO" and result["unselected_reason"] == "NO_FIT_VIDEO" and result["analysis"] is None
    assert result["api_counts"]["youtube_search_calls"] == MAX_SEARCHES == 6
    assert result["api_counts"]["gemini_calls"] == 5  # every distinct candidate watched once, never twice


def test_no_translation_means_korean_only_and_a_failure_never_raises():
    youtube = LanguageYouTube({"ko": DEFAULT_ITEMS, "en": EN})
    provider = FakeProvider({IDS[0]: poor(), IDS[1]: poor(), IDS[2]: poor()})
    result = select_reference_video(curry(), provider, plan=plan(), client_factory=youtube, languages=lambda m, c: (None, 1))
    assert {s[0] for s in youtube.searches} == {"ko"} and result["status"] == "NO_VIDEO"


def test_search_words_come_from_one_cached_call():
    calls = []

    def respond(request):
        calls.append(json.loads(request.content))
        text = json.dumps({"english": {"language": "en", "menu": "Tom Yum Goong", "ingredients": ["shrimp"]},
                           "native": {"language": "th", "menu": "ต้มยำกุ้ง", "ingredients": ["กุ้ง"]}}, ensure_ascii=False)
        return httpx.Response(200, json={"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": text}]}}]})

    client, cache = httpx.Client(transport=httpx.MockTransport(respond)), MemoryCache()
    first, used = search_languages("똠얌꿍", ["새우"], model="gemini-test", cache=cache, client=client)
    again, reused = search_languages("똠얌꿍", ["새우"], model="gemini-test", cache=cache, client=client)
    assert used == 1 and reused == 0 and len(calls) == 1
    assert first.native.language == "th" and again == first


def test_korean_or_unknown_native_language_is_dropped_and_errors_are_quiet():
    def respond(request):
        text = json.dumps({"english": {"language": "en", "menu": "Kimchi stew", "ingredients": []},
                           "native": {"language": "ko", "menu": "김치찌개", "ingredients": []}})
        return httpx.Response(200, json={"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": text}]}}]})

    found, _ = search_languages("김치찌개", [], model="m", client=httpx.Client(transport=httpx.MockTransport(respond)))
    assert found.native is None
    broken = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    assert search_languages("김치찌개", [], model="m", client=broken) == (None, 1)


def test_no_usable_korean_candidate_still_widens_to_other_languages():
    """Live 크림소스파스타: every Korean result failed the title filter, so the search stopped at NO_CANDIDATES."""
    other = [item("vidK0000007", "오늘 저녁 브이로그")]  # not a cooking title for the menu
    youtube = LanguageYouTube({"ko": other, "en": EN})
    provider = FakeProvider({"vidE0000005": observation(GOOD)})
    result = select_reference_video(curry(), provider, plan=plan(), client_factory=youtube, languages=lambda m, c: (words(), 1))
    assert [s[0] for s in youtube.searches] == ["ko", "en"]
    assert result["status"] == "SELECTED" and result["selected_video"]["video_id"] == "vidE0000005"
    none = select_reference_video(curry(), FakeProvider({}), plan=plan(), client_factory=LanguageYouTube({"ko": other}),
                                  languages=lambda m, c: (words(), 1))
    assert none["status"] == "NO_VIDEO" and none["unselected_reason"] == "NO_CANDIDATES"
    assert none["api_counts"]["youtube_search_calls"] == 4 and none["api_counts"]["gemini_calls"] == 0


def test_web_recipe_searches_the_requested_menu_not_the_blog_headline():
    # Prod 12/18: a blog headline as the title searched "똠양꿍 레시피 해장 음식 추천 ... 만드는 법" and found nothing.
    from agent.reference_video.selection import build_query, recipe_menu
    recipe = {**curry(), "title": "카레 레시피 해장 음식 추천 얼큰 새콤한 일본식 카레라이스 황금비율",
              "source": {"kind": "external_web", "requested_menu": "카레라이스"}}
    assert recipe_menu(recipe) == "카레라이스"
    assert build_query(recipe)["text"].startswith("카레라이스 ")
    assert recipe_menu({**curry(), "source": {"kind": "external_web"}}) == recipe_menu(curry())  # older snapshots


def test_external_source_keeps_the_requested_menu():
    from agent.recognition.external_recipe import planning_source_from_external
    parts = {"title": "긴 블로그 제목", "servings": None, "ingredients": [], "steps": ["끓인다"]}
    source = planning_source_from_external(parts, url="https://example.com/a", page_title="긴 블로그 제목", body="본문",
                                           retrieved_at="2026-12-18T00:00:00Z", requested_menu="똠얌꿍")
    assert source["source"]["requested_menu"] == "똠얌꿍" and source["title"] == "긴 블로그 제목"


def test_extra_translated_words_are_trimmed_not_rejected():
    # The wire schema cannot limit list length; a third ingredient used to drop every wider search.
    text = json.dumps({"english": {"language": "en", "menu": "Tom Yum Goong", "ingredients": ["shrimp", "lemongrass", "lime"]},
                       "native": {"language": "TH", "menu": "ต้มยำกุ้ง", "ingredients": ["กุ้ง"]}})
    parsed = SearchLanguages.model_validate_json(text)
    assert parsed.english.ingredients == ["shrimp", "lemongrass"] and parsed.native.language == "th"


def test_next_video_of_a_language_is_watched_when_the_first_is_not_the_dish():
    # Prod 12/18: 크림소스파스타's only analysed English video was "menu unconfirmed" while 5 others had passed.
    two = [item("vidE0000005", "Japanese Curry Rice Recipe beef", description="recipe", views=900),
           item("vidE0000007", "Curry Rice Recipe with beef and potato", description="recipe", views=10),
           item("vidE0000008", "Easy Curry Rice Recipe", description="recipe", views=5)]
    youtube = LanguageYouTube({"ko": DEFAULT_ITEMS, "en": two})
    provider = FakeProvider({IDS[0]: poor(), IDS[1]: poor(), IDS[2]: poor(), "vidE0000007": observation(GOOD, menu=False),
                             "vidE0000005": observation(GOOD), "vidE0000008": observation(GOOD)})
    result = select_reference_video(curry(), provider, plan=plan(), client_factory=youtube, languages=lambda m, c: (words(False), 1))
    english = [a for a in result["analyzed"] if a.get("language") == "en"]
    assert english and english[0]["grade"] == "C" and any(a["grade"] == "A" for a in english)
    assert result["status"] == "SELECTED" and result["match"]["grade"] == "A"
    assert result["api_counts"]["gemini_calls"] <= MAX_ANALYSES


def test_a_number_the_model_could_not_quote_is_dropped_not_the_whole_analysis():
    from agent.reference_video.analysis import analyze_candidates, reference_from_recipe
    from agent.reference_video.search import VideoCandidate
    from agent.reference_video.selection import _keyed
    seen = observation(GOOD).model_dump()
    seen["numeric_evidence"] = [{"value_text": "5개", "quote": "감자 15개", "at_sec": 10, "modality": "AUDIO"},
                                {"value_text": "200g", "quote": "쇠고기 200g", "at_sec": 20, "modality": "AUDIO"}]
    provider = FakeProvider({"vidE0000005": observation(GOOD).model_validate(seen)})
    video = VideoCandidate.model_validate({"video_id": "vidE0000005", "url": "https://www.youtube.com/watch?v=vidE0000005",
                                           "title": "Curry", "channel": "ch", "description": "", "view_count": 1, "duration_sec": 360, "embeddable": True,
                                           "menu_match": True, "selection_reason": "t", "fetched_at": "2026-12-18T00:00:00Z",
                                           "rank": 1}).model_dump()
    out = analyze_candidates([video], reference_from_recipe(_keyed(curry())), provider)
    assert [n["value_text"] for n in out["observation"]["numeric_evidence"]] == ["200g"]
    assert any(m["video_start_sec"] is not None for m in out["step_map"])


def test_plain_grilling_and_resting_in_seasoning_are_actions():
    # Prod 12/18: 제육불고기's "고기 굽기" had no action, so its main cooking scene could never be matched.
    from agent.step_images.actions import classify
    assert classify("양념한 고기를 굽는다") == "pan_fry" and classify("팬에 고기를 구우세요") == "pan_fry"
    assert classify("오븐에 20분 굽는다") == "bake" and classify("구운 고기를 접시에 담는다") == "plate"
    assert classify("고기를 재워 둔다") == "marinate" and classify("버무려 둔 고기를 볶는다") == "stir_fry"


def test_steps_with_nothing_to_show_are_not_counted_against_a_video():
    from agent.reference_video.selection import judge
    row = {"match_status": "UNMATCHED", "video_start_sec": None, "action": None, "unmatched_reason": "NO_VISIBLE_ACTION"}
    shown = {"match_status": "MATCHED", "video_start_sec": 10, "action": "pan_fry", "unmatched_reason": None}
    missed = {"match_status": "UNMATCHED", "video_start_sec": None, "action": "mix",
              "unmatched_reason": "NO_SCENE_WITH_TASK_FOOD_AND_ACTION"}
    verdict = judge([row, row, row, shown, missed, missed])
    assert verdict["video_tasks"] == 3 and verdict["match_rate"] == 0.333 and verdict["fit"] is True
    assert judge([row, missed, missed, missed])["fit"] is False  # an unshown step still counts

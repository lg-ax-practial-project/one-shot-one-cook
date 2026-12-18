"""P0 12/18 TASK 3: when no Korean video fits, the reference-video search widens to English, then to the dish's own
language, with one search and one analysis each and fixed totals. Offline fakes, no real API."""
import json
from urllib.parse import parse_qs, urlparse

import httpx

from agent.reference_video.languages import LanguageWords, SearchLanguages, search_languages
from agent.reference_video.search import YouTubeClient
from agent.reference_video.selection import GEMINI_CALL_CAP, LANGUAGE_GEMINI_CAP, MAX_SEARCHES, select_reference_video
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


def words(native=True):
    return SearchLanguages(english=LanguageWords(language="en", menu="Curry Rice", ingredients=["beef", "potato"]),
                           native=LanguageWords(language="ja", menu="カレーライス", ingredients=["牛肉"]) if native else None)


def test_korean_fit_never_searches_another_language():
    asked = []
    youtube = LanguageYouTube({"ko": DEFAULT_ITEMS, "en": EN})
    provider = FakeProvider({IDS[1]: observation(GOOD)})
    result = select_reference_video(curry(), provider, plan=plan(), client_factory=youtube,
                                    languages=lambda m, c: asked.append(m) or (words(), 1))
    assert result["status"] == "SELECTED" and [s[0] for s in youtube.searches] == ["ko"] and asked == []


def test_no_korean_fit_then_english_video_is_selected():
    youtube = LanguageYouTube({"ko": DEFAULT_ITEMS, "en": EN, "ja": JA})
    provider = FakeProvider({IDS[1]: poor(), IDS[2]: poor(), "vidE0000005": observation(GOOD)})
    result = select_reference_video(curry(), provider, plan=plan(), client_factory=youtube, languages=lambda m, c: (words(), 1))
    assert [s[0] for s in youtube.searches] == ["ko", "en"]
    assert all(s[2] == "KR" for s in youtube.searches)  # the video must be playable in Korea
    assert youtube.searches[1][1] == "Curry Rice beef potato recipe"
    assert result["status"] == "SELECTED" and result["selected_video"]["video_id"] == "vidE0000005"
    assert result["selected_video"]["origin"] == "SEARCH" and result["analyzed"][-1]["language"] == "en"
    assert result["api_counts"]["gemini_calls"] == GEMINI_CALL_CAP + LANGUAGE_GEMINI_CAP
    assert result["api_counts"]["translation_calls"] == 1
    assert any(r["video_start_sec"] is not None for r in result["task_matches"])


def test_then_the_dish_language_and_nothing_forced_when_none_fits():
    youtube = LanguageYouTube({"ko": DEFAULT_ITEMS, "en": EN, "ja": JA})
    provider = FakeProvider({IDS[1]: poor(), IDS[2]: poor(), "vidE0000005": poor(), "vidJ0000006": poor()})
    result = select_reference_video(curry(), provider, plan=plan(), client_factory=youtube, languages=lambda m, c: (words(), 1))
    assert [s[0] for s in youtube.searches] == ["ko", "en", "ja"]
    assert result["status"] == "NO_VIDEO" and result["unselected_reason"] == "NO_FIT_VIDEO" and result["analysis"] is None
    assert result["api_counts"]["youtube_search_calls"] == MAX_SEARCHES
    assert result["api_counts"]["gemini_calls"] == GEMINI_CALL_CAP + 2 * LANGUAGE_GEMINI_CAP


def test_no_translation_means_korean_only_and_a_failure_never_raises():
    youtube = LanguageYouTube({"ko": DEFAULT_ITEMS, "en": EN})
    provider = FakeProvider({IDS[1]: poor(), IDS[2]: poor()})
    result = select_reference_video(curry(), provider, plan=plan(), client_factory=youtube, languages=lambda m, c: (None, 1))
    assert [s[0] for s in youtube.searches] == ["ko"] and result["status"] == "NO_VIDEO"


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
    assert none["api_counts"]["youtube_search_calls"] == MAX_SEARCHES and none["api_counts"]["gemini_calls"] == 0

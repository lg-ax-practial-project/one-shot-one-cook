import copy

import httpx
import pytest

from agent.reference_video.search import (SearchConfig, SearchService, VideoError, YouTubeClient,
                                          duration_seconds, filter_candidate, video_id_from_url)


def item(video_id="abcdefghijk", views=1):
    return {"id": video_id, "snippet": {"title": "김치볶음밥 만드는 법", "description": "맛있는 요리", "channelTitle": "test"},
            "status": {"privacyStatus": "public", "embeddable": True, "uploadStatus": "processed"},
            "contentDetails": {"duration": "PT5M20S"}, "statistics": {"viewCount": str(views)}}


def test_search_batch_rank_cache_and_parameters():
    requests = []
    def respond(request):
        requests.append(request)
        assert request.headers["X-Goog-Api-Key"] == "test-only"
        assert "key=" not in str(request.url)
        if request.url.path.endswith("search"):
            assert dict(request.url.params)["videoEmbeddable"] == "true"
            assert dict(request.url.params)["type"] == "video"
            assert dict(request.url.params)["order"] == "relevance"
            return httpx.Response(200, json={"items": [{"id": {"videoId": x}} for x in ("abcdefghijk", "bcdefghijkl", "abcdefghijk")]})
        assert request.url.params["id"] == "abcdefghijk,bcdefghijkl"
        return httpx.Response(200, json={"items": [item(), item("bcdefghijkl", 999)]})
    now = [100.0]
    service = SearchService(YouTubeClient(client=httpx.Client(transport=httpx.MockTransport(respond)), api_key="test-only"), clock=lambda: now[0])
    result = service.search("김치볶음밥")
    assert result["api_counts"] == {"search_calls": 1, "details_calls": 1}
    assert [v["rank"] for v in result["candidates"]] == [1, 2]
    assert result["candidates"][0]["view_count"] == 999
    assert result["diagnostics"] == {"query": "김치볶음밥 만드는 법", "search_results": 3, "unique_video_ids": 2,
                                     "details_returned": 2, "rejected_by_reason": {}, "final_candidates": 2,
                                     "basis": "YOUTUBE_METADATA_ONLY"}
    assert service.search("김치볶음밥")["cache_hit"]
    assert len(requests) == 2
    now[0] += 86401
    with pytest.raises(VideoError, match="YOUTUBE_REQUEST_BUDGET"):
        service.search("김치볶음밥")


@pytest.mark.parametrize("section,field,value,reason", [
    ("status", "privacyStatus", "private", "NOT_PUBLIC_EMBEDDABLE"),
    ("status", "embeddable", False, "NOT_PUBLIC_EMBEDDABLE"),
    ("contentDetails", "duration", "PT50S", "DURATION"),
    ("contentDetails", "duration", "PT21M", "DURATION"),
    ("contentDetails", "regionRestriction", {"blocked": ["KR"]}, "REGION_RESTRICTED"),
    ("contentDetails", "regionRestriction", {"allowed": ["US"]}, "REGION_RESTRICTED"),
    ("contentDetails", "contentRating", {"ytRating": "ytAgeRestricted"}, "AGE_OR_LIVE_RESTRICTED"),
    ("snippet", "liveBroadcastContent", "live", "AGE_OR_LIVE_RESTRICTED"),
    ("snippet", "title", "김치볶음밥 먹방 레시피", "EXCLUDED_TOPIC"),
    ("snippet", "title", "다른 요리 만드는 법", "MENU_MISMATCH"),
])
def test_filters(section, field, value, reason):
    value_item = copy.deepcopy(item())
    value_item[section][field] = value
    assert filter_candidate(value_item, "김치볶음밥", (), SearchConfig())[1] == reason


@pytest.mark.parametrize("url", ["http://youtu.be/abcdefghijk", "https://evil.com/watch?v=abcdefghijk", "https://youtube.com.evil.com/watch?v=abcdefghijk", "https://youtube.com/watch?v=bad"])
def test_url_rejects_untrusted(url):
    with pytest.raises(VideoError):
        video_id_from_url(url)


def test_urls_and_durations():
    assert video_id_from_url("https://youtu.be/abcdefghijk?t=3") == "abcdefghijk"
    assert video_id_from_url("https://www.youtube.com/watch?v=abcdefghijk") == "abcdefghijk"
    assert duration_seconds("PT1H2M3S") == 3723
    assert duration_seconds("not-duration") == 0


@pytest.mark.parametrize("status,reason,expected", [(403, "quotaExceeded", "YOUTUBE_QUOTA_EXHAUSTED"), (403, "accessNotConfigured", "YOUTUBE_API_DISABLED"), (400, "keyInvalid", "YOUTUBE_KEY_INVALID"), (500, "internal", "YOUTUBE_HTTP_500")])
def test_safe_errors_no_retry(status, reason, expected):
    client = YouTubeClient(api_key="secret-placeholder", client=httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(status, json={"error": {"errors": [{"reason": reason}], "message": "secret-placeholder"}}))))
    with pytest.raises(VideoError, match=expected) as error:
        client.get("search", {})
    assert "secret-placeholder" not in str(error.value)
    assert client.counts["search_calls"] == 1


def titled(title, description="맛있는 요리", duration="PT5M"):
    value = copy.deepcopy(item())
    value["snippet"].update(title=title, description=description)
    value["contentDetails"]["duration"] = duration
    return value


@pytest.mark.parametrize("menu,title,description,expected", [
    ("카레라이스", "쉽게 봤던 카레 알고보면 순서가 중요합니다", "카레 레시피", None),
    ("소고기무국", "얼큰 소고기 뭇국 레시피", "", None),
    ("소고기무국", "쇠고기무국 끓이는 법", "", None),
    ("치킨 가라아게", "홋카이도 스타일 가라아게", "닭다리살 튀기는 법", None),
    ("치킨 가라아게", "일본에서 배운 진짜 가라아게 만들기", "", "MENU_MISMATCH"),
    ("카레라이스", "아들이 입맛 없다 해서 만들어줬더니", "카레 레시피", "MENU_MISMATCH"),
    ("카레라이스", "카레 먹방 레시피", "", "EXCLUDED_TOPIC"),
])
def test_title_aliases_spelling_and_modifiers_are_general(menu, title, description, expected):
    assert filter_candidate(titled(title, description), menu, (), SearchConfig())[1] == expected


def test_duration_allows_short_edits_but_not_shorts():
    assert filter_candidate(titled("김치볶음밥 만드는 법", duration="PT1M10S"), "김치볶음밥", (), SearchConfig())[1] is None
    assert filter_candidate(titled("김치볶음밥 만드는 법", duration="PT45S"), "김치볶음밥", (), SearchConfig())[1] == "DURATION"


def test_video_title_aliases_do_not_change_recipe_menu_resolution():
    from agent.recognition.quality import POLICY
    assert "카레라이스" not in POLICY["menu_aliases"]
    assert POLICY["reference_video"]["title_aliases"]["카레라이스"] == ["카레", "카레밥"]

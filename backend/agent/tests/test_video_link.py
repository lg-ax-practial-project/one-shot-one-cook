"""Service path for a shared video link. Fake YouTube/Gemini/DB: no external call."""
import json

import pytest

from agent.recognition.video_link import VideoLinkError, recognize_video_link

URL = "https://www.youtube.com/watch?v=LNE6AgxoMfo"


class Client:
    def __init__(self, items=None):
        self.counts = {"details_calls": 0}
        self.items = items

    def details(self, ids):
        self.counts["details_calls"] += 1
        if self.items is not None:
            return self.items
        return [{"id": ids[0], "snippet": {"title": "치킨 가라아게 카레 만들기", "description": "요리 레시피",
                                          "channelTitle": "test", "liveBroadcastContent": "none"},
                 "status": {"privacyStatus": "public", "embeddable": True, "uploadStatus": "processed"},
                 "contentDetails": {"duration": "PT10M"}, "statistics": {"viewCount": "10"}}]


class Provider:
    model = "fake-video-model"
    usage = {}

    def __init__(self, identity):
        self.identity = identity
        self.calls = 0

    def ready(self):
        pass

    def _generate(self, body, timeout):
        self.calls += 1
        return json.dumps(self.identity, ensure_ascii=False)


def identity(name, uncertain=False):
    return {"media_observed": True, "cooking_observed": True, "menu_name": name,
            "visual_evidence": "튀긴 닭과 카레", "audio_evidence": None, "uncertain": uncertain}


def catalog(table):
    def recognize(data):
        rows = table.get(data["text"], [])
        return {"status": "CANDIDATES" if rows else "NO_MATCH",
                "candidates": [{"recipe_id": rid, "recipe_version": 1, "menu_name": name} for rid, name in rows]}
    return recognize


def test_composite_menu_offers_one_same_identity_dish_per_component():
    provider = Provider(identity("치킨 가라아게 카레"))
    found = recognize_video_link(URL, client=Client(), provider=provider, recognize=catalog({
        "치킨 가라아게": [("karaage-1", "치킨 가라아게"), ("karaage-beef", "소고기 가라아게")],
        "카레": [("MF-8-v1", "카레라이스"), ("pancake", "카레감자전")],
    }))
    lookup = found["db_lookup"]
    assert lookup["lookup_basis"] == "COMPONENT_DISHES" and lookup["requires_user_confirmation"] is True
    assert [c["recipe_id"] for c in lookup["candidates"]] == ["karaage-1", "MF-8-v1"]
    assert found["identity"]["menu_name"] == "치킨 가라아게 카레" and provider.calls == 1
    assert "다를 수 있어요" in found["notice"]


def test_exact_menu_is_used_first_and_uncertain_identity_never_splits():
    exact = recognize_video_link(URL, client=Client(), provider=Provider(identity("카레라이스")),
                                 recognize=catalog({"카레라이스": [("MF-8-v1", "카레라이스")]}))
    assert exact["db_lookup"]["lookup_basis"] == "EXACT_MENU"
    with pytest.raises(VideoLinkError) as error:
        recognize_video_link(URL, client=Client(), provider=Provider(identity("치킨 가라아게 카레", uncertain=True)),
                             recognize=catalog({}))
    assert error.value.code == "VIDEO_IDENTITY_UNCONFIRMED"


def test_unsupported_or_unavailable_links_fail_without_a_model_call():
    provider = Provider(identity("카레"))
    with pytest.raises(VideoLinkError) as error:
        recognize_video_link("https://www.instagram.com/reel/abc", client=Client(), provider=provider, recognize=catalog({}))
    assert error.value.code == "VIDEO_UNSUPPORTED"
    with pytest.raises(VideoLinkError) as error:
        recognize_video_link(URL, client=Client(items=[]), provider=provider, recognize=catalog({}))
    assert error.value.code == "VIDEO_UNAVAILABLE" and provider.calls == 0

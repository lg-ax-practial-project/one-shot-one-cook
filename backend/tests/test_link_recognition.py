import json

import pytest

from app.repositories.db import Failure
from app.services.link_recognition import recognize_link

URL = "https://www.youtube.com/watch?v=abcdefghijk"


class Client:
    def __init__(self, items=None, error=None):
        self.items, self.error, self.calls = items, error, 0

    def details(self, ids, region="KR"):
        self.calls += 1
        if self.error:
            from agent.reference_video.search import VideoError
            raise VideoError(self.error)
        return self.items if self.items is not None else [video(ids[0])]


def video(video_id, **status):
    return {
        "id": video_id,
        "snippet": {"title": "바삭한 치킨 가라아게 만들기", "channelTitle": "c", "description": ""},
        "status": {"privacyStatus": "public", "embeddable": True, "uploadStatus": "processed", **status},
        "contentDetails": {"duration": "PT5M"},
        "statistics": {},
    }


class Provider:
    model = "test-video-model"

    def __init__(self, **identity):
        self.identity = {
            "media_observed": True, "cooking_observed": True, "menu_name": "치킨 가라아게",
            "visual_evidence": "튀김옷을 입힌 닭고기", "audio_evidence": None, "uncertain": False,
            **identity,
        }
        self.usage, self.calls = [], 0

    def ready(self):
        pass

    def _generate(self, body, timeout):
        self.calls += 1
        assert body["contents"][0]["parts"][1]["fileData"]["fileUri"].endswith("abcdefghijk")
        return json.dumps(self.identity, ensure_ascii=False)


def test_identified_video_returns_menu_name_for_catalog_lookup():
    provider = Provider()
    result = recognize_link({"url": URL}, client=Client(), provider=provider, search=lambda q: [q])
    assert result.next_action == "confirm_menu"
    assert result.dish_name == "치킨 가라아게"
    assert result.recipe_ids == [] and result.source == "video_link"
    assert provider.calls == 1


@pytest.mark.parametrize(
    "client, identity",
    [
        (Client(), {"uncertain": True}),
        (Client(), {"cooking_observed": False}),
        (Client(items=[]), {}),
        (Client(items=[video("abcdefghijk", embeddable=False)]), {}),
    ],
)
def test_unusable_video_asks_for_menu_name(client, identity):
    result = recognize_link({"url": URL}, client=client, provider=Provider(**identity))
    assert result.next_action == "search_by_name"
    assert result.dish_name is None and result.recipe_ids == []


def test_instagram_link_is_not_sent_to_any_provider():
    client, provider = Client(), Provider()
    result = recognize_link(
        {"url": "https://www.instagram.com/reel/abc/"}, client=client, provider=provider
    )
    assert result.next_action == "search_by_name"
    assert client.calls == 0 and provider.calls == 0


def test_configuration_or_network_error_fails_the_job():
    with pytest.raises(Failure) as exc:
        recognize_link({"url": URL}, client=Client(error="YOUTUBE_NOT_CONFIGURED"), provider=Provider())
    assert exc.value.code == "ANALYSIS_UNAVAILABLE"


def test_combined_dish_missing_from_catalog_is_offered_as_parts():
    catalog = {"치킨 가라아게", "카레"}
    result = recognize_link(
        {"url": URL}, client=Client(), provider=Provider(menu_name="치킨 가라아게 카레"),
        search=lambda q: [q] if q in catalog else [],
    )
    assert result.dish_name == "치킨 가라아게 / 카레"


def test_catalog_outage_keeps_the_identified_name():
    def down(q):
        raise ConnectionError("catalog")

    result = recognize_link(
        {"url": URL}, client=Client(), provider=Provider(menu_name="치킨 가라아게 카레"), search=down
    )
    assert result.dish_name == "치킨 가라아게 카레"


def test_link_recognition_is_off_by_default():
    from app.core import config

    assert config.LINK_RECOGNITION_ENABLED is False

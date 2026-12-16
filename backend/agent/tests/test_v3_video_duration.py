"""v3 TASK 4.2: a shared video is accepted from 1 s to 40 min; the Agent's own reference search keeps 60-1,200 s.
Length acceptance only (no paid analysis)."""
import pytest

from agent.reference_video.search import (SHARED_VIDEO_MAX_SECONDS, SearchConfig, filter_candidate,
                                          shared_video_config)
from agent.tests.test_reference_video_search import item


def video(seconds):
    raw = item()
    raw['contentDetails']['duration'] = f'PT{seconds}S'
    return raw


@pytest.mark.parametrize('seconds,shared_ok,search_ok', [
    (55, True, False),      # Shorts
    (60, True, True),
    (1200, True, True),     # 20 min
    (1201, True, False),    # over 20 min
    (2400, True, False),    # 40 min
    (2401, False, False),   # over 40 min
])
def test_shared_and_search_duration_policies(seconds, shared_ok, search_ok):
    shared, reason = filter_candidate(video(seconds), '김치볶음밥 만드는 법', (), shared_video_config())
    assert (shared is not None) is shared_ok and (shared_ok or reason == 'DURATION')
    found, reason = filter_candidate(video(seconds), '김치볶음밥', (), SearchConfig())
    assert (found is not None) is search_ok and (search_ok or reason == 'DURATION')


def test_one_constant_for_every_shared_path():
    import inspect
    from agent.recognition import video_link
    from agent.reference_video import cli
    from playground import video_adapter
    assert SHARED_VIDEO_MAX_SECONDS == 2400
    for module in (video_link, cli, video_adapter):
        source = inspect.getsource(module)
        assert 'shared_video_config()' in source and 'min_seconds=1)' not in source


IDENTITY = {'menu_name': '치킨 난반', 'media_observed': True, 'cooking_observed': True, 'uncertain': False}


@pytest.mark.parametrize('identity,lookup,allowed,need', [
    (IDENTITY, {'status': 'NO_MATCH', 'candidates': []}, True, 'SEARCH'),
    (IDENTITY, {'status': 'NO_MATCH', 'candidates': []}, False, 'NOT_ALLOWED'),
    ({**IDENTITY, 'uncertain': True}, {'status': 'NO_MATCH', 'candidates': []}, True, 'UNCERTAIN'),
    (IDENTITY, {'status': 'CANDIDATES', 'candidates': [{'recipe_id': 'MF-1-v1'}]}, True, None),
    (IDENTITY, {'status': 'UNAVAILABLE', 'candidates': []}, True, None),
])
def test_video_menu_missing_from_db_goes_to_the_allowed_web_search(identity, lookup, allowed, need):
    from playground.video_panel import web_search_need
    assert web_search_need({'identity': identity, 'db_lookup': lookup}, allowed) == need


def test_long_shared_video_gets_a_longer_identify_timeout():
    from types import SimpleNamespace
    from agent.reference_video.analysis import identify_shared_video
    seen = []

    class Provider:
        model = 'unit'
        def ready(self): pass
        def _generate(self, body, timeout):
            seen.append(timeout)
            return '{"media_observed": true, "cooking_observed": true, "menu_name": "카레", "visual_evidence": "x", "audio_evidence": null, "uncertain": false}'
    for seconds in (1200, 2400):
        video = SimpleNamespace(video_id='abcdefghijk', url='https://www.youtube.com/watch?v=abcdefghijk', title='t',
                                channel='c', duration_sec=seconds, model_dump=lambda: {})
        try:
            identify_shared_video(video, Provider())
        except Exception:  # noqa: BLE001 - only the timeout passed to the provider matters here
            pass
    assert seen[:1] == [90] and seen[-1] == 200

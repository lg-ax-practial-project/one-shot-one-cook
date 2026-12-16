"""Handover v2 live E04: the 20-minute khachapuri video was named 카차푸리; Korean recipe pages call it 하차푸리, so
the web recipe step found nothing (MENU_NOT_IN_TITLE) although 하차푸리 finds a verified recipe. The video identity
now carries other Korean spellings of the same dish, and the Playground web step tries them in order only while
nothing was found. No API call here."""
import json

from agent.reference_video.analysis import GeminiVideoProvider, SharedVideoIdentity, identify_shared_video
from agent.tests.test_reference_video_analysis import video
from playground.video_panel import menu_names, menu_request_found

BASE = {'media_observed': True, 'cooking_observed': True, 'menu_name': '카차푸리', 'visual_evidence': '치즈 빵',
        'audio_evidence': None, 'uncertain': False}


def test_other_names_are_korean_spellings_only_and_optional():
    raw = {**BASE, 'other_names': ['하차푸리', 'khachapuri', '하차푸리', '아자룰리 하차푸리', '하차뿌리', '하차뿌리 빵']}
    assert SharedVideoIdentity.model_validate(raw).other_names == ['하차푸리', '아자룰리 하차푸리', '하차뿌리']
    assert SharedVideoIdentity.model_validate(BASE).other_names == []


def test_prompt_asks_for_same_dish_spellings_and_result_keeps_them():
    seen = []

    class Shared(GeminiVideoProvider):
        def _generate(self, body, timeout):
            seen.append(body)
            return json.dumps({**BASE, 'other_names': ['하차푸리']})
    out = identify_shared_video(video(), Shared(model='test-model', client=object()))
    assert out['identity']['other_names'] == ['하차푸리']
    text = seen[0]['contents'][0]['parts'][0]['text']
    assert 'other_names' in text and '다른 요리 이름은 넣지 않는다' in text
    assert 'other_names' not in seen[0]['generationConfig']['responseJsonSchema'].get('required', [])


def test_playground_tries_the_next_spelling_only_while_nothing_was_found():
    assert menu_names({**BASE, 'other_names': ['하차푸리', '카차푸리']}) == ['카차푸리', '하차푸리']
    assert not menu_request_found({'recognition': {'candidates': []}, 'menu_source': {'status': 'NOT_FOUND'}})
    assert menu_request_found({'recognition': {'candidates': []}, 'menu_source': {'status': 'FOUND'}})
    assert menu_request_found({'recognition': {'candidates': [{'recipe_id': 'r'}]}, 'menu_source': None})

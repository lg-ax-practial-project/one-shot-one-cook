"""Handover v2 live check: a khachapuri video was named 치즈빵 (generic category) by the shared-video step, so the
DB lookup and web search looked for cheese bread. The prompt now keeps a dish's own name. Live (Gemini):
Helen Rennie khachapuri → 아자룰리 하차푸리 (2/2), Anna Olson 20-min khachapuri → 하차푸리, chicken curry → 치킨 카레.
No API call here."""
import json

from agent.reference_video.analysis import GeminiVideoProvider, identify_shared_video
from agent.tests.test_reference_video_analysis import video


def test_shared_video_prompt_keeps_the_dish_own_name():
    seen = []

    class Shared(GeminiVideoProvider):
        def _generate(self, body, timeout):
            seen.append(body['contents'][0]['parts'][0]['text'])
            return json.dumps({'media_observed': True, 'cooking_observed': True, 'menu_name': '하차푸리',
                               'visual_evidence': '배 모양 반죽에 치즈를 채워 굽는다', 'audio_evidence': None, 'uncertain': False})
    out = identify_shared_video(video(), Shared(model='test-model', client=object()))
    assert out['identity']['menu_name'] == '하차푸리'
    assert '고유한 이름' in seen[0] and '일반 범주 이름으로 바꾸지 않는다' in seen[0]

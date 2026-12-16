"""Handover v2 live check: a beef stew photo with no rice was named 카레라이스 3/3 because the dish prompt
mapped curry-coloured sauce to curry rice. The prompt now names a staple dish only when the staple is visible.
Live result (gpt-4.1-mini): stew 3/3 → 스튜, curry rice photos stay 카레라이스. No API call here."""
import json

from agent.recognition.dish import recognize_dish


class Capture:
    provider, model = 'capture', 'unit-test'

    def __init__(self):
        self.prompt = None

    def ready(self):
        pass

    def observe(self, image, prompt, schema, timeout):
        self.prompt = prompt
        return json.dumps({'status': 'identified', 'dish_name': '스튜', 'retake': None})


class Resolver:
    limits = None

    def resolve(self, ref):
        from io import BytesIO
        from PIL import Image
        out = BytesIO(); Image.new('RGB', (64, 64), (120, 60, 20)).save(out, 'JPEG')
        return out.getvalue()


def test_prompt_names_a_staple_dish_only_when_the_staple_is_visible():
    provider = Capture()
    result = recognize_dish('img_test', resolver=Resolver(), provider=provider)
    assert result.dish_name == '스튜'
    assert '주식이 보일 때만' in provider.prompt and '주식이 보이지 않고' in provider.prompt
    assert '카레 소스가 얹힌 음식은' not in provider.prompt  # no sauce-colour shortcut to one menu

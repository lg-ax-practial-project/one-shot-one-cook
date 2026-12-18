"""Picture generation for one cooking step (P0 TASK 3-B), shared by the prepared catalog script and the runtime.

`spec_for` turns a planned task into the same spec shape as `specs.json`; `generate` makes one picture with the
OpenAI image model and `review` has a vision model compare it with the step. Only a PASS picture is used, and a
generated picture is only an example of how a step looks: it is never evidence of the user's food, a doneness or a
safety verdict. The cache key covers the recipe, the step's own content, the prompt version and the model, so a
changed step never gets another step's picture.
"""
import base64
import hashlib
import io
import json
import os

WIDTH, HEIGHT = 768, 512
PROMPT_VERSION = 'step-image-gen/v1'
IMAGE_MODEL = os.getenv('STEP_IMAGE_MODEL', 'gpt-image-2.6-sunburst')
REVIEW_MODEL = os.getenv('STEP_IMAGE_REVIEW_MODEL', 'gpt-4.1-mini')

# R06 (12/17): users read the flat illustrations as cartoons. Realistic food photography, no style reference.
# Hands and knife edges warp most often in generated pictures, so the default shot is the prepared result and the
# ingredients on the board, with the knife lying safely aside.
STYLE = ("Realistic food photography of a home kitchen: natural window light, real ingredients and real cookware, "
         "top-down or 45-degree angle, shallow depth of field, true-to-life colors and textures. Not an illustration, "
         "not a cartoon, not 3D render, not painted. Prefer showing the prepared result and the ingredients on the cutting "
         "board or in the pan; if a knife is shown it lies flat beside the board with the blade turned away; no hand close-ups. "
         "No text, letters, numbers, labels, logos, brands or watermarks: the picture must contain no writing of any kind. "
         "One single scene of the step (no panels, no arrows). Nothing unsafe.")

REVIEW_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["ingredients_match", "action_match", "tools_match", "state_match", "unsafe", "extra_items",
                 "text_or_logo", "cartoon", "verdict", "notes"],
    "properties": {
        "ingredients_match": {"type": "boolean"}, "action_match": {"type": "boolean"},
        "tools_match": {"type": "boolean"}, "state_match": {"type": "boolean"},
        "unsafe": {"type": "boolean"}, "extra_items": {"type": "array", "items": {"type": "string"}},
        "text_or_logo": {"type": "boolean"}, "cartoon": {"type": "boolean"}, "verdict": {"type": "string", "enum": ["PASS", "FAIL"]},
        "notes": {"type": "string"},
    },
}


def prompt_for(spec):
    lines = [STYLE, '', 'Show this cooking step (Korean description):',
             f"- Action: {spec['action_ko']}", f"- Ingredients: {', '.join(spec['ingredients'])}",
             f"- Tools: {', '.join(spec['tools'])}", f"- Before: {spec['before']}", f"- Expected look after: {spec['after']}",
             f"- Recipe step text (context only, never write it in the picture): {spec['instruction']}"]
    if spec.get('safety'):
        lines.append(f"- Safety in the picture: {spec['safety']}")
    lines.append('Show only what is listed. Do not add other ingredients, garnish, tools or steps.')
    return '\n'.join(lines)


def fit(raw):
    from PIL import Image
    image = Image.open(io.BytesIO(raw)).convert('RGB')
    ratio = WIDTH / HEIGHT
    w, h = image.size
    if w / h > ratio:
        nw = int(h * ratio); image = image.crop(((w - nw) // 2, 0, (w - nw) // 2 + nw, h))
    else:
        nh = int(w / ratio); image = image.crop((0, (h - nh) // 2, w, (h - nh) // 2 + nh))
    out = io.BytesIO()
    image.resize((WIDTH, HEIGHT), Image.LANCZOS).save(out, 'JPEG', quality=86, optimize=True)
    return out.getvalue()


def generate(client, model, spec):
    result = client.images.generate(model=model, prompt=prompt_for(spec), size='1536x1024', n=1)
    return fit(base64.b64decode(result.data[0].b64_json))


def review(client, model, spec, data):
    if 'action_ko' not in spec:
        return None
    ask = ("You check an example picture for a cooking step card. Compare the picture with the step below. "
           "ingredients_match: the listed ingredients are shown and recognisable. action_match: the action is what is "
           "shown. tools_match: the listed tools are shown and no conflicting tool. state_match: the look fits the "
           "before/after description. unsafe: anything unsafe (overfilled hot oil, hands in hot oil, knife toward hand, "
           "raw and cooked food touching, a knife blade toward a hand, etc.). cartoon: drawn, illustrated, cartoon or 3D-render look "
           "instead of a realistic photograph. extra_items: ingredients or tools that are not listed. text_or_logo: any "
           "letters, numbers, logo or watermark. verdict PASS only when the first four are true, unsafe and text_or_logo "
           "and cartoon are false and extra_items has nothing misleading. notes in Korean, one sentence.\n\n" + prompt_for(spec))
    url = 'data:image/jpeg;base64,' + base64.b64encode(data).decode()
    result = client.chat.completions.create(model=model, messages=[{'role': 'user', 'content': [
        {'type': 'text', 'text': ask}, {'type': 'image_url', 'image_url': {'url': url}}]}],
        response_format={'type': 'json_schema', 'json_schema': {'name': 'review', 'strict': True, 'schema': REVIEW_SCHEMA}})
    return json.loads(result.choices[0].message.content)



ACTION_KO = {
    'dice': '깍둑썰기', 'julienne': '채썰기', 'mince': '다지기', 'bias_slice': '어슷썰기', 'round_slice': '송송 썰기',
    'half_moon': '반달썰기', 'slice': '얇게 썰기', 'cut': '알맞은 크기로 썰기', 'cut_meat': '고기 손질하기', 'grate': '강판에 갈기',
    'wash': '씻기', 'peel': '껍질 벗기기', 'knead': '반죽하기', 'coat': '가루나 반죽 옷 입히기', 'marinate': '양념에 버무려 재우기',
    'mix': '섞기', 'beat_egg': '달걀 풀기', 'dissolve': '풀어 녹이기', 'deep_fry': '기름에 튀기기', 'pan_fry': '팬에 부치거나 굽기',
    'stir_fry': '팬에 볶기', 'boil': '냄비에 끓이기', 'bake': '오븐에 굽기', 'season': '간 맞추기', 'plate': '그릇에 담기',
}
TOOLS = {
    'deep_fry': ['깊은 냄비', '튀김 집게'], 'pan_fry': ['프라이팬', '뒤집개'], 'stir_fry': ['프라이팬', '나무 주걱'],
    'boil': ['냄비', '국자'], 'bake': ['오븐', '오븐 팬'], 'plate': ['접시'], 'grate': ['강판', '볼'],
    'mix': ['볼', '주걱'], 'beat_egg': ['볼', '거품기'], 'dissolve': ['볼', '숟가락'], 'marinate': ['볼'], 'coat': ['볼', '쟁반'],
    'knead': ['볼'], 'wash': ['볼', '체'], 'peel': ['필러', '도마'], 'season': ['작은 그릇', '계량스푼'],
}


def _names(task):
    return [i.get('name') for i in task.get('ingredients') or [] if isinstance(i, dict) and i.get('name')]


def content_hash(task, plan):
    """The step's own content: what the picture has to show. Display order, timers or ids do not change it."""
    from .fallback import task_action_of
    versions = {r.get('recipe_id'): r.get('version') for r in plan.get('recipes') or [] if isinstance(r, dict)}
    data = [task.get('recipe_id'), versions.get(task.get('recipe_id')), task.get('instruction') or '',
            sorted(_names(task)), task_action_of(task, plan)]
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, default=str).encode()).hexdigest()


def cache_key(task, plan, model=None):
    return hashlib.sha256(json.dumps([task.get('recipe_id'), content_hash(task, plan), PROMPT_VERSION,
                                      model or IMAGE_MODEL]).encode()).hexdigest()


def spec_for(task, plan):
    """specs.json shape for a planned task, from the plan only (the step text is context, never written)."""
    from .fallback import task_action_of
    from .match import is_seasoning
    action = task_action_of(task, plan)
    names = _names(task)
    main = [n for n in names if not is_seasoning(n)] or names
    title = task.get('title') or ''
    return {'action_ko': ACTION_KO.get(action, title or '조리 단계'), 'ingredients': main[:6] or ['(재료는 단계 설명 참고)'],
            'tools': TOOLS.get(action, ['도마', '칼'] if action in {'dice', 'julienne', 'mince', 'bias_slice', 'round_slice',
                                                                     'half_moon', 'slice', 'cut', 'cut_meat'} else ['조리 도구']),
            'before': '단계 시작 전 재료', 'after': f'{title or ACTION_KO.get(action, "이 단계")}를 마친 모습',
            'instruction': (task.get('instruction') or '')[:300], 'action': action}


def client(timeout=120):
    from openai import OpenAI
    return OpenAI(timeout=timeout, max_retries=0)

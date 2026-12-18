"""Prepare the step card example pictures (step-images/v1) ahead of time.

Reads agent/step_images/specs.json, makes each missing picture once (reused file, or one image generation call),
has a vision model compare it with the step it must show, and writes agent/step_images/catalog.json.
Planning and Cooking never call this: they only read catalog.json and the files.

  python scripts/generate_step_images.py --dry-run          # list what would be made, no API call
  python scripts/generate_step_images.py                    # make missing pictures, review, write catalog
  python scripts/generate_step_images.py --only common-boil --force
  python scripts/generate_step_images.py --catalog-only     # rebuild catalog.json from specs and content_review.json

After a picture is made, open it and record what it really shows in agent/step_images/content_review.json
(depicted_ingredients, action, ingredient_neutral, the file's sha256). Matching uses only pictures whose current file
has such a record; a regenerated file needs a new record. This is a content check, not human approval:
catalog human_review stays NOT_REVIEWED until a person approves the picture.

Environment: OPENAI_API_KEY, STEP_IMAGE_MODEL (default gpt-image-2.6-sunburst),
STEP_IMAGE_REVIEW_MODEL (default gpt-4.1-mini). Other model settings are not read or changed.
"""
import argparse
import base64
import hashlib
import io
import json
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
ROOT = BACKEND / 'agent' / 'step_images'
SPECS = ROOT / 'specs.json'
CATALOG = ROOT / 'catalog.json'
CONTENT_REVIEW = ROOT / 'content_review.json'
ASSETS = ROOT / 'assets'
WIDTH, HEIGHT = 768, 512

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


def apply_content_review(entry, record, sha):
    """Copy the recorded content of this exact file into the catalog entry; otherwise mark it unchecked."""
    for key in ('depicted_ingredients', 'ingredient_neutral', 'depicted_unidentified', 'menu_specific'):
        entry.pop(key, None)
    if record and record.get('status') == 'CHECKED' and record.get('sha256') == sha:
        entry['action'] = record['action']
        entry.update({k: record[k] for k in ('depicted_ingredients', 'ingredient_neutral', 'depicted_unidentified',
                                             'menu_specific')})
        entry['content_review'] = {k: record.get(k) for k in ('status', 'by', 'at', 'notes')}
    else:
        entry['content_review'] = {'status': 'NOT_CHECKED', 'notes': '그림 내용 확인 기록 없음(또는 파일이 바뀜): 매칭에 쓰지 않음'}
    return entry


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--force', action='store_true', help='make the picture again even if the file exists')
    parser.add_argument('--only', action='append', default=[])
    parser.add_argument('--review-only', action='store_true', help='review existing files again, no generation')
    parser.add_argument('--max-generations', type=int, default=40, help='hard cap on image generation calls in this run')
    parser.add_argument('--catalog-only', action='store_true', help='no API call: rebuild catalog.json only')
    args = parser.parse_args(argv)
    reviews = (json.loads(CONTENT_REVIEW.read_text(encoding='utf-8'))['assets'] if CONTENT_REVIEW.exists() else {})
    specs = json.loads(SPECS.read_text(encoding='utf-8'))['assets']
    old = {a['asset_id']: a for a in json.loads(CATALOG.read_text(encoding='utf-8'))['assets']} if CATALOG.exists() else {}
    image_model = os.getenv('STEP_IMAGE_MODEL', 'gpt-image-2.6-sunburst')
    review_model = os.getenv('STEP_IMAGE_REVIEW_MODEL', 'gpt-4.1-mini')
    client = None
    out, generated = [], 0
    for spec in specs:
        target = ASSETS / spec['file']
        chosen = not args.only or spec['asset_id'] in args.only
        entry = dict(old.get(spec['asset_id']) or {})
        make = chosen and (args.force or not target.exists()) and not args.review_only and not args.catalog_only
        if args.dry_run:
            print(('MAKE ' if make else 'keep ') + spec['asset_id'], '(reuse)' if spec.get('reuse_from') else '')
            continue
        if make:
            target.parent.mkdir(parents=True, exist_ok=True)
            if spec.get('reuse_from'):
                shutil.copyfile(BACKEND / spec['reuse_from'], target)
                entry.update(origin='reused', origin_ref='frontend/assets/prototype_v7 (PR #237)', model=None)
            else:
                if generated >= args.max_generations:
                    raise SystemExit(f'generation cap {args.max_generations} reached before {spec["asset_id"]}')
                client = client or __import__('openai').OpenAI()
                generated += 1
                target.write_bytes(generate(client, image_model, spec))
                entry.update(origin='generated', model=image_model, prompt=prompt_for(spec))
            entry['made_at'] = datetime.now(timezone.utc).isoformat(timespec='seconds')
            entry.pop('auto_review', None)
        if target.exists() and chosen and not args.catalog_only and (make or args.review_only or 'auto_review' not in entry):
            client = client or __import__('openai').OpenAI()
            result = review(client, review_model, spec, target.read_bytes())
            entry['auto_review'] = ({'model': review_model, **result} if result else
                                    {'model': None, 'verdict': 'PASS', 'notes': '기존 Flutter 고정 그림 재사용(동작 모양 예시)'})
            print(spec['asset_id'], entry['auto_review']['verdict'], entry['auto_review'].get('notes', ''))
        keep = {k: spec[k] for k in ('asset_id', 'kind', 'action', 'file', 'alt', 'recipe_id', 'recipe_version', 'source_step',
                                     'ingredients_any', 'ingredient_tags', 'category_tags') if k in spec}
        entry.update(keep)
        entry.setdefault('human_review', 'NOT_REVIEWED')
        if target.exists():
            entry['sha256'] = hashlib.sha256(target.read_bytes()).hexdigest()
        apply_content_review(entry, reviews.get(spec['asset_id']), entry.get('sha256'))
        entry['usable'] = bool(target.exists() and (entry.get('auto_review') or {}).get('verdict') == 'PASS'
                               and entry.get('human_review') != 'REJECTED')
        out.append(entry)
    if args.dry_run:
        return 0
    CATALOG.write_text(json.dumps({'contract': 'step-images/v1', 'assets': out}, ensure_ascii=False, indent=1) + '\n',
                       encoding='utf-8')
    print('usable', sum(a['usable'] for a in out), '/', len(out))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

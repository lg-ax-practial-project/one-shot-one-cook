"""Example pictures for the cooking step card (step-images/v1).

A fixed, file-based lookup run after a plan is final. It reads the plan and never changes it: no model call,
no image generation, no I/O beyond the bundled catalog. Pictures only help the user understand how to do a
step; they never stand for the user's food, a doneness or a safety verdict, and a missing picture changes
nothing (the step card falls back to its text).

Every catalog picture carries what it really shows, read by looking at the file (`depicted_ingredients`,
`action`), and a `content_review` record of that check. A picture whose content was not checked is never used.

Priority (final agent fixes, TASK 1.2):
  1. source/menu - a picture made for this recipe version, source step and action. It must still show the
                   step's own ingredients (the step's targets are a subset of what the picture shows).
  2. common      - a picture of the same action that shows exactly the step's target ingredients, no more and
                   no fewer: a potato-and-carrot dice is not shown for potato alone or for potato, onion and carrot.
  3. neutral     - a picture of the same action that shows no specific food (`ingredient_neutral`).
  4. none        - text only, reason NO_MATCHING_ASSET.
Actions compare exactly: a dice picture is never shown for julienne, a sliced picture never for mincing.
Ingredient names compare after the shared alias table (recommendation/name_policy.json: 닭다리살 = 닭고기,
소고기 = 쇠고기). Seasonings, water and oil are the medium, not the target. Each answer carries the asset's
human-review state so an unreviewed picture is never presented as reviewed.
"""
import json
import re
from functools import lru_cache
from pathlib import Path

from .actions import CUTS, check_action, clean, task_action

ROOT = Path(__file__).resolve().parent
CATALOG = ROOT / 'catalog.json'
ASSET_DIR = ROOT / 'assets'
URL_PREFIX = 'step-images/'  # served path; Backend/app map it to their static host (STEP 6)
CONTRACT = 'step-images/v1'
CODE_TASK = re.compile(r':(?:prepare-tools|hygiene-initial|safety-[\w-]+|wash-[\w-]+|handwash-[\w-]+)$')
REASONS = ('MATCHED', 'CHECK_OR_SAFETY_TEXT_ONLY', 'NO_PICTURED_ACTION', 'NO_MATCHING_ASSET', 'ASSET_FILE_MISSING')

# Seasonings, liquids and frying oil change no picture: the step's subject is the food they go on.
SEASONINGS = {'소금', '후추', '후춧가루', '설탕', '물', '찬물', '뜨거운물', '따뜻한물', '식용유', '기름', '튀김용기름', '올리브오일',
              '올리브유', '참기름', '들기름', '간장', '진간장', '국간장', '식초', '깨', '통깨', '참깨', '맛술', '미림', '청주',
              '물엿', '올리고당', '꿀', '굵은소금', '꽃소금', '후추가루', '깨소금'}
SEASONING_ENDINGS = ('후추', '기름', '소금', '간장')
# White wheat flours look the same in a picture; the shared alias table keeps them apart for recipes.
FLOURS = {'강력분': '밀가루', '중력분': '밀가루', '박력분': '밀가루', '밀가루': '밀가루'}
# A raw meat head noun names the prepared food in later steps ("밑간한 닭에", "튀긴 닭을").
HEAD_NOUNS = ('닭', '쇠고기', '소고기', '돼지고기')


@lru_cache(maxsize=4)
def _load(path):
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    if data.get('contract') != CONTRACT:
        raise ValueError('unknown step image catalog')
    return tuple(a for a in data['assets'] if a.get('usable'))


def catalog(path=CATALOG):
    try:
        return _load(str(path))
    except Exception:
        return ()


def _analysis(plan):
    out = {}
    for item in plan.get('recipe_analysis') or []:
        for task_id, info in ((item or {}).get('tasks') or {}).items():
            if isinstance(info, dict):
                out[task_id] = info
    return out


def _versions(plan):
    return {r.get('recipe_id'): r.get('version') for r in plan.get('recipes') or [] if isinstance(r, dict)}


def _words(task):
    names = [i.get('name') for i in task.get('ingredients') or [] if isinstance(i, dict)]
    return ' '.join([task.get('instruction') or '', *[n for n in names if n]])


def _fits(asset, words):
    need = asset.get('ingredients_any') or []
    return not need or any(n in words for n in need)


def _plain(name):
    name = re.sub(r'\[[^\]]*\]|\([^)]*\)', ' ', name or '').split('/')[0]
    name = re.sub(r'\s*(?:\d.*|적당량|약간|조금|다진\s*것|간\s*것|채썬\s*것|썬\s*것)$', '', name.strip())
    return re.sub(r'\s+', '', name)


def ingredient_key(name):
    """Comparison key: the shared alias table, then one key for the white wheat flours."""
    from agent.recommendation.normalization import ingredient_key as alias_key
    plain = _plain(name)
    if not plain:
        return ''
    key = alias_key(plain)
    return FLOURS.get(key, key)


def is_seasoning(name):
    plain = _plain(name)
    return not plain or plain in SEASONINGS or plain.endswith(SEASONING_ENDINGS)


def _recipe_names(plan, recipe_id):
    names = []
    for row in plan.get('ingredients') or []:
        if isinstance(row, dict) and row.get('recipe_id') in (None, recipe_id):
            names += [row.get(k) for k in ('name', 'display_name') if row.get(k)]
    return names


def _mentioned(text, names):
    """Names of the recipe's ingredients written in the step text (head nouns count for meat)."""
    found = []
    for name in names:
        plain = _plain(name)
        if len(plain) >= 2 and plain in text.replace(' ', ''):
            found.append(plain)
    found += [h for h in HEAD_NOUNS if h in text]
    return found


def targets(task, plan, action=None):
    """Comparison keys of the food this step acts on, seasonings left out.

    A cutting step works on its own listed ingredients ("쇠고기만 손질하세요" lists 쇠고기 only, even when the
    sentence names the vegetables cut before). Other steps also work on the food the sentence names
    ("밑간한 닭에 풀어 놓은 달걀을 섞으세요" lists nothing).
    """
    recipe_id = task.get('recipe_id') or (task.get('task_id') or '').split(':', 1)[0]
    listed = [i.get('name') for i in task.get('ingredients') or [] if isinstance(i, dict) and i.get('name')]
    listed = [n for n in listed if not is_seasoning(n)]
    text = clean(re.split(r'사용량\s*\(|사용량\s*:', task.get('instruction') or '')[0])
    named = [n for n in _mentioned(text, set(_recipe_names(plan, recipe_id)) | set(listed)) if not is_seasoning(n)]
    chosen = listed if (action in CUTS and listed) else listed + named
    return frozenset(k for k in (ingredient_key(n) for n in chosen) if k)


def _shown(asset):
    return frozenset(k for k in (ingredient_key(n) for n in asset.get('depicted_ingredients') or []) if k)


def _checked(asset):
    """Only a picture whose real content was looked at and recorded can be matched."""
    review = asset.get('content_review') or {}
    return review.get('status') == 'CHECKED' and 'depicted_ingredients' in asset and asset.get('action')


def _menu_fits(asset, wanted, recipe_id, version, step, action, words):
    shown = _shown(asset)
    return (asset['kind'] in ('source', 'menu') and asset.get('recipe_id') == recipe_id
            and asset.get('recipe_version') == version and step is not None and asset.get('source_step') == step
            and asset.get('action') == action and _fits(asset, words) and not asset.get('depicted_unidentified')
            and wanted <= shown)


def _common_fits(asset, wanted, action, words):
    if asset['kind'] != 'common' or asset.get('action') != action or not _fits(asset, words):
        return None
    if asset.get('ingredient_neutral') and not asset.get('depicted_ingredients'):
        return 'neutral'
    if not asset.get('depicted_unidentified') and wanted and _shown(asset) == wanted:
        return 'ingredient'
    return None


def image_for_task(task, plan, assets=None, asset_dir=ASSET_DIR):
    """(picture or None, reason). picture = {image_url, image_source, image_alt, asset_id, action, match, ...}."""
    assets = catalog() if assets is None else assets
    assets = [a for a in assets if _checked(a)]
    task_id = task.get('task_id') or ''
    check = task.get('task_type') == 'CHECK' or bool(CODE_TASK.search(task_id))
    info = _analysis(plan).get(task_id) or {}
    action = check_action(task) if check else task_action(task, info.get('source_instruction'))
    if check and action is None:
        return None, 'CHECK_OR_SAFETY_TEXT_ONLY'
    if check:  # never menu specific: the common tools picture, or the cut-open piece of the very same meat
        wanted = targets(task, plan, action)
        fitting = [(level, a) for a in assets for level in [_common_fits(a, wanted, action, _words(task))] if level]
        for level, a in sorted(fitting, key=lambda r: r[0] != 'ingredient'):
            picture, why = _picture(a, action, asset_dir, level, wanted)
            if picture:
                return picture, why
        return None, 'ASSET_FILE_MISSING' if fitting else 'NO_MATCHING_ASSET'
    if action is None:
        return None, 'NO_PICTURED_ACTION'
    recipe_id = task.get('recipe_id') or task_id.split(':', 1)[0]
    version = _versions(plan).get(recipe_id)
    step = info.get('source_step')
    words = _words(task)
    wanted = targets(task, plan, action)
    ranked = []
    for kind_order, kind in enumerate(('source', 'menu')):
        ranked += [(kind_order, 'menu', a) for a in assets
                   if a['kind'] == kind and _menu_fits(a, wanted, recipe_id, version, step, action, words)]
    for a in assets:
        level = _common_fits(a, wanted, action, words)
        if level:
            ranked.append((2 if level == 'ingredient' else 3, level, a))
    missing = False
    for _, level, a in sorted(ranked, key=lambda r: r[0]):
        picture, why = _picture(a, action, asset_dir, level, wanted)
        if picture:
            return picture, why
        missing = True  # a listed asset whose file is not shipped yet falls through to the next fitting one
    return None, 'ASSET_FILE_MISSING' if missing else 'NO_MATCHING_ASSET'


def _picture(asset, action, asset_dir, level, wanted):
    if not (Path(asset_dir) / asset['file']).is_file():
        return None, 'ASSET_FILE_MISSING'
    return {'image_url': URL_PREFIX + asset['file'], 'image_source': asset['kind'], 'image_alt': asset['alt'],
            'asset_id': asset['asset_id'], 'action': action, 'match': level,
            'depicted_ingredients': list(asset.get('depicted_ingredients') or []),
            'task_targets': sorted(wanted),
            'human_review': asset.get('human_review') or 'NOT_REVIEWED'}, 'MATCHED'


def step_images(plan, assets=None, asset_dir=ASSET_DIR):
    """{task_id: picture} for the tasks that have a fitting picture. Never raises: any failure means no pictures."""
    try:
        tasks = plan.get('cooking_tasks') or []
        out = {}
        for task in tasks:
            picture, _ = image_for_task(task, plan, assets, asset_dir)
            if picture:
                out[task['task_id']] = picture
        return out
    except Exception:
        return {}


def image_report(plan, assets=None, asset_dir=ASSET_DIR):
    """[{task_id, title, action, targets, asset_id, reason}] for every task: used by the review script and tests."""
    rows = []
    for task in plan.get('cooking_tasks') or []:
        info = _analysis(plan).get(task.get('task_id')) or {}
        check = task.get('task_type') == 'CHECK' or bool(CODE_TASK.search(task.get('task_id') or ''))
        action = check_action(task) if check else task_action(task, info.get('source_instruction'))
        picture, why = image_for_task(task, plan, assets, asset_dir)
        rows.append({'task_id': task.get('task_id'), 'title': task.get('title'), 'action': action,
                     'targets': sorted(targets(task, plan, action)) if action else [],
                     'asset_id': picture and picture['asset_id'], 'match': picture and picture['match'], 'reason': why})
    return rows


def local_file(image_url, asset_dir=ASSET_DIR):
    """Local file for a step-images URL, or None (unknown prefix, path escape or missing file)."""
    if not isinstance(image_url, str) or not image_url.startswith(URL_PREFIX):
        return None
    base = Path(asset_dir).resolve()
    path = (base / image_url[len(URL_PREFIX):]).resolve()
    return path if base in path.parents and path.is_file() else None

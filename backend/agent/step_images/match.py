"""Example pictures for the cooking step card (step-images/v1).

A fixed, file-based lookup run after a plan is final. It reads the plan and never changes it: no model call,
no image generation, no I/O beyond the bundled catalog. Pictures only help the user understand how to do a
step; they never stand for the user's food, a doneness or a safety verdict, and a missing picture changes
nothing (the step card falls back to its text).

Priority (handover "원카드 예시 이미지" 5.2, F22):
  1. source  - the recipe's own step picture, when the catalog lists one for this recipe step and action
  2. menu    - a prepared picture for this recipe version, source step and action
  3. common  - a prepared picture of the cooking action showing the step's own ingredient
  4. common  - a prepared picture of the action for the same food category (raw meat, seafood, vegetable, ...)
  5. common  - a picture of the action that shows no specific food
  6. none    - text only
A picture never shows a food category that conflicts with the step's ingredients: raw meat cut on a step that
handles vegetables only, or vegetables on a step that cuts beef (F22). Each answer carries the asset's
human-review state so an unreviewed picture is never presented as reviewed.
"""
import json
import re
from functools import lru_cache
from pathlib import Path

from .actions import task_action

SAFETY_RULES = Path(__file__).resolve().parents[1] / 'planning' / 'safety_rules.json'

ROOT = Path(__file__).resolve().parent
CATALOG = ROOT / 'catalog.json'
ASSET_DIR = ROOT / 'assets'
URL_PREFIX = 'step-images/'  # served path; Backend/app map it to their static host (STEP 6)
CONTRACT = 'step-images/v1'
CODE_TASK = re.compile(r':(?:prepare-tools|hygiene-initial|safety-[\w-]+|wash-[\w-]+|handwash-[\w-]+)$')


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


@lru_cache(maxsize=1)
def _animal_terms():
    """Meat and seafood names from the reviewed safety table (planning/safety_rules.json), plus generic words."""
    try:
        rules = json.loads(SAFETY_RULES.read_text(encoding='utf-8'))
        meat, seafood = list(rules['meat']['terms']), list(rules['seafood']['terms'])
    except Exception:
        meat, seafood = [], []
    return {'meat': tuple(meat + ['고기', '닭', '삼겹', '목살', '갈비', '안심', '등심', '다짐육', '베이컨', '햄']),
            'seafood': tuple(seafood)}


ANIMAL = frozenset({'meat', 'seafood'})
# Cutting a raw animal ingredient is shown by the raw-meat cutting picture, whatever the cut is called.
ANIMAL_CUTS = {'dice': 'cut_meat', 'slice': 'cut_meat'}


def _subject(task):
    """(ingredient names, food categories) the step works on: its own ingredients, else its instruction."""
    names = [i.get('name') for i in task.get('ingredients') or [] if isinstance(i, dict) and i.get('name')]
    text = ' '.join(names) or (task.get('instruction') or '')
    terms = _animal_terms()
    categories = {c for c, words in terms.items() if any(w in text for w in words)}
    return names, categories


def _conflicts(asset, categories):
    shown = set(asset.get('category_tags') or ['any'])
    if 'any' in shown:
        return False
    animal = categories & ANIMAL
    if animal:
        return not (animal & shown)  # a vegetable picture on a beef step
    return bool(shown & ANIMAL) and not (shown - ANIMAL - {'egg'})  # a raw-meat picture on a vegetable step


def _common_rank(asset, names, categories):
    """3: shows the step's ingredient, 4: same food category, 5: no specific food. Lower is better."""
    tags = asset.get('ingredient_tags') or []
    if tags and any(t in n or n in t for t in tags for n in names):
        return 3
    shown = set(asset.get('category_tags') or ['any'])
    if 'any' in shown:
        return 5
    return 4


def image_for_task(task, plan, assets=None, asset_dir=ASSET_DIR):
    """(picture or None, reason). picture = {image_url, image_source, image_alt, asset_id, action}."""
    assets = catalog() if assets is None else assets
    task_id = task.get('task_id') or ''
    if task.get('task_type') == 'CHECK' or CODE_TASK.search(task_id):
        return None, 'CHECK_OR_SAFETY_TEXT_ONLY'
    info = _analysis(plan).get(task_id) or {}
    action = task_action(task, info.get('source_instruction'))
    if action is None:
        return None, 'NO_PICTURED_ACTION'
    recipe_id = task.get('recipe_id') or task_id.split(':', 1)[0]
    version = _versions(plan).get(recipe_id)
    step = info.get('source_step')
    words = _words(task)
    names, categories = _subject(task)
    for kind in ('source', 'menu'):
        for a in assets:
            if (a['kind'] == kind and a.get('recipe_id') == recipe_id and a.get('recipe_version') == version
                    and step is not None and a.get('source_step') == step and a.get('action') == action
                    and _fits(a, words) and not _conflicts(a, categories)):
                return _picture(a, action, asset_dir)
    wanted = [action]
    if categories & ANIMAL and action in ANIMAL_CUTS:
        wanted.append(ANIMAL_CUTS[action])
    ranked = []
    for order, act in enumerate(wanted):
        for a in assets:
            if (a['kind'] == 'common' and a.get('action') == act and _fits(a, words)
                    and not _conflicts(a, categories)):
                rank = _common_rank(a, names, categories)
                # F22: a raw-meat or seafood picture of one food (쇠고기 깍둑썰기) shows only that food. Only the
                # generic animal cut (cut_meat) may stand for the whole category; 닭다리살 never gets the beef photo.
                if rank > 3 and categories & ANIMAL and set(a.get('category_tags') or ()) & ANIMAL and order == 0:
                    continue
                ranked.append((rank, order, a))
    if ranked:
        ranked.sort(key=lambda r: (r[0], r[1]))
        # A listed asset whose file is not shipped yet falls through to the next fitting one.
        for _, _, a in ranked:
            picture, why = _picture(a, a.get('action') or action, asset_dir)
            if picture:
                return picture, why
        return None, 'ASSET_FILE_MISSING'
    if any(a['kind'] == 'common' and a.get('action') in wanted for a in assets):
        return None, 'ASSET_CONFLICTS_WITH_INGREDIENT'
    return None, 'NO_ASSET_FOR_ACTION'


def _picture(asset, action, asset_dir):
    if not (Path(asset_dir) / asset['file']).is_file():
        return None, 'ASSET_FILE_MISSING'
    return {'image_url': URL_PREFIX + asset['file'], 'image_source': asset['kind'], 'image_alt': asset['alt'],
            'asset_id': asset['asset_id'], 'action': action,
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


def local_file(image_url, asset_dir=ASSET_DIR):
    """Local file for a step-images URL, or None (unknown prefix, path escape or missing file)."""
    if not isinstance(image_url, str) or not image_url.startswith(URL_PREFIX):
        return None
    base = Path(asset_dir).resolve()
    path = (base / image_url[len(URL_PREFIX):]).resolve()
    return path if base in path.parents and path.is_file() else None

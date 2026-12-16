"""Example pictures for the cooking step card (step-images/v1).

A fixed, file-based lookup run after a plan is final. It reads the plan and never changes it: no model call,
no image generation, no I/O beyond the bundled catalog. Pictures only help the user understand how to do a
step; they never stand for the user's food, a doneness or a safety verdict, and a missing picture changes
nothing (the step card falls back to its text).

Priority (handover "원카드 예시 이미지" 5.2):
  1. source  - the recipe's own step picture, when the catalog lists one for this recipe step and action
  2. menu    - a prepared picture for this recipe version, source step and action
  3. common  - a prepared picture of the cooking action, reusable by any recipe (DB or web)
  4. none    - text only
"""
import json
import re
from functools import lru_cache
from pathlib import Path

from .actions import task_action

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
    for kind in ('source', 'menu'):
        for a in assets:
            if (a['kind'] == kind and a.get('recipe_id') == recipe_id and a.get('recipe_version') == version
                    and step is not None and a.get('source_step') == step and a.get('action') == action
                    and _fits(a, words)):
                return _picture(a, action, asset_dir)
    specific = [a for a in assets if a['kind'] == 'common' and a.get('action') == action and a.get('ingredients_any')
                and _fits(a, words)]
    generic = [a for a in assets if a['kind'] == 'common' and a.get('action') == action and not a.get('ingredients_any')]
    for a in specific + generic:
        return _picture(a, action, asset_dir)
    return None, 'NO_ASSET_FOR_ACTION'


def _picture(asset, action, asset_dir):
    if not (Path(asset_dir) / asset['file']).is_file():
        return None, 'ASSET_FILE_MISSING'
    return {'image_url': URL_PREFIX + asset['file'], 'image_source': asset['kind'], 'image_alt': asset['alt'],
            'asset_id': asset['asset_id'], 'action': action}, 'MATCHED'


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

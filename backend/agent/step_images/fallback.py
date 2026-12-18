"""Step guide drawings and the complete step picture lookup (P0 TASK 3-A).

Every step the user sees gets a picture, in this order:
  1. the existing example picture for this step (menu/source picture, then a fitting common picture: `match`),
  2. a picture generated for this very step once it is made and checked (Backend/Playground supply it),
  3. a step guide drawing for the kind of step (`assets/fallback/<group>.svg`).
The guide drawings show tools and a short label only, never food, so they cannot be read as the user's food, a
doneness or a safety verdict. Nothing here calls a model or changes a plan.
"""
from .actions import check_action, task_action
from .match import ASSET_DIR, CODE_TASK, URL_PREFIX, _analysis, image_for_task

# group: (label, actions)
GROUPS = {
    'cut': ('손질하기', {'dice', 'julienne', 'mince', 'bias_slice', 'round_slice', 'half_moon', 'slice', 'cut', 'cut_meat'}),
    'grate': ('갈기', {'grate'}),
    'wash': ('씻기', {'wash'}),
    'peel': ('껍질 벗기기', {'peel'}),
    'knead': ('반죽하기', {'knead'}),
    'coat': ('옷 입히기', {'coat'}),
    'marinate': ('양념에 재우기', {'marinate'}),
    'mix': ('섞기', {'mix', 'beat_egg', 'dissolve'}),
    'deep_fry': ('튀기기', {'deep_fry'}),
    'pan_fry': ('부치기·굽기', {'pan_fry'}),
    'stir_fry': ('볶기', {'stir_fry'}),
    'boil': ('끓이기', {'boil'}),
    'bake': ('오븐에 굽기', {'bake'}),
    'season': ('간 맞추기', {'season'}),
    'plate': ('담기', {'plate'}),
    'check': ('확인하기', set()),
    'prepare': ('도구 준비', set()),
    'wait': ('기다리기', set()),
    'general': ('조리 단계', set()),
}
BY_ACTION = {action: group for group, (_, actions) in GROUPS.items() for action in actions}
FALLBACK_DIR = 'fallback/'


def is_check(task):
    return task.get('task_type') == 'CHECK' or bool(CODE_TASK.search(task.get('task_id') or ''))


def task_action_of(task, plan):
    info = _analysis(plan).get(task.get('task_id')) or {}
    return check_action(task) if is_check(task) else task_action(task, info.get('source_instruction'))


def guide_group(task, plan):
    task_id = task.get('task_id') or ''
    if task_id.endswith(':prepare-tools'):
        return 'prepare'
    action = task_action_of(task, plan)
    if is_check(task):
        return 'wash' if action == 'wash' or ':wash-' in task_id or ':handwash-' in task_id else 'check'
    if action in BY_ACTION:
        return BY_ACTION[action]
    if task.get('task_type') == 'PASSIVE':
        return 'wait'
    return 'general'


def guide_picture(task, plan):
    group = guide_group(task, plan)
    label = GROUPS[group][0]
    return {'image_url': URL_PREFIX + FALLBACK_DIR + group + '.svg', 'image_source': 'fallback',
            'image_alt': f'{label} 단계 안내 그림', 'asset_id': 'fallback-' + group, 'action': task_action_of(task, plan),
            'match': 'fallback', 'human_review': 'NOT_REVIEWED'}


def generation_wanted(task, plan):
    """A step gets a generated picture only when it has no existing one and is a cooking action (not a check,
    safety, tools or plain waiting step: those keep their guide drawing)."""
    return not is_check(task) and task.get('task_type') != 'PASSIVE'


def complete_step_images(plan, assets=None, asset_dir=ASSET_DIR):
    """{task_id: picture} for EVERY cooking task. picture['needs_generation'] marks a guide drawing standing in for a
    picture that can be generated. Never raises: a broken catalog gives guide drawings for all steps."""
    out = {}
    for task in plan.get('cooking_tasks') or []:
        try:
            picture, _ = image_for_task(task, plan, assets, asset_dir)
        except Exception:  # noqa: BLE001
            picture = None
        if picture:
            out[task['task_id']] = {**picture, 'needs_generation': False}
            continue
        try:
            guide = guide_picture(task, plan)
            wanted = generation_wanted(task, plan)
        except Exception:  # noqa: BLE001
            guide = {'image_url': URL_PREFIX + FALLBACK_DIR + 'general.svg', 'image_source': 'fallback',
                     'image_alt': '조리 단계 안내 그림', 'asset_id': 'fallback-general', 'match': 'fallback'}
            wanted = False
        out[task['task_id']] = {**guide, 'needs_generation': wanted}
    return out

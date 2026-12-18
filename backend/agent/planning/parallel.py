"""Multi-menu parallel cooking on top of the existing deterministic scheduler.

Only used when a generated plan has two or more recipes. It models the user as
one pair of hands plus two units of attention: hands-on work (cutting, mixing,
stir-frying, frying, safety checks) needs hands and attention, while a pot that
only simmers or an oven that only bakes needs attention alone. A simmering pot
can therefore run beside one hands-on task, never two hands-on tasks at once.
Burners, the oven and cookware are resources with confirmed or conservative
capacities. A knife/board shared across recipes cuts the other recipes' clean
food before any raw meat/fish (there are no wash tasks). The plan is fixed before cooking: nothing here
reschedules during cooking, and no time is invented or scaled.
"""
from collections import Counter
import re

from .appliance.guidance import load_guides, model_code, phases
from .scheduler import schedule, topology
from .schemas import Issue

HANDS, ATTENTION = 'user:hands', 'user:attention'
BURNER, OVEN = 'appliance:stovetop:burner', 'appliance:oven'
COOKWARE = re.compile(r'냄비|프라이팬|(?<![가-힣])팬|웍|솥|튀김기|뚝배기|오븐용\s*(?:그릇|용기|팬)|베이킹\s*(?:팬|트레이)|그라탕')
APPLIANCE_TOOL = re.compile(r'가스\s*레인지|가스\s*불|^불$|인덕션|버너|레인지|^오븐$|화구|쿡탑')
CUT_RESOURCES = {'tool:knife', 'tool:board'}
STIRRING = re.compile(r'저어|젓|뒤적|뒤집')
OVEN_WORD = re.compile(r'오븐|에어\s*프라이')
MAX_HYGIENE_ROUNDS = 20


def attention_need(task, detail):
    """Simmer/bake-only heating needs attention only; everything else that is not passive needs hands."""
    if task.task_type == 'PASSIVE':
        return {}
    if detail.get('action') == 'COOK' and not STIRRING.search(task.instruction):
        if OVEN_WORD.search(task.instruction):
            return {ATTENTION: 1}
        categories, unmapped = phases(task.instruction)
        if not categories and unmapped:
            return {ATTENTION: 1}
    return {HANDS: 1, ATTENTION: 1}


def burner_capacity(appliance_ids, capacities):
    if BURNER in capacities:
        return capacities[BURNER], 'USER_CONFIRMED'
    guides = load_guides()
    for appliance_id in appliance_ids or []:
        guide = guides.get(model_code(appliance_id))
        if guide and guide['appliance_type'] == 'induction':
            usable = [b for b in guide['burners'] if 'occupies' not in b]
            return len(usable), 'OFFICIAL_MODEL_GUIDE:' + guide['guide_id']
    return 1, 'UNKNOWN_CONSERVATIVE'


def recipe_chain(tasks, rid):
    own = [t for t in tasks if t.recipe_id == rid]
    ids = {t.task_id for t in own}
    trimmed = [t.model_copy(update={'depends_on': [d for d in t.depends_on if d in ids]}) for t in own]
    return [t.task_id for t in topology(trimmed, {rid: 0})]


def prepare_resources(tasks, tools, details, order):
    """Add attention, appliance and cookware-holding resources. Returns notes for the plan."""
    names = {t.resource_id: t.name for t in tools}
    by_tool = {t.tool_id: t for t in tools}
    by_id = {t.task_id: t for t in tasks}
    notes = []
    appliance_like = {rid for rid, name in names.items() if APPLIANCE_TOOL.search(name)}
    for task in tasks:
        detail = details.get(task.task_id, {})
        for key in appliance_like:
            task.required_resources.pop(key, None)
        task.required_resources.update(attention_need(task, detail))
        if task.task_type == 'PASSIVE':
            task.allow_with_monitored = True
        if detail.get('action') == 'COOK':
            task.required_resources[OVEN if OVEN_WORD.search(task.instruction) else BURNER] = 1
    if appliance_like:
        notes.append({'code': 'APPLIANCE_TOOL_MODELLED_AS_APPLIANCE', 'tools': sorted(names[r] for r in appliance_like)})
    holders = {}
    for rid in order:
        chain = recipe_chain(tasks, rid)
        cookware = {}
        for index, tid in enumerate(chain):
            for tool_id in by_id[tid].tool_ids:
                tool = by_tool.get(tool_id)
                if tool and COOKWARE.search(tool.name) and not APPLIANCE_TOOL.search(tool.name):
                    cookware.setdefault(tool.resource_id, []).append(index)
        gate = next((i for i, tid in enumerate(chain) if tid.endswith(':safety-core-temperature')), None)
        for resource, used in cookware.items():
            start, end = min(used), max(used)
            if gate is not None and start < gate:
                end = max(end, gate)
            for tid in chain[start:end + 1]:
                by_id[tid].required_resources[resource] = max(by_id[tid].required_resources.get(resource, 0), 1)
            holders.setdefault(resource, []).append({'recipe_id': rid, 'from': chain[start], 'to': chain[end],
                                                     'name': names.get(resource, resource)})
    return holders, notes


def raw_cut_tasks(tasks, details):
    """Raw meat/fish handling that leaves the knife/board dirty (autogen marks it; there is no wash task)."""
    return [t.task_id for t in tasks
            if ((details.get(t.task_id) or {}).get('hygiene') or {}).get('reason') == 'RAW_HANDLING_CUT_TOOLS']


def cut_resources(task):
    return {k for k in task.required_resources if k in CUT_RESOURCES}


def hygiene_violations(tasks, stages, raw, details=None):
    """Final hygiene simplification: a knife/board shared across recipes is used for another recipe's clean food
    before the raw meat/fish handling, never after it (there is no wash task to wait for). Returns (raw, clean)
    edges: the raw handling waits for the clean task. A task that already tells the user to wash or swap the
    knife/board (RAW_CUT_TOOL_REUSE) or handles raw food itself needs no edge."""
    details = details or {}
    stage_of = {tid: i for i, stage in enumerate(stages) for tid in stage.task_ids}
    by_id = {t.task_id: t for t in tasks}
    raw = set(raw)
    added = []
    for prep in sorted(raw):
        shared = cut_resources(by_id[prep])
        if not shared:
            continue
        for task in tasks:
            if task.recipe_id == by_id[prep].recipe_id or task.task_id in raw or not (cut_resources(task) & shared):
                continue
            if ((details.get(task.task_id) or {}).get('hygiene') or {}).get('reason') == 'RAW_CUT_TOOL_REUSE':
                continue
            if stage_of[prep] < stage_of[task.task_id]:
                added.append((prep, task.task_id))
    return added


def known_seconds(task, details):
    """Seconds used only to order parallel work (never shown, never a timer): the source time, the step timer,
    else the model's internal estimate (final agent fixes TASK 3)."""
    detail = details.get(task.task_id) or {}
    time = detail.get('time') or detail.get('internal_time_estimate')
    if time:
        return int(time['max_sec'])
    return task.duration_sec


def critical_priority(tasks, details):
    """Start the longest remaining chain first (known source/AI-estimated times only; unknown counts as 0)."""
    children = {t.task_id: [] for t in tasks}
    for task in tasks:
        for parent in task.depends_on:
            children.setdefault(parent, []).append(task.task_id)
    by_id = {t.task_id: t for t in tasks}
    tail = {}
    def walk(tid):
        if tid not in tail:
            tail[tid] = (known_seconds(by_id[tid], details) or 0) + max((walk(c) for c in children.get(tid, [])), default=0)
        return tail[tid]
    for task in tasks:
        walk(task.task_id)
    priority = {tid: -value for tid, value in tail.items()}
    for tid in priority:
        # A core-temperature check must follow its heating at once, before food cools
        # while another menu's work goes first.
        if tid.endswith(':safety-core-temperature'):
            priority[tid] = -10 ** 9
    return priority, tail


def timeline(tasks, details):
    """Earliest finish along the final DAG. Unknown durations count as 0 and are listed."""
    by_id = {t.task_id: t for t in tasks}
    finish = {}
    def end(tid):
        if tid not in finish:
            finish[tid] = max((end(p) for p in by_id[tid].depends_on), default=0) + (known_seconds(by_id[tid], details) or 0)
        return finish[tid]
    return max((end(t.task_id) for t in tasks), default=0), {tid: value for tid, value in finish.items()}


def schedule_parallel(tasks, order, capacities, raw, priority=None, details=None):
    extra, rounds = [], 0
    while True:
        working = [t.model_copy(deep=True) for t in tasks]
        by_id = {t.task_id: t for t in working}
        for task_id, before in extra:
            if before not in by_id[task_id].depends_on:
                by_id[task_id].depends_on.append(before)
        scheduled, stages, issues = schedule(working, order, capacities, priority=priority, prefer_own_lane=True)
        if issues:
            return scheduled, stages, issues, extra
        found = [edge for edge in hygiene_violations(scheduled, stages, raw, details) if edge not in extra]
        rounds += 1
        if not found:
            return scheduled, stages, [], extra
        if rounds >= MAX_HYGIENE_ROUNDS:
            return scheduled, [], [Issue(code='CROSS_RECIPE_HYGIENE_UNRESOLVED', location='cooking_tasks',
                                         reason='여러 메뉴가 같은 칼·도마를 생고기·생선 손질 뒤에 쓰지 않는 순서를 만들지 못했습니다.', severity='error')], extra
        extra.extend(found)


def stage_summary(tasks, stages, details):
    by_id = {t.task_id: t for t in tasks}
    rows, serial, parallel, unknown = [], 0, 0, []
    for stage in stages:
        longest = 0
        for tid in stage.task_ids:
            time = (details.get(tid) or {}).get('time')
            seconds = int(time['max_sec']) if time else None
            if seconds is None and by_id[tid].duration_sec:
                seconds = by_id[tid].duration_sec
            if seconds is None:
                unknown.append(tid)
            else:
                serial += seconds
                longest = max(longest, seconds)
        parallel += longest
        rows.append({'stage_id': stage.stage_id, 'task_ids': stage.task_ids,
                     'recipes': sorted({by_id[t].recipe_id for t in stage.task_ids}),
                     'parallel': len(stage.task_ids) > 1, 'longest_known_sec': longest or None})
    # TASK 3: no expected total or finish time is output; per-stage values are source/timer times only.
    return {'stages': rows, 'tasks_without_time': unknown,
            'time_basis': '원문에 적힌 조리·대기 시간만 표시합니다. 예상 소요시간과 완료 시각은 계산하지 않습니다.'}


def plan_parallel(tasks, tools, details, order, capacities, appliance_ids):
    capacities = dict(capacities or {})
    holders, notes = prepare_resources(tasks, tools, details, list(order))
    burners, burner_origin = burner_capacity(appliance_ids, capacities)
    limits = {**capacities, HANDS: 1, ATTENTION: 2, BURNER: burners, OVEN: capacities.get(OVEN, 1)}
    raw = raw_cut_tasks(tasks, details)
    priority, tails = critical_priority(tasks, details)
    scheduled, stages, issues, extra = schedule_parallel(tasks, order, limits, raw, priority, details)
    summary = stage_summary(scheduled, stages, details) if stages else {'stages': []}
    overlap = Counter(len(s.task_ids) for s in stages)
    return scheduled, stages, issues, {
        'schema_version': 'parallel-cooking/v1', 'recipe_order': list(order),
        'capacities': {k: v for k, v in limits.items() if k in {HANDS, ATTENTION, BURNER, OVEN} or k in capacities},
        'capacity_origin': {HANDS: 'POLICY', ATTENTION: 'POLICY', BURNER: burner_origin,
                            OVEN: 'USER_CONFIRMED' if OVEN in capacities else 'CONSERVATIVE'},
        'cookware_holding': holders, 'cross_recipe_hygiene_edges': [{'task_id': a, 'after': b, 'reason': 'CLEAN_PREP_BEFORE_RAW_CUT'} for a, b in extra],
        'stage_size_counts': dict(overlap), 'notes': notes, **summary,
        'policy': {'reschedule_during_cooking': False, 'times_invented': False,
                   'simmer_or_bake_only_needs_attention': True, 'hands_on_tasks_never_overlap': True,
                   'default_capacity_is_not_ownership': True}}

"""Phase 2 TASK-4: event-based overlap inside ONE recipe (in-recipe-parallel/v1).

Only a hands-free wait that is safe to leave alone (marinating, resting, soaking, cooling: PASSIVE and
parallel_safe) may overlap with following hands-on preparation, and only when that preparation
- is preparation or other non-heating work (never heating, never a safety/hygiene check),
- uses only ingredients that no earlier task has touched (so it cannot need the resting mixture), and
- does not need a container the resting food is sitting in (the wait holds its producer's containers;
  with the unconfirmed default of one container each, the scheduler keeps them in order).
Heating is never treated as a hands-free wait here (a simmer needs supervision). Nothing is reordered beyond
the source order: the tasks right after the wait may start on the wait's own start event, and the first task
that needs the rested food waits for the wait's completion, which Cooking records from the user's
confirmation (never from elapsed time). No clock times, totals or savings are computed.
Multi-recipe plans keep the existing parallel-cooking/v1 path unchanged.
"""
import re

from .utensils import is_ancestor

SCHEMA = 'in-recipe-parallel/v1'
CONTAINER = re.compile(r'그릇|볼|용기|bowl|통(?!후추)|쟁반|접시|밧드|트레이')
REFERS_EARLIER = re.compile(r'재운|재워\s*둔|밑간한|버무린|섞어\s*둔|섞은|양념한|절인|불린|①|②|③|④|⑤|위의|앞의|앞서|준비한|미리\s*만든')
CODE_TASKS = ('prepare-tools', 'hygiene-initial', 'safety-core-temperature')
WAIT_KIND = re.compile(r'재우|재워|재운|밑간|숙성|절이|절여|절인|휴지|불리|불려|담가|담궈|식히|식혀|냉장|냉동|두어|둬|둔다|두세요|놓아|놔')


def _local(task_id):
    return task_id.split(':', 1)[-1]


def _is_code_task(task_id):
    local = _local(task_id)
    return local in CODE_TASKS or local.startswith('wash-')


def waits(tasks, details):
    return [t for t in tasks if t.task_type == 'PASSIVE' and t.parallel_safe and not _is_code_task(t.task_id)]


def _wait_label(task, details):
    detail = details.get(task.task_id, {})
    text = (detail.get('source_instruction') or '') + ' ' + task.instruction
    match = WAIT_KIND.search(text)
    return {'재우': '재우는', '재워': '재우는', '재운': '재우는', '밑간': '밑간이 배는', '숙성': '숙성하는', '절이': '절이는',
            '절여': '절이는', '절인': '절이는', '휴지': '휴지하는', '불리': '불리는', '불려': '불리는', '담가': '담가 두는',
            '담궈': '담가 두는', '식히': '식히는', '식혀': '식히는', '냉장': '냉장하는', '냉동': '냉동하는'}.get(
        match[0] if match else '', '그대로 두는')


def branch_waits(tasks, details, tools):
    """Re-link the source-order chain around each safe wait. Returns (tasks, log). Safety edges are kept."""
    by_id = {t.task_id: t for t in tasks}
    order = [t.task_id for t in tasks]
    names = {t.resource_id: t.name for t in tools}
    log = []
    for wait in waits(tasks, details):
        position = order.index(wait.task_id)
        producers = [by_id[p] for p in wait.depends_on if p in by_id and not _is_code_task(p)]
        # The resting food stays in its producer's containers until the wait is confirmed done.
        held = {r for p in producers for r in p.required_resources if r.startswith('tool:') and CONTAINER.search(names.get(r, r))}
        for resource in sorted(held):
            wait.required_resources[resource] = max(wait.required_resources.get(resource, 0), 1)
        used_before = {k for tid in order[:position + 1] for k in details.get(tid, {}).get('ingredient_keys', [])}
        window, stop = [], None
        for tid in order[position + 1:]:
            task, detail = by_id[tid], details.get(tid, {})
            if _is_code_task(tid):
                continue
            keys = set(detail.get('ingredient_keys', []))
            reason = None
            if wait.task_id not in task.depends_on and not any(w in task.depends_on for w in window):
                reason = 'NOT_NEXT_IN_SOURCE_ORDER'
            elif detail.get('action') not in {'PREP', 'OTHER'} or task.task_type != 'ACTIVE':
                reason = 'HEATING_OR_CHECK_NEEDS_THE_RESULT' if detail.get('action') == 'COOK' else 'NOT_PREPARATION'
            elif not keys:
                reason = 'INGREDIENTS_UNKNOWN'
            elif keys & used_before:
                reason = 'USES_EARLIER_INGREDIENT'
            elif REFERS_EARLIER.search(task.instruction):
                reason = 'REFERS_TO_EARLIER_RESULT'
            if reason:
                stop = {'task_id': tid, 'reason': reason}
                break
            window.append(tid)
        entry = {'wait_task_id': wait.task_id, 'wait_label': _wait_label(wait, details), 'held_resources': sorted(held),
                 'window': list(window), 'join_task_id': stop['task_id'] if stop else None,
                 'stopped_by': stop['reason'] if stop else 'END_OF_PLAN'}
        if not window or stop is None:
            entry['applied'] = False
            entry['reason'] = 'NO_INDEPENDENT_PREPARATION' if not window else 'NO_TASK_NEEDS_THE_WAIT_RESULT'
            log.append(entry)
            continue
        first, join = by_id[window[0]], by_id[stop['task_id']]
        # The first window task starts when the wait could start (the wait's own parents done); it never waits
        # for the rest to finish. The join task still needs the wait done, plus the window (source order).
        first.depends_on = sorted(set(d for d in first.depends_on if d != wait.task_id) | set(wait.depends_on))
        join.depends_on = sorted(set(join.depends_on) | {wait.task_id, window[-1]})
        entry['applied'] = True
        log.append(entry)
    return tasks, log


def summarize(tasks, details, log, capacities):
    """What actually overlaps in the scheduled DAG, with event-based start conditions only."""
    by_id = {t.task_id: t for t in tasks}
    windows, conflicts = [], []
    for entry in log:
        wait = by_id.get(entry['wait_task_id'])
        if wait is None:
            continue
        concurrent = [tid for tid in entry['window'] if tid in by_id
                      and not is_ancestor(wait.task_id, tid, by_id) and not is_ancestor(tid, wait.task_id, by_id)]
        blocked = [tid for tid in entry['window'] if tid not in concurrent]
        if entry['applied'] and blocked:
            shared = sorted(set(wait.required_resources) & {r for tid in blocked for r in by_id[tid].required_resources}
                            - {'human'})
            reason = 'SHARED_CONTAINER_CAPACITY_UNCONFIRMED' if shared else 'SCHEDULER_SERIALIZED'
        else:
            shared, reason = [], entry.get('reason')
        overlapping = bool(concurrent)
        for tid in concurrent:
            details.setdefault(tid, {})['concurrency_note'] = {
                'while_task_id': wait.task_id,
                'text': f"{entry['wait_label']} 동안 할 수 있어요. 대기 작업이 끝났는지는 다음 단계 전에 직접 확인하세요."}
        windows.append({
            'wait_task_id': wait.task_id, 'wait_kind': 'SAFE_HANDS_FREE_WAIT', 'wait_label': entry['wait_label'],
            'wait_start': {'event': 'TASK_COMPLETED', 'task_ids': sorted(wait.depends_on)},
            'wait_end': {'event': 'TASK_COMPLETED_BY_USER', 'task_id': wait.task_id, 'assumed_by_elapsed_time': False},
            'concurrent_task_ids': concurrent,
            'concurrent_start': {tid: {'event': 'TASK_COMPLETED', 'task_ids': sorted(by_id[tid].depends_on)} for tid in concurrent},
            'join_task_id': entry['join_task_id'],
            'join_requires': sorted(by_id[entry['join_task_id']].depends_on) if entry['join_task_id'] in by_id else [],
            'held_resources': entry['held_resources'], 'applied': overlapping,
            'not_applied_reason': None if overlapping else (reason or entry.get('stopped_by')),
            'shared_resources': shared,
            'source_time_sec': (details.get(wait.task_id, {}).get('time') or {}).get('max_sec')})
    # Dependency, resource and cross-contamination conflicts in the final DAG (must be 0).
    for left in tasks:
        for right in tasks:
            if left.task_id >= right.task_id or is_ancestor(left.task_id, right.task_id, by_id) or is_ancestor(right.task_id, left.task_id, by_id):
                continue
            shared = set(left.required_resources) & set(right.required_resources)
            if any(left.required_resources[r] + right.required_resources[r] > (1 if r == 'human' else capacities.get(r, 1)) for r in shared):
                conflicts.append({'kind': 'RESOURCE', 'tasks': [left.task_id, right.task_id], 'resources': sorted(shared)})
            if {'tool:knife', 'tool:board'} & shared:
                conflicts.append({'kind': 'CROSS_CONTAMINATION', 'tasks': [left.task_id, right.task_id]})
    heating_candidates = [t.task_id for t in tasks if details.get(t.task_id, {}).get('action') == 'COOK'
                          and (details.get(t.task_id, {}).get('time') or {}).get('origin') == 'SOURCE']
    return {
        'schema_version': SCHEMA,
        'windows': windows,
        'overlap_count': sum(len(w['concurrent_task_ids']) for w in windows),
        'not_applied': [{'wait_task_id': w['wait_task_id'], 'reason': w['not_applied_reason']} for w in windows if not w['applied']],
        'heating_overlap_candidates': [{'task_id': tid, 'status': 'NOT_APPLIED',
                                        'reason': 'HEATING_NEEDS_SUPERVISION_NO_APPROVED_RULE'} for tid in heating_candidates],
        'sequential_reason': None if any(w['applied'] for w in windows) else (
            'NO_SAFE_HANDS_FREE_WAIT' if not windows else 'NO_INDEPENDENT_TASK_DURING_WAIT'),
        'conflicts': conflicts,
        'cooking_compatibility': {
            'type': 'A', 'agent_cooking_engine': 'CONCURRENT_ACTIVE_TASKS_SUPPORTED',
            'service': 'SERIAL_ONE_ACTIVE_TASK', 'service_integration': 'PENDING_CHANGE_REQUEST',
            'note': 'Backend는 진행 중 작업이 없을 때만 다음 작업을 시작하므로 서비스에서는 순차로 진행됩니다(안전). '
                    '대기 작업이 먼저 목록에 있어 원문보다 오래 두지 않습니다.'},
        'policy': {'clock_schedule': False, 'times_invented': False, 'wait_completion_from_elapsed_time': False,
                   'heating_as_unattended_wait': False, 'reordered_beyond_source': False,
                   'multi_recipe_path': 'parallel-cooking/v1 (unchanged)'},
    }

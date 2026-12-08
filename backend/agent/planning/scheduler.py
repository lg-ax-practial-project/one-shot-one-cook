"""Deterministic DAG merge and conservative resource scheduling; no invented times."""
from collections import Counter
from .schemas import Issue, Stage


def merge_tasks(recipes):
    tasks = []
    for recipe in recipes:
        prefix = recipe.recipe_id + ":"
        for original in recipe.planning.tasks:
            task = original.model_copy(deep=True)
            task.task_id = prefix + original.task_id
            task.recipe_id = recipe.recipe_id
            task.depends_on = [prefix + key for key in original.depends_on]
            if task.appliance_setting_ref:
                task.appliance_setting_ref = prefix + task.appliance_setting_ref
            tasks.append(task)
    return tasks


def topology(tasks, recipe_order, priority=None):
    by_id = {t.task_id: t for t in tasks}
    if len(by_id) != len(tasks):
        raise ValueError("DUPLICATE_TASK")
    if any(dep not in by_id for t in tasks for dep in t.depends_on):
        raise ValueError("MISSING_DEPENDENCY")
    pending, ordered, done = list(tasks), [], set()
    while pending:
        ready = sorted((t for t in pending if set(t.depends_on) <= done),
                       key=lambda t: ((priority or {}).get(t.task_id, 0), recipe_order[t.recipe_id], t.seq, t.task_id))
        if not ready:
            raise ValueError("DEPENDENCY_CYCLE")
        current = ready[0]
        ordered.append(current)
        done.add(current.task_id)
        pending.remove(current)
    return ordered


def resources(task):
    result = Counter(task.required_resources)
    if "user:hands" in result or "user:attention" in result:
        # Multi-menu plans (agent.planning.parallel) model hands and attention
        # explicitly; hands-on tasks still never overlap.
        return result
    # Even an explicit allow_parallel_active flag cannot establish fractional
    # supervision capacity. Phase one always reserves one whole human.
    if task.task_type != "PASSIVE" or not task.parallel_safe:
        result["human"] = max(1, result["human"])
    return result


def compatible(tasks, capacities):
    used = Counter()
    for task in tasks:
        used.update(resources(task))
    if any(n > capacities.get(key, 1) for key, n in used.items()):
        return False
    for passive in tasks:
        if passive.task_type == "PASSIVE":
            if any(t.task_type == "MONITORED" for t in tasks) and not passive.allow_with_monitored:
                return False
    return True


def schedule(tasks, recipe_order, capacities=None, priority=None, prefer_own_lane=False):
    capacities = {**(capacities or {}), "human": 1}
    tasks = [t.model_copy(deep=True) for t in tasks]
    for task in tasks:
        task.resource_assignments = {}
    try:
        ordered = topology(tasks, recipe_order, priority)
    except ValueError as exc:
        return tasks, [], [Issue(code=str(exc), location="cooking_tasks", reason="작업 DAG 검증 실패", severity="error")]
    for task in ordered:
        if not compatible([task], capacities):
            return tasks, [], [Issue(code="RESOURCE_CAPACITY", location=task.task_id, reason="보유 자원 수량 부족", severity="error")]
    # Assign deterministic stages from topological ready frontiers. Only add
    # resource/supervision conflict edges; do not turn stages into DAG barriers.
    stages, done, earlier = [], set(), []
    total_demand = Counter()
    for task in ordered:
        total_demand.update(resources(task))
    lanes = {key: [None] * min(capacities.get(key, 1), demand) for key, demand in total_demand.items()}
    while len(done) < len(ordered):
        ready = [t for t in ordered if t.task_id not in done and set(t.depends_on) <= done]
        if priority:
            ready.sort(key=lambda t: (priority.get(t.task_id, 0), recipe_order[t.recipe_id], t.seq, t.task_id))
        group = []
        for task in ready:
            if compatible(group + [task], capacities):
                group.append(task)
        occupied = {key: set() for key in lanes}
        for task in group:
            # Capacity > 1 also needs execution dependencies: pairwise conflict
            # checks alone miss three tasks sharing a resource with capacity two.
            for key, amount in resources(task).items():
                available = [i for i in range(len(lanes[key])) if i not in occupied[key]]
                if prefer_own_lane:
                    # Reuse a lane last held by an existing parent so capacity > 1 does not add
                    # artificial cross-recipe edges (multi-menu plans only).
                    available.sort(key=lambda i: (lanes[key][i] is not None and lanes[key][i] not in task.depends_on, i))
                available = available[:amount]
                task.resource_assignments[key] = available
                for lane in available:
                    previous_id = lanes[key][lane]
                    if previous_id is not None and previous_id not in task.depends_on:
                        task.depends_on.append(previous_id)
                    lanes[key][lane] = task.task_id
                    occupied[key].add(lane)
            for previous in earlier:
                if not compatible([previous, task], capacities) and previous.task_id not in task.depends_on:
                    task.depends_on.append(previous.task_id)
            task.depends_on.sort()
        stages.append(Stage(stage_id=f"stage-{len(stages) + 1}", task_ids=[t.task_id for t in group]))
        done.update(t.task_id for t in group)
        earlier.extend(group)
    topology(tasks, recipe_order)
    return tasks, stages, []

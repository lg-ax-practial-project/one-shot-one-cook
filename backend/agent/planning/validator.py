"""Final independent invariants and status classification."""
from collections import Counter
from .quantity import scale_ingredient
from .scheduler import compatible, resources, topology
from .schemas import Issue
from .utensils import is_ancestor


def validate_structure(tasks, stages, capacities, recipe_order):
    issues = []
    def error(code, location, reason):
        issues.append(Issue(code=code, location=location, reason=reason, severity="error"))
    try:
        topology(tasks, recipe_order)
    except (ValueError, KeyError):
        error("INVALID_DAG", "cooking_tasks", "최종 DAG 참조 또는 순환 오류")
    by_id = {t.task_id: t for t in tasks}
    assigned = {}
    for task in tasks:
        demands = resources(task)
        if set(task.resource_assignments) != set(demands):
            error("RESOURCE_ASSIGNMENT", task.task_id, "모든 자원의 물리적 슬롯 배정이 필요합니다.")
        for resource, amount in demands.items():
            slots = task.resource_assignments.get(resource, [])
            if (len(slots) != amount or len(set(slots)) != len(slots)
                    or any(type(slot) is not int or slot < 0 or slot >= (1 if resource == "human" else capacities.get(resource, 1)) for slot in slots)):
                error("RESOURCE_ASSIGNMENT", task.task_id, "자원 슬롯 수량 또는 범위 오류")
            for slot in slots:
                assigned.setdefault((resource, slot), []).append(task.task_id)
    for occupants in assigned.values():
        for index, left in enumerate(occupants):
            for right in occupants[index + 1:]:
                if not is_ancestor(left, right, by_id) and not is_ancestor(right, left, by_id):
                    error("DAG_RESOURCE_CONFLICT", right, "동일 물리 자원의 작업 사이에 실행 의존성이 없습니다.")
    # Supervision restrictions can apply even when no resource ID is shared.
    for index, left in enumerate(tasks):
        for right in tasks[index + 1:]:
            if not compatible([left, right], {**capacities, "human": 1}):
                if not is_ancestor(left.task_id, right.task_id, by_id) and not is_ancestor(right.task_id, left.task_id, by_id):
                    error("DAG_SUPERVISION_CONFLICT", right.task_id, "감독/자원 충돌 작업 사이에 선행 관계가 없습니다.")
    placed, seen = {}, []
    if len({s.stage_id for s in stages}) != len(stages):
        error("DUPLICATE_STAGE", "stages", "Stage ID 중복")
    for index, stage in enumerate(stages):
        group = [by_id[key] for key in stage.task_ids if key in by_id]
        if len(group) != len(stage.task_ids):
            error("STAGE_REFERENCE", stage.stage_id, "존재하지 않는 작업")
        if not compatible(group, {**capacities, "human": 1}):
            error("STAGE_RESOURCE_CONFLICT", stage.stage_id, "동시 자원 또는 감독 충돌")
        for key in stage.task_ids:
            placed[key] = index
            seen.append(key)
    if Counter(seen) != Counter(by_id.keys()):
        error("STAGE_COVERAGE", "stages", "모든 작업이 정확히 한 Stage에 있어야 합니다.")
    for task in tasks:
        for parent in task.depends_on:
            if parent not in placed or task.task_id not in placed or placed[parent] >= placed[task.task_id]:
                error("STAGE_DEPENDENCY", task.task_id, "선행 작업이 앞선 Stage에 있어야 합니다.")
    return issues


def validate_calculations(recipes, rows, target):
    issues = []
    expected = []
    for recipe in recipes:
        for ingredient in recipe.planning.ingredients:
            row, _ = scale_ingredient(ingredient, recipe.planning.base_servings, target)
            expected.append({**row, "recipe_id": recipe.recipe_id})
    if rows != expected:
        issues.append(Issue(code="CALCULATION_MISMATCH", location="ingredients", reason="재계산 결과 또는 원문 보존 불일치", severity="error"))
    return issues


def classify(issues, data_mode, has_tasks):
    if any(i.severity in {"error", "system"} for i in issues) or not has_tasks:
        # A raw reference recipe with no executable tasks remains LIMITED.
        if not has_tasks and issues and all(i.severity == "limitation" for i in issues):
            return "LIMITED"
        return "BLOCKED"
    if data_mode == "fixture" or issues:
        return "LIMITED"
    return "READY"

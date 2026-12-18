"""Tool preparation and safety references, independent of graph runtime."""
from collections import Counter
from .schemas import Issue


def prepare_tools(recipes, tasks):
    tools, issues = [], []
    by_id = {t.task_id: t for t in tasks}
    by_name = {}
    aliases = {}
    for recipe in recipes:
        for tool in recipe.planning.required_tools:
            name = " ".join(tool.name.casefold().split())
            canonical = by_name.setdefault(name, tool.resource_id)
            aliases[tool.resource_id] = canonical
            if canonical != tool.resource_id:
                issues.append(Issue(code="TOOL_RESOURCE_ALIAS", location=tool.tool_id,
                                    reason="같은 도구명에 다른 자원 ID가 지정되어 동일 자원으로 보수적으로 제한합니다."))
    for recipe in recipes:
        prefix = recipe.recipe_id + ":"
        local_tools = recipe.planning.required_tools
        if len({t.tool_id for t in local_tools}) != len(local_tools):
            issues.append(Issue(code="DUPLICATE_TOOL", location=recipe.recipe_id, reason="도구 ID 중복", severity="error"))
        for tool in local_tools:
            item = tool.model_copy(deep=True)
            item.tool_id = prefix + tool.tool_id
            item.resource_id = aliases[tool.resource_id]
            item.used_by = [prefix + key for key in tool.used_by]
            item.cleaning_tasks = [prefix + key for key in tool.cleaning_tasks]
            actual = [t.task_id for t in tasks if t.recipe_id == recipe.recipe_id and tool.tool_id in t.tool_ids]
            if Counter(item.used_by) != Counter(actual):
                issues.append(Issue(code="TOOL_USAGE_MISMATCH", location=item.tool_id, reason="도구 사용 단계와 역참조 불일치", severity="error"))
            # A generated plan keeps a raw-used knife/board cleaning_required with an order policy instead of a wash
            # task (cleaning_instruction); a curated recipe that requires cleaning still needs its cleaning task.
            if tool.cleaning_required and not item.cleaning_tasks and not tool.cleaning_instruction:
                issues.append(Issue(code="MISSING_CLEANING", location=item.tool_id, reason="필수 세척 단계 누락", severity="error"))
            for key in item.used_by + item.cleaning_tasks:
                if key not in by_id:
                    issues.append(Issue(code="TOOL_TASK_REFERENCE", location=item.tool_id, reason="도구 단계 참조 없음", severity="error"))
            for clean in item.cleaning_tasks:
                if clean in by_id:
                    by_id[clean].required_resources[item.resource_id] = max(
                        by_id[clean].required_resources.get(item.resource_id, 0), tool.quantity)
                for use in item.used_by:
                    if clean != use and not is_ancestor(clean, use, by_id):
                        issues.append(Issue(code="CLEANING_DEPENDENCY", location=use, reason="필수 세척 선행 관계 누락", severity="error"))
            tools.append(item)
        lookup = {t.tool_id: t for t in local_tools}
        for task in tasks:
            if task.recipe_id != recipe.recipe_id:
                continue
            for tool_id in task.tool_ids:
                tool = lookup.get(tool_id)
                if tool is None:
                    issues.append(Issue(code="TOOL_REFERENCE", location=task.task_id, reason="정의되지 않은 도구", severity="error"))
                else:
                    resource_id = aliases[tool.resource_id]
                    task.required_resources[resource_id] = max(task.required_resources.get(resource_id, 0), tool.quantity)
            task.tool_ids = [prefix + key for key in task.tool_ids]
        for safety, uses in recipe.planning.required_safety_tasks.items():
            if prefix + safety not in by_id:
                issues.append(Issue(code="MISSING_SAFETY_TASK", location=prefix + safety,
                                    reason="검수된 필수 안전 단계 누락", severity="error"))
            for use in uses:
                if prefix + use not in by_id or not is_ancestor(prefix + safety, prefix + use, by_id):
                    issues.append(Issue(code="SAFETY_DEPENDENCY", location=prefix + use,
                                        reason="필수 안전 선행 관계 누락", severity="error"))
    for task in tasks:
        canonical_resources = {}
        for key, quantity in task.required_resources.items():
            key = aliases.get(key, key)
            canonical_resources[key] = max(canonical_resources.get(key, 0), quantity)
        task.required_resources = canonical_resources
    return tools, tasks, issues


def is_ancestor(ancestor, task_id, tasks):
    seen, pending = set(), [task_id]
    while pending:
        current = pending.pop()
        if current in seen or current not in tasks:
            continue
        seen.add(current)
        parents = tasks[current].depends_on
        if ancestor in parents:
            return True
        pending.extend(parents)
    return False

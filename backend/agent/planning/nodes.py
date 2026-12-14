from copy import deepcopy
from decimal import Decimal

from pydantic import ValidationError

from .appliances import adapt_requirements
from .quantity import TEMPLATE, parse_quantity, render_instruction, scale_ingredient
from .repository import CatalogUnavailable, curated_projection
from .scheduler import merge_tasks, schedule
from .schemas import CookingPlan, Issue, PlanningRequest
from .utensils import prepare_tools as make_tools
from .validator import classify, validate_appliance_plan, validate_calculations, validate_structure


def issue(code, location, reason, severity="limitation"):
    return Issue(code=code, location=location, reason=reason, severity=severity)


def load_context(state):
    issues = list(state.get("validation_issues", []))
    try:
        request = PlanningRequest.model_validate(state["request"])
        capacities = state.get("capacities", {})
        if not isinstance(capacities, dict):
            raise ValueError("invalid capacity mapping")
        if any(not isinstance(k, str) or not k or type(n) is not int or n < 0 for k, n in capacities.items()):
            raise ValueError("invalid capacity")
        if request.context is not None:
            # Explicit capacities (developer/fixture input) win over the user's answer in the request context.
            capacities = {**request.context.tool_capacities, **capacities}
        return {"request": request.model_dump(), "capacities": capacities, "user_context": {
            "preferences": request.preferences, "appliance_ids": request.appliance_ids,
            "context": request.context.model_dump(mode="json") if request.context else None},
            "input_valid": True, "validation_issues": issues}
    except (ValidationError, ValueError, TypeError):
        return {"request": {}, "input_valid": False, "validation_issues": issues + [
            issue("INVALID_INPUT", "request", "레시피 ID, 인분, 취향 또는 자원 수량을 확인하세요.", "error")]}


def resolve_recipes(state, repository):
    originals, normalized = [], []
    issues = list(state.get("validation_issues", []))
    complete = True
    for rid in state["request"]["recipe_ids"]:
        try:
            original = repository.get_original(rid)
            raw = None if state['request'].get('auto_generate') else repository.get_curated(rid)
        except CatalogUnavailable:
            complete = False
            issues.append(issue("CATALOG_UNAVAILABLE", rid, "실제 DB 읽기 전용 조회 실패. Fixture 모드를 별도로 선택하세요.", "system"))
            continue
        if original is None:
            complete = False
            issues.append(issue("RECIPE_NOT_FOUND", rid, "원본 레시피를 확보하지 못했습니다.", "error"))
            continue
        originals.append(deepcopy(original))
        if original.get("recipe_id") != rid:
            complete = False
            issues.append(issue("RECIPE_ID_MISMATCH", rid, "원본 레시피 ID 불일치", "error"))
            continue
        if original.get("verification") == "retired":
            # Phase 2 TASK-1: a retired version is never planned for a new request, and never silently swapped
            # for the active one. Only an explicit pin of this exact version (an existing session or an evaluation
            # snapshot passing recipe_refs) keeps it, with a notice.
            pinned = any(ref.get("recipe_id") == rid and ref.get("recipe_version") == original.get("version")
                         for ref in ((state["request"].get("context") or {}).get("recipe_refs") or []))
            if not pinned:
                complete = False
                active = None
                finder = getattr(repository, "active_replacement", None)
                if callable(finder):
                    try:
                        active = finder(rid)
                    except Exception:  # lookup is advisory only
                        active = None
                issues.append(issue("RECIPE_RETIRED", rid, "더 이상 사용하지 않는 레시피 버전입니다. "
                                    + (f"현재 버전({active})을 다시 선택해 주세요." if active else "메뉴를 다시 선택해 주세요."),
                                    "error"))
                continue
            issues.append(issue("RECIPE_RETIRED_PINNED", rid, "선택한 버전은 은퇴했지만 기존 선택을 보존해 그대로 계획합니다."))
        source = original.get("source")
        if isinstance(source, dict) and source.get("scaling_mode") == "고정":
            if original.get("base_servings") != state["request"]["servings"]:
                complete = False
                issues.append(issue("FIXED_SERVINGS", rid, "분량이 고정된 레시피예요. 기준 인분으로 선택해 주세요."))
                continue
        if raw is None:
            complete = False
            if state['request'].get('auto_generate'):
                continue
            issues.append(issue("CURATED_MISSING", rid, "검수 데이터 없음: 원본 참고 계획만 제공합니다."))
            continue
        try:
            recipe = curated_projection(raw)
        except (ValidationError, TypeError):
            complete = False
            issues.append(issue("INVALID_CURATED_SCHEMA", rid, "검수 데이터 스키마 검증 실패", "error"))
            continue
        if recipe.recipe_id != rid:
            complete = False
            issues.append(issue("RECIPE_ID_MISMATCH", rid, "검수 레시피 ID 불일치", "error"))
            continue
        source = recipe.source
        if source.kind == "llm_extracted":
            issues.append(issue("LLM_EXTRACTED_UNVERIFIED", rid, "LLM 데이터는 자동으로 검수 완료가 되지 않습니다."))
        if state["data_mode"] == "live" and source.kind == "fixture":
            complete = False
            issues.append(issue("FIXTURE_IN_LIVE", rid, "실제 모드에서 Fixture를 사용할 수 없습니다.", "error"))
            continue
        if source.kind == "db":
            if (original.get("version") != recipe.recipe_version or source.version != recipe.recipe_version
                    or source.recipe_id != rid):
                complete = False
                issues.append(issue("RECIPE_VERSION_MISMATCH", rid, "DB와 검수 데이터의 ID/버전 불일치", "error"))
                continue
            if original.get("verification") != "verified":
                issues.append(issue("DB_UNVERIFIED", rid, "DB 레시피 검증 상태가 verified가 아닙니다."))
            if original.get("base_servings") != recipe.planning.base_servings:
                issues.append(issue("BASE_SERVINGS_MISMATCH", rid, "원본과 검수 기준 인분이 다르거나 원본에 없습니다."))
        if recipe.verification.get("verified") is not True or not all([
                source.reference, source.checked_on, source.checked_by]):
            issues.append(issue("VERIFICATION_INCOMPLETE", rid, "검증 상태, 출처 문서, 확인일 및 확인자 근거가 필요합니다."))
        normalized.append(recipe)
    return {"original_recipes": originals, "normalized_recipes": normalized,
            "curated_complete": complete, "validation_issues": issues}


def customize_recipes(state):
    recipes = [r.model_copy(deep=True) for r in state["normalized_recipes"]]
    issues, rows, trace = list(state["validation_issues"]), [], []
    target = state["request"]["servings"]
    for recipe in recipes:
        rid, facts = recipe.recipe_id, recipe.planning
        if facts.base_servings is None:
            issues.append(issue("BASE_SERVINGS_UNKNOWN", rid, "기준 인분이 없어 정확한 인분 조정 불가"))
        keys = [i.key for i in facts.ingredients]
        if len(keys) != len(set(keys)):
            issues.append(issue("DUPLICATE_INGREDIENT", rid, "재료 키 중복", "error"))
        local = {}
        changed = False
        for ingredient in facts.ingredients:
            row, calculation = scale_ingredient(ingredient, facts.base_servings, target)
            rows.append({**row, "recipe_id": rid})
            trace.append({**calculation, "recipe_id": rid})
            local[ingredient.key] = row
            changed |= row["adjusted_quantity"] != row["original_quantity"]
            if ingredient.scale is None:
                issues.append(issue("SCALE_RULE_UNVERIFIED", rid + ":" + ingredient.key, "검수된 분량 조정 규칙 없음"))
            if not row["calculable"] or (ingredient.scale != "qualitative" and row["adjusted_quantity"] is None):
                issues.append(issue("QUANTITY_UNKNOWN", rid + ":" + ingredient.key, "수량 계산 근거 부족"))
            if ingredient.scale == "qualitative" and not ingredient.amount_text.strip():
                issues.append(issue("QUALITATIVE_TEXT_MISSING", rid + ":" + ingredient.key, "정성 수량 원문 누락", "error"))
            if ingredient.quantity is not None and ingredient.amount_text:
                parsed = parse_quantity(ingredient.amount_text)
                if parsed["quantity"] is not None:
                    from .quantity import convert_unit
                    try:
                        if convert_unit(parsed["quantity"], parsed["unit"], row["unit"]) != ingredient.quantity:
                            raise ValueError("mismatch")
                    except ValueError:
                        issues.append(issue("ORIGINAL_QUANTITY_MISMATCH", rid + ":" + ingredient.key, "검수 수량과 보존된 원문 수량 불일치", "error"))
        preference = state["request"]["preferences"].get(rid, {})
        for key, value in preference.items():
            if value == "normal":
                continue
            guidance = facts.preference_rules.get(key, {}).get(value)
            if guidance:
                trace.append({"recipe_id": rid, "preference": key, "value": value, "guidance": guidance})
            else:
                issues.append(issue("PREFERENCE_UNSUPPORTED", rid + ":" + key, "검수된 취향 조정 안내 없음"))
        for task in facts.tasks:
            has_templates = bool(TEMPLATE.search(task.instruction))
            if changed and not has_templates and not task.quantity_safe_without_templates:
                issues.append(issue("INSTRUCTION_QUANTITY_UNREVIEWED", rid + ":" + task.task_id, "수량 변경 후 단계 원문 일치 여부 검수 필요"))
            if changed and has_templates and not task.quantity_template_complete:
                issues.append(issue("INSTRUCTION_TEMPLATE_COVERAGE", rid + ":" + task.task_id,
                                    "변경 대상 수량이 모두 템플릿으로 반영되는지 검수 필요"))
            # G2 card (planning-step-card/v1): reviewed title if it passes the same check, ingredients from the
            # instruction's own quantity templates (same rendered amounts). No template -> [] (no guessing).
            from .cards import curated_card, valid_title
            task.title = valid_title(task.title, task.instruction)
            task.ingredients = curated_card(task.instruction, facts.ingredients, local)
            try:
                task.instruction = render_instruction(task.instruction, local)
            except ValueError:
                issues.append(issue("INGREDIENT_TEMPLATE_REFERENCE", rid + ":" + task.task_id, "재료 수량 템플릿 참조 또는 수량 누락", "error"))
        for requirement in facts.appliance_requirements:
            condition = requirement.cooking_condition
            if condition is None:
                continue
            if condition.weight_ingredient_keys:
                from .quantity import convert_unit
                try:
                    if len(condition.weight_ingredient_keys) != len(set(condition.weight_ingredient_keys)):
                        raise ValueError("duplicate weight ingredient")
                    weight = Decimal(0)
                    for key in condition.weight_ingredient_keys:
                        row = local[key]
                        if not row["calculable"] or row["adjusted_quantity"] is None:
                            raise ValueError("unknown mass")
                        weight += convert_unit(row["adjusted_quantity"], row["unit"], "g")
                    if weight <= 0:
                        raise ValueError("nonpositive mass")
                    condition.weight_g = weight
                except (KeyError, ValueError):
                    condition.verification.verified = False
                    issues.append(issue("APPLIANCE_WEIGHT_REFERENCE", rid + ":" + requirement.requirement_id,
                                        "가전 분량의 검수된 재료 참조 또는 질량 단위가 필요합니다.", "error"))
            elif facts.base_servings is None or Decimal(target) != facts.base_servings:
                condition.verification.verified = False
                issues.append(issue("APPLIANCE_WEIGHT_UNREVIEWED", rid + ":" + requirement.requirement_id,
                                    "인분 변경 후 가전 조리 분량을 확인할 검수 재료 참조가 없습니다."))
    return {"customized_recipes": recipes, "ingredients": rows, "calculation_trace": trace,
            "cooking_tasks": merge_tasks(recipes), "validation_issues": issues}


def prepare_tools(state):
    tools, tasks, issues = make_tools(state["customized_recipes"], state["cooking_tasks"])
    return {"required_tools": tools, "cooking_tasks": tasks,
            "validation_issues": state["validation_issues"] + issues}


def adapt_appliances(state, provider=None):
    specs, settings, issues = adapt_requirements(state["customized_recipes"], state["request"]["appliance_ids"], provider,
                                                data_mode=state["data_mode"])
    tasks = state["cooking_tasks"]
    by_id = {t.task_id: t for t in tasks}
    setting_ids = {s.setting_id for s in settings}
    by_setting = {s.setting_id: s for s in settings}
    capacities = dict(state.get("capacities", {}))
    if len(setting_ids) != len(settings):
        issues.append(issue("DUPLICATE_APPLIANCE_SETTING", "appliance_settings", "가전 요구 ID 중복", "error"))
    for recipe in state["customized_recipes"]:
        for req in recipe.planning.appliance_requirements:
            for key in req.task_ids:
                task = by_id.get(recipe.recipe_id + ":" + key)
                if task is None:
                    issues.append(issue("APPLIANCE_TASK_REFERENCE", recipe.recipe_id, "가전 요구 작업 참조 없음", "error"))
                else:
                    setting_id = recipe.recipe_id + ":" + req.requirement_id
                    if task.appliance_setting_ref not in {None, setting_id}:
                        issues.append(issue("APPLIANCE_REQUIREMENT_CONFLICT", task.task_id, "복수 가전 요구 참조 충돌", "error"))
                    task.appliance_setting_ref = setting_id
                    setting = by_setting[setting_id]
                    if setting.appliance_id:
                        resource = f"appliance:{setting.appliance_id}:device"
                        task.required_resources.update(setting.required_resources or {resource: 1})
                        for key, count in (setting.resource_capacities or {resource: 1}).items():
                            capacities[key] = min(capacities.get(key, count), count)
                    else:
                        task.required_resources["appliance:unresolved"] = 1
                    if setting.validation_status == "VERIFIED" and setting.final_setting:
                        duration = setting.final_setting.get("duration_sec")
                        if duration is not None:
                            if Decimal(str(duration)) == Decimal(str(duration)).to_integral_value():
                                task.duration_sec = int(duration)
                            else:
                                issues.append(issue("TASK_DURATION_PRECISION", task.task_id, "작업 시간은 정수 초 단위여야 합니다."))
    for task in tasks:
        if task.appliance_setting_ref and task.appliance_setting_ref not in setting_ids:
            issues.append(issue("APPLIANCE_SETTING_REFERENCE", task.task_id, "가전 설정 참조 없음", "error"))
        if any(key.startswith("appliance:") for key in task.required_resources) and not task.appliance_setting_ref:
            issues.append(issue("APPLIANCE_REQUIREMENT_MISSING", task.task_id, "가전 자원에 대응하는 검수 설정 요구 없음"))
    return {"appliance_specs": specs, "appliance_settings": settings, "cooking_tasks": tasks, "capacities": capacities,
            "validation_issues": state["validation_issues"] + issues}


def build_cooking_plan(state):
    order = {rid: i for i, rid in enumerate(state["request"]["recipe_ids"])}
    tasks, stages, issues = schedule(state["cooking_tasks"], order, state.get("capacities"))
    return {"cooking_tasks": tasks, "stages": stages, "validation_issues": state["validation_issues"] + issues}


def limited(state):
    # Raw records remain reference material, never converted to executable tasks.
    ingredients = []
    for recipe in state.get("original_recipes", []):
        for original in recipe.get("ingredients", []):
            parsed = parse_quantity(original.get("amount_text", ""))
            ingredients.append({"recipe_id": recipe["recipe_id"], "key": original.get("key"), "name": original.get("name"),
                                "amount_text": parsed["amount_text"], "original_quantity": parsed["quantity"],
                                "adjusted_quantity": None, "unit": parsed["unit"], "display": parsed["amount_text"],
                                "scale": None, "calculable": False, "reference_only": True})
    return {"cooking_tasks": [], "stages": [], "calculation_trace": [], "ingredients": ingredients,
            "validation_issues": state["validation_issues"] + [
                issue("REFERENCE_ONLY", "recipes", "전체 검수 데이터가 없어 원본 참고 결과만 제공합니다.")]}


def blocked(state):
    return {"cooking_tasks": [], "stages": []}


def validate_plan(state):
    issues = list(state.get("validation_issues", []))
    if state.get('request',{}).get('auto_generate'):
        from .autogen import validate_generated
        issues.extend(validate_generated(state))
    tasks, stages = state.get("cooking_tasks", []), state.get("stages", [])
    recipes = state.get("normalized_recipes", [])
    request = state.get("request", {})
    issues.extend(validate_appliance_plan(state.get("appliance_settings", []), tasks, state["data_mode"]))
    if tasks:
        order = {rid: i for i, rid in enumerate(request["recipe_ids"])}
        issues.extend(validate_structure(tasks, stages, state.get("capacities", {}), order))
        issues.extend(validate_calculations(recipes, state.get("ingredients", []), request["servings"]))
    if state["data_mode"] == "fixture":
        issues.append(issue("FIXTURE_ONLY", "data_mode", "알고리즘 테스트용 데이터이며 운영 실행 검증이 아닙니다."))
    status = classify(issues, state["data_mode"], bool(tasks))
    analyses = list(state.get("recipe_analysis", []))
    if request.get("auto_generate"):
        from .assessment import assess
        index = next((i for i, x in enumerate(analyses) if x.get("kind") == "autogenerated-plan/v1"), None)
        base = analyses[index] if index is not None else {"kind": "autogenerated-plan/v1"}
        merged = {**base, "execution_assessment": assess(status, issues, tasks, base)}
        shared_video = (request.get("context") or {}).get("shared_video")
        if shared_video and tasks:
            # Video is never on the critical path: only a link snapshot is published; a failure is a note.
            try:
                from .video_link import link_request
                merged["video_link_request"] = link_request(
                    {"recipe_analysis": [merged], "cooking_tasks": [t.model_dump(mode="json") for t in tasks]},
                    state.get("original_recipes", []), shared_video)
            except Exception as exc:
                merged["video_link_request"] = {"status": "UNAVAILABLE", "error": type(exc).__name__, "blocking": False}
        if index is None:
            analyses.append(merged)
        else:
            analyses[index] = merged
    result = CookingPlan(recipes=deepcopy(state.get("original_recipes", [])),
                         recipe_analysis=analyses, evidence=state.get("evidence", []),
                         evidence_events=state.get("evidence_events", []), spec_supplements=state.get("spec_supplements", []),
                         web_calculation_previews=state.get("web_calculation_previews", []), missing_fields=state.get("missing_fields", []),
                         target_servings=request.get("servings"), ingredients=state.get("ingredients", []),
                         required_tools=state.get("required_tools", []), appliance_settings=state.get("appliance_settings", []),
                         appliance_specs=state.get("appliance_specs", []),
                         cooking_tasks=tasks, dependencies=[(p, t.task_id) for t in tasks for p in t.depends_on],
                         stages=stages, calculation_trace=state.get("calculation_trace", []), sources=[r.source for r in recipes],
                         validation_issues=issues, execution_ready=status == "READY", plan_status=status, data_mode=state["data_mode"])
    return {"result": result, "validation_issues": issues}

"""Bounded optional enrichment nodes; original evidence and operational facts stay separate."""
from .runtime import ExternalFailure, RequestRuntime
from .schemas import Issue


def live_runtime(limits=None, *, collect_evidence=False):
    from .llm.provider import OpenAIProvider
    from .evidence.search import TavilyProvider
    return RequestRuntime(llm=OpenAIProvider(), web=TavilyProvider() if collect_evidence else None, **({"limits": limits} if limits else {}))


def route_recipes(state, runtime):
    if any(issue.code == "FIXED_SERVINGS" for issue in state.get("validation_issues", [])):
        return "limited"
    if state.get('request',{}).get('auto_generate') and state.get('original_recipes') and not any(
            issue.severity in {'error','system'} for issue in state['validation_issues']):
        return 'generate_plan'
    if state["curated_complete"]:
        return "customize_recipes"
    if (runtime is not None and runtime.llm is not None and state.get("original_recipes")
            and not any(issue.severity in {"error", "system"} for issue in state["validation_issues"])):
        return "structure_recipe"
    return "limited"


def structure_recipe(state, runtime):
    from .llm.recipe_parser import structure_recipes
    existing = {recipe.recipe_id: recipe for recipe in state["normalized_recipes"]}
    originals = [raw for raw in state["original_recipes"] if raw["recipe_id"] not in existing]
    issues = list(state["validation_issues"])
    try:
        parsed, analysis = structure_recipes(originals, runtime, state["request"]["servings"])
        existing.update({recipe.recipe_id: recipe for recipe in parsed})
        issues.append(Issue(code="LLM_EXTRACTED_UNVERIFIED", location="recipes", reason="LLM 추출 및 추론은 사람이 검수한 실행 근거가 아닙니다."))
        for record in analysis:
            for code in record["validation_codes"]:
                issues.append(Issue(code=code, location=record["recipe_id"], reason="추출 결과와 원본의 일치 검증이 부족합니다."))
        return {"normalized_recipes": [existing[rid] for rid in state["request"]["recipe_ids"] if rid in existing],
                "recipe_analysis": analysis, "extraction_usable": len(existing) == len(state["request"]["recipe_ids"]),
                "validation_issues": issues}
    except ExternalFailure as exc:
        return {"recipe_analysis": [], "extraction_usable": False,
                "validation_issues": issues + [Issue(code=exc.code, location="structure_recipe", reason="외부 레시피 구조화를 완료하지 못해 원본 참고 결과로 제한합니다.")]}


def gaps(state):
    missing = []
    normalized = {recipe.recipe_id: recipe for recipe in state.get("normalized_recipes", [])}
    def add(code, location, required_from):
        missing.append({"code": code, "location": location, "required_from": required_from})
    for raw in state.get("original_recipes", []):
        if state.get('request',{}).get('auto_generate') and raw['recipe_id'] in state['request'].get('base_servings',{}):
            continue
        if raw.get("base_servings") is None and raw.get("planning", {}).get("base_servings") is None:
            candidate = normalized.get(raw["recipe_id"])
            add("BASE_SERVINGS_UNVERIFIED" if candidate and candidate.planning.base_servings is not None else "BASE_SERVINGS_MISSING",
                raw["recipe_id"], "recipe_source_or_review")
    for recipe in state.get("customized_recipes", []):
        for req in recipe.planning.appliance_requirements:
            condition = req.cooking_condition
            if condition is None:
                add("COOKING_CONDITION_MISSING", req.requirement_id, "recipe_source")
                continue
            mode = condition.source_mode
            required = ["duration_sec"] + (["power_w"] if mode == "MICROWAVE" else ["temperature_c"] if mode in {"OVEN_BAKE", "AIR_FRY", "GRILL"} else ["heat_level"])
            for field in required:
                if getattr(condition.source_setting, field) is None:
                    add("COOKING_" + field.upper() + "_MISSING", req.requirement_id, "official_document")
            if condition.preheat is None:
                add("PREHEAT_CONSTRAINT_UNKNOWN", req.requirement_id, "official_document")
            if not condition.cookware:
                add("COOKWARE_CONSTRAINT_UNKNOWN", req.requirement_id, "official_document")
    if state.get("appliance_settings") and not state.get("appliance_specs"):
        add("USER_APPLIANCE_CONTEXT_MISSING", "appliances", "user_input")
    for raw in state.get("appliance_specs", []):
        code = raw["model_code"]
        for name, mode in raw.get("modes", {}).items():
            if mode.get("support") != "SUPPORTED":
                continue
            fields = ["duration_sec", "power_w"] if name == "MICROWAVE" else ["temperature_c", "duration_sec"] if name in {"OVEN_BAKE", "AIR_FRY", "GRILL"} else ["heat_level"]
            for field in fields:
                domain = mode.get(field)
                if domain is None:
                    add("MODE_SPEC_MISSING", code + ":" + name + ":" + field, "official_document")
                elif not domain.get("values") and domain.get("step") is None:
                    add("SETTING_INTERVAL_MISSING", code + ":" + name + ":" + field, "official_document")
    for setting in state.get("appliance_settings", []):
        if setting.validation_status != "VERIFIED":
            add("CONVERSION_RULE_MISSING", setting.setting_id, "official_document_or_review")
    # Stable deduplication without deleting legitimate duplicate ingredients.
    return list({(item["code"], item["location"]): item for item in missing}.values())


def needs_evidence(state, runtime):
    return bool(runtime and runtime.web and state.get("appliance_specs") and
                any(setting.validation_status not in {"VERIFIED", "FIXTURE_VALIDATED"} for setting in state.get("appliance_settings", [])))


def gather_evidence(state, runtime):
    from .evidence.search import retrieve_documents
    from .evidence.extractor import extract_guidance
    from .evidence.validator import model_in_text, preview_web_rules, validate_evidence
    from .appliance.models import ApplianceSpec
    missing = gaps(state)
    reasons = sorted({item["code"] for item in missing if item["required_from"] != "user_input"})
    raw_specs = [spec["raw"] for spec in state["appliance_specs"]]
    conditions = [req.cooking_condition for recipe in state["customized_recipes"] for req in recipe.planning.appliance_requirements if req.cooking_condition]
    context = ({"food_type": conditions[0].food_type, "source_mode": conditions[0].source_mode,
                "food_state": conditions[0].food_state, "weight_g": str(conditions[0].weight_g)} if conditions else None)
    events, documents = [], []
    issues = list(state["validation_issues"])
    try:
        documents, events = retrieve_documents(raw_specs, runtime, reasons)
        # Retrieval happens before the one shared document-LLM call. A page that
        # merely mentions a product is not sufficient evidence for missing settings.
        insufficient = not documents or any(not model_in_text(doc["model_code"], doc["body"]) or
                                              not any(word in doc["body"] for word in ["간격", "단위", "출력", "온도", "조리시간", "increment"])
                                              for doc in documents)
        if insufficient:
            extra, fallback_events = retrieve_documents(raw_specs, runtime, reasons, fallback=True, context=context)
            known_urls = {doc["url"] for doc in documents}
            documents += [doc for doc in extra if doc["url"] not in known_urls]
            events += fallback_events
        if not documents:
            raise ExternalFailure("DOCUMENT_BODY_UNAVAILABLE")
        contexts = [{"model_code": raw["model_code"], "missing": reasons} for raw in raw_specs]
        extraction = extract_guidance(documents, runtime, contexts)
        specs = [ApplianceSpec.model_validate(raw) for raw in state["appliance_specs"]]
        findings, supplements = validate_evidence(extraction, documents, specs, conditions)
        previews = preview_web_rules(extraction, documents, specs, conditions, supplements)
        events.append({"action": "evidence_validation", "findings": len(findings),
                       "source_matched": sum(item["status"] == "SOURCE_MATCHED_UNVERIFIED" for item in findings),
                       "automatic_verification": False})
        issues.append(Issue(code="WEB_EVIDENCE_UNVERIFIED", location="evidence", reason="공식 원문 후보를 확보했으나 적용 조건과 사람 검수가 필요합니다."))
        return {"evidence": findings, "spec_supplements": supplements, "web_calculation_previews": previews,
                "evidence_events": events, "missing_fields": missing, "validation_issues": issues}
    except ExternalFailure as exc:
        events.append({"action": "evidence_restricted", "code": exc.code})
        return {"evidence": [], "spec_supplements": [], "web_calculation_previews": [], "evidence_events": events,
                "missing_fields": missing, "validation_issues": issues + [Issue(code=exc.code, location="evidence", reason="외부 근거 확보가 부족해 기존 제한을 유지합니다.")]}

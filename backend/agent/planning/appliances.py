"""Shared appliance engine and providers. Produces plans, never device commands."""
from copy import deepcopy
import json
from pathlib import Path
from typing import Protocol

from pydantic import ValidationError

from .appliance.calculate import apply_intervals, calculate_rule
from .appliance.models import ApplianceSpec, CookingCondition
from .appliance.normalize import normalize_appliance, normalize_mode
from .appliance.rules import load_rules, select_rule
from .appliance.validate import validate_context, validate_final
from .repository import ApplianceRepository, CatalogUnavailable
from .schemas import ApplianceSetting, Issue


class ApplianceProvider(Protocol):
    def get_specs(self, appliance_ids: list[str]) -> list[dict]: ...


class UnimplementedApplianceProvider:
    """No account/device context in C0; never interprets user IDs as catalog models."""
    def get_specs(self, appliance_ids):
        return []

    def get_rules(self):
        return load_rules()


class CatalogSelectionProvider:
    """Developer-selected catalog models, explicitly not account registrations."""
    def __init__(self, repository=None):
        self.repository = repository or ApplianceRepository()

    def get_specs(self, appliance_ids):
        result = []
        for selected in dict.fromkeys(appliance_ids):
            if not selected.startswith("catalog:"):
                continue
            model = selected.removeprefix("catalog:")
            raw = self.repository.get_model(model)
            if raw is not None:
                if raw["model_code"] != model.strip().upper():
                    raise CatalogUnavailable("Catalog model identity mismatch")
                result.append({**raw, "_appliance_id": selected, "_selection_origin": "catalog"})
        return result

    def get_rules(self):
        return load_rules()


class RegisteredApplianceProvider:
    def __init__(self, owner_id, repository=None):
        if not owner_id:
            raise ValueError("verified owner context required")
        self.owner_id = owner_id
        self.repository = repository or ApplianceRepository()

    def get_specs(self, appliance_ids):
        return [{**raw, "_appliance_id": raw["appliance_id"], "_selection_origin": "registered"}
                for raw in self.repository.get_registered(self.owner_id, appliance_ids)]

    def get_rules(self):
        return load_rules()


class FixtureApplianceProvider:
    def __init__(self, directory=None, rules=None):
        root = Path(directory) if directory else Path(__file__).parent.parent / "tests" / "fixtures" / "appliances"
        self.specs = [json.loads(path.read_text(encoding="utf-8")) for path in sorted(root.glob("*.json"))]
        self.rules = load_rules(data_mode="fixture") if rules is None else rules

    def get_specs(self, appliance_ids):
        return [deepcopy(raw) for raw in self.specs if raw["_appliance_id"] in appliance_ids]

    def get_rules(self):
        return deepcopy(self.rules)


MESSAGES = {
    "RULE_NOT_FOUND": "현재 음식·모델·원본 조건에 적용할 검증 규칙이 없습니다.",
    "RULE_CONFLICT": "동일 우선순위의 검증 규칙이 충돌하여 설정을 확정하지 않습니다.",
    "APPLIANCE_SPEC_UNVERIFIED": "현재 모델의 모드별 사양과 출처 검증이 부족합니다.",
    "COOKING_EVIDENCE_UNVERIFIED": "원본 조리법의 검증 근거가 필요합니다.",
    "FIXTURE_APPLIANCE_ONLY": "합성 데이터 계산 검증이며 운영 최종 설정은 생성하지 않습니다.",
    "APPLIANCE_CONTEXT_MISSING": "등록 가전의 소유자 정보 또는 개발용 카탈로그 선택이 필요합니다.",
    "MODE_UNSUPPORTED": "대상 모델에서 해당 조리 모드를 지원하지 않습니다.",
    "MANUAL_HEAT_GUIDANCE": "검증된 모델별 화력 대응표를 확보한 후 수동으로 설정해야 합니다.",
    "APPLIANCE_NOT_IMPLEMENTED": "기존 1차 요구 형식에는 구조화된 조리 조건이 연결되지 않았습니다. cooking_condition 입력이 필요합니다.",
}


def problem(code, location, severity="limitation"):
    return Issue(code=code, location=location, reason=MESSAGES.get(code, code), severity=severity)


def calculate_appliance(condition, spec, rules, *, data_mode="live", setting_id="standalone"):
    """Single source of truth for standalone Playground and full Graph calculations."""
    if data_mode not in {"live", "fixture"}:
        raise ValueError("invalid data mode")
    condition = CookingCondition.model_validate(condition) if isinstance(condition, dict) else condition
    spec = ApplianceSpec.model_validate(spec) if isinstance(spec, dict) else spec
    common = dict(setting_id=setting_id, appliance_id=spec.appliance_id, model_code=spec.model_code,
                  source_setting=condition.source_setting.model_dump(), data_mode=data_mode,
                  selection_origin=spec.selection_origin, validation_status="UNVERIFIED")
    trace = [{"step": "source_condition", "condition": condition.model_dump()},
             {"step": "appliance_spec", "normalization_status": spec.normalization_status,
              "exact_model": spec.exact_model, "data_mode": spec.data_mode, "modes": {k: v.model_dump() for k, v in spec.modes.items()}}]
    rule, failure, rule_trace = select_rule(rules, condition, spec, data_mode)
    trace += rule_trace
    source_refs = sorted(set(spec.source_refs + ([condition.source.reference] if condition.source.reference else [])))
    if rule is None:
        mode = spec.modes.get(normalize_mode(condition.source_mode))
        compatibility = "UNKNOWN"
        severity = "error" if failure == "RULE_CONFLICT" else "limitation"
        issues = [problem(failure, setting_id, severity)]
        if mode and mode.support == "UNSUPPORTED":
            compatibility = "UNSUPPORTED"
            issues.append(problem("MODE_UNSUPPORTED", setting_id, "error"))
        elif spec.appliance_type in {"induction", "hybrid"}:
            compatibility = "MANUAL_GUIDANCE"
            issues.append(problem("MANUAL_HEAT_GUIDANCE", setting_id))
        if not spec.verification.verified:
            issues.append(problem("APPLIANCE_SPEC_UNVERIFIED", setting_id))
        return ApplianceSetting(**common, compatibility=compatibility, calculation_trace=trace, source_refs=source_refs,
                                validation_issues=issues, limitation="; ".join(i.reason for i in issues))
    common.update(cooking_mode=rule.target_mode, conversion_rule_id=rule.rule_id, conversion_rule_version=rule.rule_version)
    compatibility = rule.rule_type if rule.rule_type in {"DIRECT_MATCH", "OFFICIAL_MAPPING"} else "VERIFIED_CONVERSION"
    source_refs = sorted(set(source_refs + [rule.source.reference]))
    failures = validate_context(condition, spec, rule, data_mode)
    calculated, candidate = None, None
    try:
        calculated, calculation_trace = calculate_rule(rule, condition)
        trace += calculation_trace
        candidate, interval_trace, interval_failures = apply_intervals(calculated, spec.modes[rule.target_mode], rule)
        trace += interval_trace
        failures += interval_failures
        if candidate:
            failures += validate_final(candidate, condition, spec, rule)
    except ValidationError:
        failures.append("CALCULATED_SETTING_INVALID")
    except ValueError as exc:
        known = {"CONVERSION_PARAMETERS_MISSING", "SOURCE_TEMPERATURE_MISSING", "SOURCE_DURATION_MISSING",
                 "POWER_TIME_INPUT_MISSING", "TABLE_EXACT_MATCH_REQUIRED", "HEAT_MAPPING_MISSING"}
        failures.append(str(exc) if str(exc) in known else "CALCULATION_INPUT_INVALID")
    errors = {"MODEL_NOT_CONFIRMED", "MODE_NOT_SUPPORTED", "MODE_WEIGHT_LIMIT_EXCEEDED", "BURNER_NOT_FOUND",
              "SETTING_OUT_OF_RANGE", "MODE_SETTING_COMBINATION_UNSUPPORTED", "FINAL_COMBINATION_UNVERIFIED",
              "PREHEAT_UNSUPPORTED", "COOKWARE_UNSUPPORTED", "CALCULATION_INPUT_INVALID", "CALCULATED_SETTING_INVALID"}
    issues = [problem(code, setting_id, "error" if code in errors else "limitation") for code in sorted(set(failures))]
    fixture = data_mode == "fixture" or spec.data_mode == "fixture" or any(s.kind == "fixture" for s in [rule.source, spec.source, condition.source])
    if not failures and fixture:
        common["validation_status"] = "FIXTURE_VALIDATED"
        issues.append(problem("FIXTURE_APPLIANCE_ONLY", setting_id))
    elif not failures:
        common["validation_status"] = "VERIFIED"
    elif any(i.severity == "error" for i in issues):
        common["validation_status"] = "FAILED"
    safe_candidate = candidate if not failures else None
    final = safe_candidate if common["validation_status"] == "VERIFIED" and not fixture else None
    trace.append({"step": "final_validation", "accepted": final is not None, "fixture_math_passed": not failures and fixture,
                  "reasons": [i.code for i in issues]})
    device = f"appliance:{spec.appliance_id}:device"
    resources, capacities = {device: 1}, {device: 1}
    if spec.appliance_type in {"induction", "hybrid"} and spec.verification.verified and spec.exact_model and condition.burner_id:
        burner = f"appliance:{spec.appliance_id}:burner:{condition.burner_id}"
        resources[burner] = 1
        capacities[burner] = 1
        capacities[device] = spec.max_concurrent_burners
    return ApplianceSetting(**common, compatibility=compatibility,
                            calculated_setting=calculated.model_dump() if calculated else None,
                            candidate_setting=safe_candidate.model_dump() if safe_candidate else None,
                            final_setting=final.model_dump() if final else None,
                            calculation_trace=trace, source_refs=source_refs, validation_issues=issues,
                            execution_type="manual" if final else "unsupported", required_resources=resources,
                            resource_capacities=capacities, limitation="; ".join(i.reason for i in issues) or None)


def adapt_requirements(recipes, appliance_ids, provider=None, *, data_mode="live"):
    requirements = [(recipe, requirement) for recipe in recipes for requirement in recipe.planning.appliance_requirements]
    if not requirements:
        return [], [], []
    provider = provider or UnimplementedApplianceProvider()
    raw_specs, issues = [], []
    try:
        raw_specs = provider.get_specs(appliance_ids)
        rules = provider.get_rules() if hasattr(provider, "get_rules") else load_rules(data_mode=data_mode)
    except CatalogUnavailable:
        rules = []
        issues.append(problem("CATALOG_UNAVAILABLE", "appliances", "system"))
    specs = [normalize_appliance(raw, data_mode="fixture" if raw.get("_selection_origin") == "fixture" else "live",
                                 appliance_id=raw.get("_appliance_id"), selection_origin=raw.get("_selection_origin", "catalog")) for raw in raw_specs]
    settings = []
    for recipe, requirement in requirements:
        setting_id = f"{recipe.recipe_id}:{requirement.requirement_id}"
        if requirement.cooking_condition is None:
            legacy = problem("APPLIANCE_NOT_IMPLEMENTED", setting_id)
            result = ApplianceSetting(setting_id=setting_id, source_setting=requirement.source_setting,
                                      data_mode=data_mode, validation_issues=[legacy], limitation=legacy.reason)
        elif not specs:
            missing = problem("APPLIANCE_CONTEXT_MISSING", setting_id)
            result = ApplianceSetting(setting_id=setting_id, source_setting=requirement.cooking_condition.source_setting.model_dump(),
                                      validation_status="UNVERIFIED", data_mode=data_mode, validation_issues=[missing], limitation=missing.reason)
        else:
            candidates = [calculate_appliance(requirement.cooking_condition, spec, rules, data_mode=data_mode, setting_id=setting_id) for spec in specs]
            eligible = [c for c in candidates if c.validation_status in {"VERIFIED", "FIXTURE_VALIDATED"}]
            result = (eligible or candidates)[0]
            result.calculation_trace.append({"step": "device_selection", "candidate_models": [c.model_code for c in candidates],
                                             "candidate_statuses": [c.validation_status for c in candidates], "selected": result.model_code})
        result.task_ids = [f"{recipe.recipe_id}:{key}" for key in requirement.task_ids]
        result.recipe_id = recipe.recipe_id
        settings.append(result)
        issues.extend(result.validation_issues)
    return [spec.model_dump(mode="json") for spec in specs], settings, issues

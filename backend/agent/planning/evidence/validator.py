from copy import deepcopy
from decimal import Decimal, InvalidOperation
import re

from ..appliance.calculate import apply_intervals, calculate_rule
from ..appliance.models import CookingCondition, Domain, ModeSpec, SettingValues
from ..appliance.normalize import ALIASES, normalize_mode
from ..appliance.rules import applicability
from ..llm.recipe_parser import scalar_in_quote

UNITS = {"temperature_c": "degC", "duration_sec": "s", "power_w": "W", "heat_level": "level", "weight_range_g": "g"}


def model_in_text(model, text):
    return re.search(r"(?<![A-Z0-9_-])" + re.escape(model.upper()) + r"(?![A-Z0-9_-])", text.upper()) is not None


def validate_evidence(extraction, documents, specs, conditions=None):
    by_url = {doc["url"]: doc for doc in documents}
    findings, conflicts = [], {}
    for index, finding in enumerate(extraction.findings):
        record = finding.model_dump(mode="json")
        canonical_unit = {"℃":"degC", "°C":"degC", "초":"s", "sec":"s", "단":"level", "그램":"g", "와트":"W"}.get(finding.unit, finding.unit)
        record["unit"] = canonical_unit
        record.update(evidence_id=f"evidence-{index + 1}", verification="retrieved_unverified", validation_codes=[])
        doc = by_url.get(finding.document_url)
        if doc is None or not finding.quote or finding.quote not in doc["body"]:
            record["validation_codes"].append("DOCUMENT_QUOTE_MISMATCH")
        expected_model = doc.get("model_code") if doc else None
        if not expected_model or expected_model not in finding.model_codes or not model_in_text(expected_model, doc["body"]):
            record["validation_codes"].append("DOCUMENT_MODEL_MISMATCH")
        if doc and doc.get("representative_model") not in {None, expected_model} and not model_in_text(expected_model, finding.quote):
            record["validation_codes"].append("MODEL_SCOPE_NOT_PROVEN")
        mode = normalize_mode(finding.mode)
        field_path = "/" + finding.field_path.strip("/")
        record["field_path"] = field_path
        if mode is None or field_path.startswith("/modes/") and field_path.split("/")[2] != mode:
            record["validation_codes"].append("DOCUMENT_MODE_MISMATCH")
        if mode and not any(mapped == mode and alias.casefold() in finding.quote.casefold() for alias, mapped in ALIASES.items()):
            record["validation_codes"].append("DOCUMENT_MODE_QUOTE_MISMATCH")
        if not scalar_in_quote(finding.value, finding.quote, canonical_unit):
            record["validation_codes"].append("DOCUMENT_VALUE_MISMATCH")
        field = next((name for name in UNITS if name in finding.field_path), None)
        if field and canonical_unit != UNITS[field]:
            record["validation_codes"].append("DOCUMENT_UNIT_MISMATCH")
        if finding.scope != "spec" and any(value is None or value == [] for value in [finding.food_type, finding.food_state, finding.weight_g, finding.preheat, finding.cookware]):
            record["validation_codes"].append("COOKING_APPLICABILITY_INCOMPLETE")
        if finding.scope != "spec" and conditions:
            try:
                matches = any(finding.food_type == condition.food_type and finding.food_state == condition.food_state
                              and Decimal(finding.weight_g) == condition.weight_g and finding.preheat == condition.preheat
                              and set(condition.cookware) <= set(finding.cookware) and mode == normalize_mode(condition.source_mode)
                              for condition in conditions)
            except (InvalidOperation, TypeError):
                matches = False
            if not matches:
                record["validation_codes"].append("COOKING_CONTEXT_MISMATCH")
        record["model_code"] = expected_model
        record["status"] = "SOURCE_MATCHED_UNVERIFIED" if not record["validation_codes"] else "REJECTED"
        key = (expected_model, field_path, finding.food_type, finding.food_state, finding.weight_g)
        if record["status"] != "REJECTED":
            conflicts.setdefault(key, []).append(record)
        findings.append(record)
    for group in conflicts.values():
        if len({record["value"] for record in group}) > 1:
            for record in group:
                record["status"] = "CONFLICT"
                record["validation_codes"].append("DOCUMENT_CONFLICT")
    supplements = []
    by_model = {spec.model_code: spec for spec in specs}
    for finding in findings:
        if finding["status"] != "SOURCE_MATCHED_UNVERIFIED" or finding["scope"] != "spec":
            continue
        spec = by_model.get(finding["model_code"])
        parts = finding["field_path"].strip("/").split("/")
        if spec is None or len(parts) != 4 or parts[0] != "modes" or parts[2] not in {"temperature_c", "duration_sec", "power_w", "heat_level"} or parts[3] not in {"minimum", "maximum", "step", "values"}:
            continue
        mode = spec.modes.get(parts[1])
        domain = getattr(mode, parts[2]) if mode else None
        original = getattr(domain, parts[3]) if domain else None
        proposed = finding["value"]
        conflict = original is not None and original != [] and str(original) != proposed
        supplements.append({"model_code": spec.model_code, "field_path": finding["field_path"], "db_value": original,
                            "proposed_value": proposed, "evidence_id": finding["evidence_id"],
                            "status": "CONFLICT" if conflict else "CANDIDATE_ONLY", "verification": "retrieved_unverified"})
    return findings, supplements


def supplemented_specs(specs, supplements):
    """Request-local candidate copies only; database and trusted specs are unchanged."""
    copies = [spec.model_copy(deep=True) for spec in specs]
    for spec in copies:
        groups = {}
        for item in supplements:
            if item["model_code"] != spec.model_code or item["status"] != "CANDIDATE_ONLY":
                continue
            _, mode, field, member = item["field_path"].strip("/").split("/")
            groups.setdefault((mode, field), {})[member] = item["proposed_value"]
        for (mode, field), values in groups.items():
            target = spec.modes.setdefault(mode, ModeSpec())
            original = getattr(target, field)
            merged = original.model_dump() if original else {}
            try:
                for member, value in values.items():
                    merged[member] = [Decimal(v) for v in re.split(r"[,/|\s]+", value.strip()) if v] if member == "values" else Decimal(value)
                setattr(target, field, Domain.model_validate(merged))
            except ValueError:
                continue
        spec.verification.verified = False
    return copies


def preview_web_rules(extraction, documents, specs, conditions, supplements=None):
    """Existing math engine is reused, without changing any operational verification flag."""
    output = []
    specs = supplemented_specs(specs, supplements or [])
    by_url = {doc["url"]: doc for doc in documents}
    for candidate in extraction.rule_candidates:
        rule = candidate.rule.model_copy(deep=True)
        rule.source.kind = "retrieved"
        rule.source.reference = candidate.document_url
        rule.source.checked_by, rule.source.checked_on = None, None
        rule.verification.verified = False
        doc = by_url.get(candidate.document_url)
        record = {"rule": rule.model_dump(mode="json"), "verification": "retrieved_unverified", "final_setting": None,
                  "calculated_setting": None, "validation_codes": []}
        if doc is None or not candidate.quote or candidate.quote not in doc["body"]:
            record["validation_codes"].append("RULE_QUOTE_MISMATCH")
        # Numbers alone do not establish scope; exact applicability is checked below.
        numeric = [(value, "g") for value in rule.weight_range_g]
        numeric += [(value, UNITS[field]) for field, value in rule.required_source_setting.model_dump().items() if value is not None]
        numeric += [(value, unit) for value, unit in [(rule.parameters.temperature_offset_c,"degC"), (rule.parameters.time_multiplier,None), (rule.parameters.target_power_w,"W")] if value is not None]
        for row in rule.parameters.table:
            numeric += [(row.weight_g,"g")]
            if row.source_power_w is not None:
                numeric += [(row.source_power_w,"W")]
            numeric += [(value,UNITS[field]) for field,value in row.setting.model_dump().items() if value is not None]
        numeric += [(value,"level") for value in rule.parameters.heat_map.values()]
        numeric += [(policy.max_deviation,UNITS[field]) for field,policy in rule.rounding_policy.items()]
        numeric += [(value,UNITS[field]) for setting in rule.allowed_final_settings for field,value in setting.model_dump().items() if value is not None]
        if any(not scalar_in_quote(value, candidate.quote, unit) for value,unit in numeric):
            record["validation_codes"].append("RULE_NUMBER_MISMATCH")
        if rule.rule_type in {"POWER_TIME", "TEMPERATURE_TIME"}:
            explicit = "=" in candidate.quote if rule.rule_type == "POWER_TIME" else any(word in candidate.quote for word in ["변환", "환산", "계수", "offset", "multiplier"])
            if not explicit:
                record["validation_codes"].append("RULE_FORMULA_NOT_DOCUMENTED")
        modes_in_quote = {mapped for alias, mapped in ALIASES.items() if alias.casefold() in candidate.quote.casefold()}
        if rule.source_mode not in modes_in_quote or rule.target_mode not in modes_in_quote:
            record["validation_codes"].append("RULE_MODE_SCOPE_UNGROUNDED")
        if not any(food in candidate.quote for food in rule.food_types) or not any(state in candidate.quote for state in rule.food_states):
            record["validation_codes"].append("RULE_FOOD_SCOPE_UNGROUNDED")
        if not all(cookware in candidate.quote for cookware in rule.cookware):
            record["validation_codes"].append("RULE_COOKWARE_UNGROUNDED")
        if "예열" not in candidate.quote and "preheat" not in candidate.quote.lower():
            record["validation_codes"].append("RULE_PREHEAT_UNGROUNDED")
        else:
            no_preheat = re.search(r"예열.{0,8}(?:없|불필요|하지)|no preheat|without preheat", candidate.quote, re.I) is not None
            if rule.preheat == no_preheat:
                record["validation_codes"].append("RULE_PREHEAT_MISMATCH")
        application_failures = []
        fatal = bool(record["validation_codes"])
        for condition in conditions:
            for spec in specs:
                if fatal:
                    continue
                if not doc or not model_in_text(spec.model_code, doc["body"]):
                    continue
                reasons = [code for code in applicability(rule, condition, spec, "live") if code != "RULE_UNVERIFIED"]
                if reasons:
                    application_failures += reasons
                    continue
                try:
                    calculated, trace = calculate_rule(rule, condition)
                    interval, interval_trace, failures = apply_intervals(calculated, spec.modes[rule.target_mode], rule)
                    record.update(calculated_setting=calculated.model_dump(mode="json"), calculation_trace=trace + interval_trace,
                                  candidate_setting=interval.model_dump(mode="json") if interval else None)
                    record["validation_codes"] += failures
                except ValueError:
                    record["validation_codes"].append("RULE_CALCULATION_REJECTED")
        if record["calculated_setting"] is None and not record["validation_codes"]:
            record["validation_codes"] += sorted(set(application_failures)) or ["RULE_APPLICABILITY_UNCONFIRMED"]
        output.append(record)
    return output

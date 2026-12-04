"""Setting feasibility and cooking provenance are separate validation gates."""
from .models import evidenced


def validate_context(condition, spec, rule, data_mode):
    failures = []
    if not spec.exact_model or spec.normalization_status == "FAILED":
        failures.append("MODEL_NOT_CONFIRMED")
    if spec.normalization_issues:
        failures.append("SPEC_NORMALIZATION_ISSUES")
    if not condition.verification.verified or not evidenced(condition.source):
        failures.append("COOKING_EVIDENCE_UNVERIFIED")
    if not spec.verification.verified or not evidenced(spec.source):
        failures.append("APPLIANCE_SPEC_UNVERIFIED")
    if data_mode == "live" and (spec.data_mode == "fixture" or spec.source.kind == "fixture" or condition.source.kind == "fixture"):
        failures.append("FIXTURE_IN_LIVE")
    mode = spec.modes.get(rule.target_mode)
    if mode is None or mode.support != "SUPPORTED":
        failures.append("MODE_NOT_SUPPORTED")
        return failures
    if condition.preheat and mode.preheat != "SUPPORTED":
        failures.append("PREHEAT_UNSUPPORTED" if mode.preheat == "UNSUPPORTED" else "PREHEAT_UNCONFIRMED")
    if not mode.cookware:
        failures.append("COOKWARE_UNCONFIRMED")
    elif not set(condition.cookware) <= set(mode.cookware):
        failures.append("COOKWARE_UNSUPPORTED")
    if mode.weight_range_g is None:
        failures.append("MODE_WEIGHT_LIMIT_UNKNOWN")
    elif not mode.weight_range_g[0] <= condition.weight_g <= mode.weight_range_g[1]:
        failures.append("MODE_WEIGHT_LIMIT_EXCEEDED")
    if condition.burner_id is not None:
        allowed = {str(i) for i in range(1, (spec.burner_count or 0) + 1)}
        if condition.burner_id not in allowed:
            failures.append("BURNER_NOT_FOUND")
    return failures


def validate_final(setting, condition, spec, rule):
    required = {"OVEN_BAKE": {"temperature_c", "duration_sec"}, "AIR_FRY": {"temperature_c", "duration_sec"},
                "GRILL": {"temperature_c", "duration_sec"}, "MICROWAVE": {"power_w", "duration_sec"},
                "STIR_FRY": {"heat_level"}, "BOIL": {"heat_level"}, "SIMMER": {"heat_level"}}[rule.target_mode]
    errors = []
    if any(getattr(setting, field) is None for field in required):
        errors.append("REQUIRED_TARGET_SETTING_MISSING")
    forbidden = {"MICROWAVE": {"temperature_c", "heat_level"}, "OVEN_BAKE": {"power_w", "heat_level"},
                 "AIR_FRY": {"power_w", "heat_level"}, "GRILL": {"power_w", "heat_level"},
                 "STIR_FRY": {"temperature_c", "power_w"}, "BOIL": {"temperature_c", "power_w"},
                 "SIMMER": {"temperature_c", "power_w"}}[rule.target_mode]
    if any(getattr(setting, field) is not None for field in forbidden):
        errors.append("MODE_SETTING_COMBINATION_UNSUPPORTED")
    if rule.allowed_final_settings and setting not in rule.allowed_final_settings:
        errors.append("FINAL_COMBINATION_UNVERIFIED")
    return errors

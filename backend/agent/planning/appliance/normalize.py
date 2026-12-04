"""Normalize only explicitly observed facts. Product-wide bounds stay observations."""
from copy import deepcopy
from decimal import Decimal, InvalidOperation
import re

from pydantic import ValidationError
from .models import ApplianceSpec, Domain, Evidence, ModeSpec, Verification, evidenced

ALIASES = {
    "OVEN_BAKE": "OVEN_BAKE", "오븐 굽기": "OVEN_BAKE", "오븐": "OVEN_BAKE", "오븐기능": "OVEN_BAKE",
    "AIR_FRY": "AIR_FRY", "에어프라이": "AIR_FRY", "에어프라이 조리": "AIR_FRY",
    "MICROWAVE": "MICROWAVE", "전자레인지": "MICROWAVE", "전자레인지 조리": "MICROWAVE", "레인지기능": "MICROWAVE",
    "GRILL": "GRILL", "그릴": "GRILL", "그릴기능": "GRILL",
    "STIR_FRY": "STIR_FRY", "볶기": "STIR_FRY", "BOIL": "BOIL", "끓이기": "BOIL",
    "SIMMER": "SIMMER", "약한 불로 끓이기": "SIMMER",
}


def normalize_mode(value):
    return ALIASES.get(value.strip()) if isinstance(value, str) else None


def support(value):
    if value is True or value == "O" or value == "SUPPORTED":
        return "SUPPORTED"
    if value is False or value == "X" or value == "UNSUPPORTED":
        return "UNSUPPORTED"
    return "UNKNOWN"


def positive(value):
    if isinstance(value, bool):
        raise ValueError("boolean is not a setting")
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError("invalid number") from None
    if not result.is_finite() or result <= 0:
        raise ValueError("number must be finite and positive")
    return result


def temperature_range(value):
    if not isinstance(value, str):
        raise ValueError("expected temperature range string")
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*[~～–-]\s*(\d+(?:\.\d+)?)\s*(?:℃|°C)?\s*", value)
    if not match:
        raise ValueError("unknown temperature range")
    return Domain(minimum=positive(match[1]), maximum=positive(match[2]))


def power_list(value):
    values = value if isinstance(value, list) else re.split(r"\s*/\s*", value.strip()) if isinstance(value, str) else []
    if not values:
        raise ValueError("unknown output list")
    return sorted({positive(v) for v in values})


def tokens(value):
    return value if isinstance(value, list) else value.split("|") if isinstance(value, str) else []


def normalize_appliance(raw, *, requested_model=None, data_mode="live", appliance_id=None, selection_origin="catalog"):
    if data_mode not in {"live", "fixture"}:
        raise ValueError("invalid data mode")
    if not isinstance(raw, dict):
        raw = {"invalid_original": deepcopy(raw)}
    code = raw.get("model_code", "")
    if not isinstance(code, str) or not code.strip() or not isinstance(raw.get("capabilities"), dict) or not isinstance(raw.get("source", {}), dict):
        return ApplianceSpec(model_code=str(code), appliance_id=appliance_id or "unknown", appliance_type="unknown",
                             data_mode=data_mode, normalization_status="FAILED", normalization_issues=["INVALID_SPEC_SCHEMA"], raw=deepcopy(raw))
    code = code.strip().upper()
    caps, source_raw = raw["capabilities"], raw.get("source", {})
    issues = []
    representative = source_raw.get("representative_model")
    valid_reference = representative is None or isinstance(representative, str)
    if not valid_reference:
        issues.append("INVALID_MODEL_REFERENCE")
    exact = valid_reference and (requested_model is None or code == requested_model.strip().upper()) and (not representative or representative.upper() == code)
    if not exact:
        issues.append("MODEL_CODE_MISMATCH")
    modes = {}
    for field, status in [("modes_supported", "SUPPORTED"), ("modes_not_supported", "UNSUPPORTED")]:
        for token in tokens(caps.get(field)):
            mode = normalize_mode(token)
            if mode:
                if mode in modes and modes[mode].support != status:
                    issues.append("CONTRADICTORY_MODE_SUPPORT")
                    modes[mode].support = "UNKNOWN"
                else:
                    modes[mode] = ModeSpec(support=status)
    structured = caps.get("mode_specs", {})
    if not isinstance(structured, dict):
        structured = {}
        issues.append("INVALID_MODE_SPECS")
    for key, value in structured.items():
        mode = normalize_mode(key)
        try:
            if not mode:
                raise ValueError("unknown mode")
            parsed = ModeSpec.model_validate(value)
            if mode in modes and modes[mode].support not in {"UNKNOWN", parsed.support}:
                raise ValueError("contradiction")
            modes[mode] = parsed
        except (ValidationError, ValueError):
            issues.append("INVALID_MODE_SPEC")
            if mode:
                modes[mode] = ModeSpec()
    observed_temp, observed_power = None, []
    if caps.get("oven_temp_c") not in (None, ""):
        try:
            observed_temp = temperature_range(caps["oven_temp_c"])
        except ValueError:
            issues.append("INVALID_TEMPERATURE_RANGE")
    if caps.get("mw_power_levels_w") is not None or caps.get("mw_power_range_w") is not None:
        try:
            observed_power = power_list(caps.get("mw_power_levels_w", caps.get("mw_power_range_w")))
            microwave = modes.setdefault("MICROWAVE", ModeSpec())
            if microwave.power_w is None:
                microwave.power_w = Domain(values=observed_power)
        except (ValueError, ValidationError):
            issues.append("INVALID_POWER_LIST")
    refs = [v for v in source_raw.values() if isinstance(v, str) and ("http://" in v or "https://" in v)]
    try:
        evidence = Evidence.model_validate({k: v for k, v in source_raw.items() if k in Evidence.model_fields})
    except ValidationError:
        evidence = Evidence()
        issues.append("INVALID_SOURCE")
    if evidence.reference:
        refs.append(evidence.reference)
    verification = raw.get("verification", {})
    verified = isinstance(verification, dict) and verification.get("verified") is True and evidenced(evidence)
    if evidence.kind == "fixture" and data_mode == "live":
        verified = False
        issues.append("FIXTURE_IN_LIVE")
    numeric = {}
    for field, output in [("rated_power_w", "rated_power_observation_w"), ("capacity_l", "capacity_l"),
                          ("burner_count", "burner_count"), ("heat_level_max", "heat_level_max")]:
        if caps.get(field) is not None:
            try:
                number = positive(caps[field])
                if output in {"burner_count", "heat_level_max"}:
                    if number != number.to_integral_value():
                        raise ValueError("integer required")
                    number = int(number)
                numeric[output] = number
            except ValueError:
                issues.append("INVALID_" + field.upper())
    concurrency = caps.get("max_concurrent_burners", 1)
    if not verified or type(concurrency) is not int or not 1 <= concurrency <= numeric.get("burner_count", 1):
        concurrency = 1
    required_fields = {"OVEN_BAKE": ["temperature_c", "duration_sec"], "AIR_FRY": ["temperature_c", "duration_sec"],
                       "GRILL": ["temperature_c", "duration_sec"], "MICROWAVE": ["power_w", "duration_sec"],
                       "STIR_FRY": ["heat_level"], "BOIL": ["heat_level"], "SIMMER": ["heat_level"]}
    def domain_known(domain):
        return domain is not None and (bool(domain.values) or (domain.minimum is not None and domain.maximum is not None and domain.step is not None))
    supported = [(name, mode) for name, mode in modes.items() if mode.support == "SUPPORTED"]
    complete_modes = bool(supported) and all(
        mode.cookware and mode.weight_range_g and mode.preheat != "UNKNOWN"
        and all(domain_known(getattr(mode, field)) for field in required_fields[name]) for name, mode in supported)
    complete = verified and exact and bool(structured) and complete_modes and not issues
    return ApplianceSpec(model_code=code, appliance_id=appliance_id or f"catalog:{code}",
                         appliance_type=raw.get("appliance_type") if isinstance(raw.get("appliance_type"), str) else "unknown",
                         display_name=raw.get("display_name") if isinstance(raw.get("display_name"), str) else "",
                         selection_origin=selection_origin, data_mode=data_mode, exact_model=exact, modes=modes,
                         observed_temperature_c=observed_temp, observed_power_w=observed_power,
                         source=evidence, source_refs=sorted(set(refs)), verification=Verification(verified=verified),
                         normalization_status="COMPLETE" if complete else "PARTIAL", normalization_issues=issues,
                         max_concurrent_burners=concurrency, flags={k: support(caps.get(k)) for k in ["steam", "turbo", "auto_off", "thinq_homepage_listed"]},
                         raw=deepcopy(raw), **numeric)

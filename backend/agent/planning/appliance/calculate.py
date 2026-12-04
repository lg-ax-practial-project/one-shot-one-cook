"""Decimal calculations and device-setting candidates, without cooking assumptions."""
from decimal import Decimal, ROUND_FLOOR, ROUND_CEILING, localcontext

from .models import SettingValues


def exact_unit(value, source, target):
    groups = {"s": ("time", Decimal(1)), "min": ("time", Decimal(60)),
              "g": ("mass", Decimal(1)), "kg": ("mass", Decimal(1000)), "W": ("power", Decimal(1)), "kW": ("power", Decimal(1000))}
    amount = Decimal(str(value))
    if not amount.is_finite() or amount <= 0 or source not in groups or target not in groups or groups[source][0] != groups[target][0]:
        raise ValueError("invalid exact unit conversion")
    return amount * groups[source][1] / groups[target][1]


def calculate_rule(rule, condition):
    setting = condition.source_setting.model_dump()
    p = rule.parameters
    formula = "target = source (verified direct match)"
    with localcontext() as context:
        context.prec = 28
        if rule.rule_type == "TEMPERATURE_TIME":
            if p.temperature_offset_c is None and p.time_multiplier is None:
                raise ValueError("CONVERSION_PARAMETERS_MISSING")
            if p.temperature_offset_c is not None:
                if setting["temperature_c"] is None:
                    raise ValueError("SOURCE_TEMPERATURE_MISSING")
                setting["temperature_c"] += p.temperature_offset_c
            if p.time_multiplier is not None:
                if setting["duration_sec"] is None:
                    raise ValueError("SOURCE_DURATION_MISSING")
                setting["duration_sec"] *= p.time_multiplier
            formula = "T_target = T_source + offset; t_target = t_source * multiplier"
        elif rule.rule_type == "POWER_TIME":
            if p.target_power_w is None or setting["power_w"] is None or setting["duration_sec"] is None:
                raise ValueError("POWER_TIME_INPUT_MISSING")
            setting["duration_sec"] = setting["power_w"] * setting["duration_sec"] / p.target_power_w
            setting["power_w"] = p.target_power_w
            formula = "t_target = P_source * t_source / P_target"
        elif rule.rule_type in {"OFFICIAL_MAPPING", "QUANTITY_TABLE"}:
            matches = [row for row in p.table if row.weight_g == condition.weight_g
                       and (row.source_power_w is None or row.source_power_w == condition.source_setting.power_w)]
            if len(matches) != 1:
                raise ValueError("TABLE_EXACT_MATCH_REQUIRED")
            setting = matches[0].setting.model_dump()
            formula = "exact verified table selection; no interpolation"
        elif rule.rule_type == "HEAT_MAPPING":
            heat = p.heat_map.get(rule.source_mode)
            if heat is None:
                raise ValueError("HEAT_MAPPING_MISSING")
            setting["heat_level"] = heat
            formula = "verified model-specific action-to-heat table selection"
    result = SettingValues.model_validate(setting)
    trace = [{"step": "calculate", "rule_id": rule.rule_id, "rule_version": rule.rule_version,
              "formula": formula, "source_values": condition.source_setting.model_dump(),
              "parameters": p.model_dump(), "calculated_values": result.model_dump(),
              "units": {"temperature_c": "degC", "duration_sec": "s", "power_w": "W", "heat_level": "level"}}]
    return result, trace


def candidates(value, domain):
    value = Decimal(str(value))
    if not value.is_finite() or value <= 0:
        raise ValueError("INVALID_SETTING_VALUE")
    if domain is None:
        raise ValueError("SETTING_DOMAIN_UNKNOWN")
    if domain.values:
        values = sorted(domain.values)
        if value < values[0] or value > values[-1]:
            raise ValueError("SETTING_OUT_OF_RANGE")
        return {"lower": max((v for v in values if v <= value), default=None),
                "upper": min((v for v in values if v >= value), default=None)}
    if domain.minimum is None or domain.maximum is None or domain.step is None:
        raise ValueError("SETTING_INTERVAL_UNKNOWN")
    if not domain.minimum <= value <= domain.maximum:
        raise ValueError("SETTING_OUT_OF_RANGE")
    position = (value - domain.minimum) / domain.step
    lower = domain.minimum + position.to_integral_value(rounding=ROUND_FLOOR) * domain.step
    upper = domain.minimum + position.to_integral_value(rounding=ROUND_CEILING) * domain.step
    return {"lower": lower if lower >= domain.minimum else None, "upper": upper if upper <= domain.maximum else None}


def apply_intervals(calculated, mode, rule):
    selected, trace, changes, failures = calculated.model_dump(), [], [], []
    for field, value in calculated.model_dump().items():
        if value is None:
            continue
        try:
            pair = candidates(value, getattr(mode, field))
            lower, upper = pair["lower"], pair["upper"]
            chosen = None
            policy = rule.rounding_policy.get(field)
            if lower == upper == value:
                chosen = Decimal(value)
            elif policy is not None and policy.policy != "exact":
                if policy.policy == "floor":
                    chosen = lower
                elif policy.policy == "ceil":
                    chosen = upper
                elif lower is not None and upper is not None and value - lower != upper - value:
                    chosen = lower if value - lower < upper - value else upper
                if chosen is None or abs(chosen - value) > policy.max_deviation:
                    raise ValueError("ROUNDING_TOLERANCE_EXCEEDED")
            if chosen is None:
                raise ValueError("VERIFIED_ROUNDING_REQUIRED")
            if chosen != value:
                changes.append(field)
            selected[field] = int(chosen) if field == "heat_level" and chosen == chosen.to_integral_value() else chosen
            trace.append({"step": "setting_interval", "field": field, "calculated": value, **pair,
                          "policy": policy.model_dump() if policy else {"policy": "exact"}, "selected": chosen,
                          "domain": getattr(mode, field).model_dump()})
        except ValueError as exc:
            failures.append(str(exc))
            trace.append({"step": "setting_interval", "field": field, "calculated": value,
                          "reason": str(exc), "domain": getattr(mode, field).model_dump() if getattr(mode, field) else None})
    result = SettingValues.model_validate(selected) if not failures else None
    coupled_change = len(changes) > 1 or ("power_w" in changes and calculated.duration_sec is not None)
    if result and coupled_change and not any(row == result for row in rule.allowed_final_settings):
        failures.append("JOINT_ROUNDING_UNVERIFIED")
        result = None
    return result, trace, failures

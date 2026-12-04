"""Synthetic arithmetic/provenance cases. No real cooking or appliance commands."""
from copy import deepcopy
from decimal import Decimal
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from agent.planning.appliances import FixtureApplianceProvider, calculate_appliance
from agent.planning.appliance.models import CookingCondition, ConversionRule, Domain, ModeSpec, SettingValues
from agent.planning.appliance.normalize import normalize_appliance, normalize_mode, power_list, support, temperature_range
from agent.planning.appliance.calculate import apply_intervals, calculate_rule, candidates, exact_unit
from agent.planning.appliance.rules import applicability, load_rules, select_rule

ROOT = Path(__file__).parent / "fixtures"


@pytest.fixture
def bundle():
    provider = FixtureApplianceProvider()
    conditions = {name: CookingCondition.model_validate_json((ROOT / "appliance_conditions" / (name + ".json")).read_text(encoding="utf-8"))
                  for name in ["oven", "microwave", "induction"]}
    specs = {raw["appliance_type"]: normalize_appliance(raw, data_mode="fixture", appliance_id=raw["_appliance_id"], selection_origin="fixture")
             for raw in provider.specs}
    return provider, conditions, specs


@pytest.mark.parametrize("raw,expected", [("40~230", (40, 230)), (" 80 ～ 250℃ ", (80, 250)), ("40-230", (40, 230))])
def test_temperature_range(raw, expected):
    result = temperature_range(raw)
    assert (result.minimum, result.maximum) == expected and result.step is None


@pytest.mark.parametrize("raw", ["unknown", "230~40", "0~230", "40~Infinity", "40/230", 230])
def test_invalid_temperature(raw):
    with pytest.raises(ValueError):
        temperature_range(raw)


@pytest.mark.parametrize("raw", [[1000, 800, 600, 400, 200], "200 / 400 / 600 / 800 / 1000"])
def test_output_lists(raw):
    assert power_list(raw) == [200, 400, 600, 800, 1000]


@pytest.mark.parametrize("raw", [[0, 200], [-100], [True], "700,1000", "", ["NaN"], ["Infinity"]])
def test_invalid_output(raw):
    with pytest.raises(ValueError):
        power_list(raw)


@pytest.mark.parametrize("value,expected", [("O", "SUPPORTED"), (True, "SUPPORTED"), ("X", "UNSUPPORTED"), (False, "UNSUPPORTED"), (None, "UNKNOWN"), ("미확인", "UNKNOWN"), (1, "UNKNOWN")])
def test_three_way_support(value, expected):
    assert support(value) == expected


@pytest.mark.parametrize("value,expected", [("오븐 굽기", "OVEN_BAKE"), ("에어프라이", "AIR_FRY"), ("레인지기능", "MICROWAVE"),
                                            ("그릴", "GRILL"), ("볶기", "STIR_FRY"), ("끓이기", "BOIL"), ("약한 불로 끓이기", "SIMMER"),
                                            ("광파오븐", None), ("에어수비드", None), ("인공지능 쿡", None)])
def test_mode_exact_aliases(value, expected):
    assert normalize_mode(value) == expected


def test_no_product_scope_assumptions():
    raw = {"model_code": "OBSERVED", "appliance_type": "oven", "source": {},
           "capabilities": {"rated_power_w": 3400, "capacity_l": 28, "oven_temp_c": "40~230", "quick_cook_max_time": "99분 59초",
                            "heat_level_max": 9, "modes_supported": "에어프라이|레인지기능", "mw_power_range_w": "200 / 400 / 600"}}
    result = normalize_appliance(raw)
    assert result.observed_temperature_c.maximum == 230
    assert result.modes["AIR_FRY"].temperature_c is None and result.modes["AIR_FRY"].duration_sec is None
    assert result.modes["MICROWAVE"].power_w.values == [200, 400, 600]
    assert result.rated_power_observation_w == 3400 and 3400 not in result.observed_power_w
    assert all(mode.weight_range_g is None for mode in result.modes.values())
    assert "OVEN_BAKE" not in result.modes and not result.verification.verified


@pytest.mark.parametrize("raw", [None, [], {}, {"model_code": "x", "capabilities": []}, {"model_code": "", "capabilities": {}}])
def test_bad_spec_schema(raw):
    assert normalize_appliance(raw).normalization_status == "FAILED"


def test_model_identity_and_verified_source(bundle):
    provider, _, _ = bundle
    raw = deepcopy(provider.specs[0])
    assert not normalize_appliance(raw, requested_model="OTHER").exact_model
    raw["source"]["representative_model"] = "OTHER"
    assert not normalize_appliance(raw, data_mode="fixture").exact_model
    result = normalize_appliance(provider.specs[0], data_mode="live")
    assert not result.verification.verified and "FIXTURE_IN_LIVE" in result.normalization_issues


@pytest.mark.parametrize("source,target,value,expected", [("min", "s", "1.5", "90"), ("kg", "g", "0.5", "500"),
                                                         ("s", "min", "90", "1.5"), ("kW", "W", "0.7", "700")])
def test_exact_units(source, target, value, expected):
    assert exact_unit(value, source, target) == Decimal(expected)


@pytest.mark.parametrize("value,source,target", [(0, "min", "s"), (-1, "g", "kg"), ("NaN", "g", "kg"), (1, "g", "s"), (1, "g", "큰술")])
def test_bad_unit_inputs(value, source, target):
    with pytest.raises(ValueError):
        exact_unit(value, source, target)


@pytest.mark.parametrize("name,spec_type,expected", [("oven", "oven", {"temperature_c": Decimal(180), "duration_sec": Decimal(540)}),
                                                  ("microwave", "microwave", {"power_w": Decimal(1000), "duration_sec": Decimal(130)}),
                                                  ("induction", "induction", {"heat_level": 5, "duration_sec": Decimal(300)})])
def test_real_algorithms_fixture_only(bundle, name, spec_type, expected):
    provider, conditions, specs = bundle
    result = calculate_appliance(conditions[name], specs[spec_type], provider.get_rules(), data_mode="fixture")
    assert result.validation_status == "FIXTURE_VALIDATED" and result.final_setting is None
    assert all(result.candidate_setting[key] == value for key, value in expected.items())
    assert result.requires_user_approval and result.execution_type == "unsupported"
    if name == "microwave":
        assert result.calculated_setting["duration_sec"] == Decimal(126)
    assert any(item["step"] == "setting_interval" for item in result.calculation_trace)


def test_direct_official_and_quantity_tables(bundle):
    provider, conditions, specs = bundle
    direct = conditions["oven"].model_copy(deep=True)
    direct.source_model = "FIXTURE-OVEN"
    direct.source_setting.temperature_c = Decimal(180)
    result = calculate_appliance(direct, specs["oven"], provider.get_rules(), data_mode="fixture")
    assert result.compatibility == "DIRECT_MATCH" and result.candidate_setting["duration_sec"] == 600
    official = conditions["microwave"].model_copy(deep=True)
    official.food_type = "synthetic-official"
    result = calculate_appliance(official, specs["microwave"], provider.get_rules(), data_mode="fixture")
    assert result.compatibility == "OFFICIAL_MAPPING" and result.candidate_setting["duration_sec"] == 120
    portion = conditions["oven"].model_copy(deep=True)
    portion.food_type, portion.weight_g = "synthetic-portions", Decimal(400)
    result = calculate_appliance(portion, specs["oven"], provider.get_rules(), data_mode="fixture")
    assert result.candidate_setting["duration_sec"] == 900
    portion.weight_g = Decimal(300)
    result = calculate_appliance(portion, specs["oven"], provider.get_rules(), data_mode="fixture")
    assert result.final_setting is None and result.candidate_setting is None  # no table interpolation


@pytest.mark.parametrize("field,value,code", [("food_type", "other", "FOOD_TYPE_MISMATCH"), ("food_state", "raw", "FOOD_STATE_MISMATCH"),
                                           ("weight_g", Decimal(2000), "WEIGHT_SCOPE_MISMATCH"), ("source_model", "other", "RULE_MODEL_MISMATCH"),
                                           ("source_mode", "BOIL", "SOURCE_MODE_MISMATCH"), ("preheat", None, "PREHEAT_MISMATCH"),
                                           ("cookware", ["metal"], "COOKWARE_MISMATCH")])
def test_rule_scope(bundle, field, value, code):
    provider, conditions, specs = bundle
    condition = conditions["oven"].model_copy(deep=True)
    setattr(condition, field, value)
    rule = next(rule for rule in provider.rules if rule.rule_id == "fixture-oven-conversion")
    assert code in applicability(rule, condition, specs["oven"], "fixture")
    assert calculate_appliance(condition, specs["oven"], [rule], data_mode="fixture").final_setting is None


@pytest.mark.parametrize("change", ["verification", "reference", "excerpt", "checked_by", "retrieved"])
def test_rule_provenance_not_automatic(bundle, change):
    provider, conditions, specs = bundle
    rule = provider.rules[0].model_copy(deep=True)
    if change == "verification":
        rule.verification.verified = False
    elif change == "retrieved":
        rule.source.kind = "retrieved"
    else:
        setattr(rule.source, change, None)
    result = calculate_appliance(conditions["oven"], specs["oven"], [rule], data_mode="fixture")
    assert result.conversion_rule_id is None and result.final_setting is None


def test_rule_conflict_and_specificity(bundle):
    provider, conditions, specs = bundle
    rule = provider.rules[0]
    other = rule.model_copy(deep=True)
    other.rule_id = "conflict"
    other.parameters.time_multiplier = Decimal("1.2")
    result = calculate_appliance(conditions["oven"], specs["oven"], [rule, other], data_mode="fixture")
    assert "RULE_CONFLICT" in {issue.code for issue in result.validation_issues}
    assert result.final_setting is None
    other.weight_range_g = (Decimal(200), Decimal(400))
    selected, failure, _ = select_rule([rule, other], conditions["oven"], specs["oven"], "fixture")
    assert selected.rule_id == "conflict" and failure is None


@pytest.mark.parametrize("value,domain,expected", [
    (180, Domain(minimum=80, maximum=230, step=5), (180,180)),
    (183, Domain(minimum=80, maximum=230, step=5), (180,185)),
    (700, Domain(values=[200,400,600,800,1000]), (600,800)),
])
def test_setting_candidates(value, domain, expected):
    result = candidates(Decimal(value), domain)
    assert (result["lower"], result["upper"]) == expected


@pytest.mark.parametrize("value,domain", [(240, Domain(minimum=80, maximum=230, step=5)), (60, Domain(minimum=80, maximum=230, step=5)),
                                        (100, Domain(minimum=80, maximum=230)), (100, None), (0, Domain(values=[100])),
                                        (1200, Domain(values=[200,1000]))])
def test_no_clamp_or_invented_interval(value, domain):
    with pytest.raises(ValueError):
        candidates(value, domain)


@pytest.mark.parametrize("policy,deviation,expected", [("floor", 3, 180), ("ceil", 2, 185), ("nearest", 2, 185),
                                                      ("floor", 2, None), ("exact", 9, None)])
def test_verified_rounding(bundle, policy, deviation, expected):
    provider, _, _ = bundle
    raw = provider.rules[0].model_dump()
    raw["rounding_policy"] = {"temperature_c": {"policy": policy, "max_deviation": deviation}}
    rule = ConversionRule.model_validate(raw)
    mode = ModeSpec(temperature_c=Domain(minimum=80, maximum=230, step=5))
    result, trace, failures = apply_intervals(SettingValues(temperature_c=183), mode, rule)
    assert (result.temperature_c if result else None) == expected
    assert bool(failures) == (expected is None)


def test_joint_rounding_requires_verified_pair(bundle):
    provider, _, _ = bundle
    raw = provider.rules[0].model_dump()
    raw["rounding_policy"] = {"temperature_c": {"policy":"floor","max_deviation":3}, "duration_sec":{"policy":"ceil","max_deviation":4}}
    rule = ConversionRule.model_validate(raw)
    mode = ModeSpec(temperature_c=Domain(minimum=80,maximum=230,step=5),duration_sec=Domain(minimum=10,maximum=1000,step=10))
    calculated = SettingValues(temperature_c=183, duration_sec=126)
    result, _, failures = apply_intervals(calculated, mode, rule)
    assert result is None and "JOINT_ROUNDING_UNVERIFIED" in failures
    rule.allowed_final_settings = [SettingValues(temperature_c=180,duration_sec=130)]
    result, _, failures = apply_intervals(calculated, mode, rule)
    assert result.duration_sec == 130 and not failures


@pytest.mark.parametrize("field,value", [("weight_g",0), ("weight_g",-1), ("weight_g","NaN"), ("weight_g","Infinity")])
def test_invalid_condition_numbers(bundle, field, value):
    _, conditions, _ = bundle
    raw = conditions["oven"].model_dump()
    raw[field] = value
    with pytest.raises(ValidationError):
        CookingCondition.model_validate(raw)


@pytest.mark.parametrize("field,value", [("temperature_c",0),("duration_sec",-1),("power_w","NaN"),("power_w","Infinity"),("heat_level",0)])
def test_invalid_settings(field, value):
    with pytest.raises(ValidationError):
        SettingValues.model_validate({field:value})


def test_fixture_never_returns_live_final(bundle):
    provider, conditions, specs = bundle
    result = calculate_appliance(conditions["oven"], specs["oven"], provider.rules, data_mode="live")
    assert result.final_setting is None and result.validation_status != "VERIFIED"


def test_missing_rules_and_manual_heat(bundle):
    _, conditions, specs = bundle
    assert calculate_appliance(conditions["oven"], specs["oven"], [], data_mode="fixture").compatibility == "UNKNOWN"
    result = calculate_appliance(conditions["induction"], specs["induction"], [], data_mode="fixture")
    assert result.compatibility == "MANUAL_GUIDANCE" and result.final_setting is None


def test_known_unsupported_mode(bundle):
    _, conditions, specs = bundle
    specs["oven"].modes["OVEN_BAKE"].support = "UNSUPPORTED"
    result = calculate_appliance(conditions["oven"], specs["oven"], [], data_mode="fixture")
    assert result.compatibility == "UNSUPPORTED" and any(i.severity == "error" for i in result.validation_issues)


def test_rule_repository_rejects_duplicate_and_fixture_in_live(tmp_path, bundle):
    provider, _, _ = bundle
    raw = provider.rules[0].model_dump(mode="json")
    (tmp_path / 'a.json').write_text(json.dumps([raw, raw]), encoding="utf-8")
    with pytest.raises(ValueError):
        load_rules(data_mode="fixture", directory=tmp_path)
    (tmp_path / 'a.json').write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ValueError):
        load_rules(data_mode="live", directory=tmp_path)


@pytest.mark.parametrize("change,expected", [
    ("model", "MODEL_NOT_CONFIRMED"), ("spec_proof", "APPLIANCE_SPEC_UNVERIFIED"),
    ("condition_proof", "COOKING_EVIDENCE_UNVERIFIED"), ("interval", "SETTING_INTERVAL_UNKNOWN"),
    ("container", "COOKWARE_UNSUPPORTED"), ("weight", "MODE_WEIGHT_LIMIT_EXCEEDED"),
    ("temperature", "SETTING_OUT_OF_RANGE"), ("invalid_calculation", "CALCULATED_SETTING_INVALID"),
])
def test_final_validation_rejects_candidate(bundle, change, expected):
    provider, conditions, specs = bundle
    condition, spec, rule = conditions["oven"], specs["oven"], provider.rules[0]
    mode = spec.modes["AIR_FRY"]
    if change == "model":
        spec.exact_model = False
    elif change == "spec_proof":
        spec.verification.verified = False
    elif change == "condition_proof":
        condition.verification.verified = False
    elif change == "interval":
        mode.temperature_c.step = None
    elif change == "container":
        mode.cookware = ["other"]
    elif change == "weight":
        mode.weight_range_g = (Decimal(1), Decimal(100))
    elif change == "temperature":
        rule.parameters.temperature_offset_c = Decimal(100)
    else:
        rule.parameters.temperature_offset_c = Decimal(-300)
    result = calculate_appliance(condition, spec, [rule], data_mode="fixture")
    assert expected in {issue.code for issue in result.validation_issues}
    assert result.candidate_setting is None and result.final_setting is None


def test_precision_is_decimal_and_source_immutable(bundle):
    provider, conditions, _ = bundle
    condition = conditions["microwave"]
    rule = next(rule for rule in provider.rules if rule.rule_type == "POWER_TIME")
    before = condition.model_copy(deep=True)
    result, _ = calculate_rule(rule, condition)
    assert isinstance(result.duration_sec, Decimal) and result.duration_sec == Decimal(126)
    assert condition == before


@pytest.mark.parametrize("change", ["version", "wildcard", "negative_multiplier", "invalid_weight", "missing_source"])
def test_rule_schema_rejects_incomplete_evidence_scope(bundle, change):
    provider, _, _ = bundle
    raw = provider.rules[0].model_dump()
    if change == "version":
        raw["rule_version"] = 0
    elif change == "wildcard":
        raw["target_models"] = ["*"]
    elif change == "negative_multiplier":
        raw["parameters"]["time_multiplier"] = -1
    elif change == "invalid_weight":
        raw["weight_range_g"] = [500,100]
    else:
        raw.pop("source")
    with pytest.raises(ValidationError):
        ConversionRule.model_validate(raw)


def test_invalid_representative_reference_is_not_exact(bundle):
    provider, _, _ = bundle
    raw = deepcopy(provider.specs[0])
    raw["source"]["representative_model"] = 123
    result = normalize_appliance(raw, data_mode="fixture")
    assert not result.exact_model and "INVALID_MODEL_REFERENCE" in result.normalization_issues


def test_result_schema_rejects_unverified_or_negative_final():
    from agent.planning.schemas import ApplianceSetting
    with pytest.raises(ValidationError):
        ApplianceSetting(setting_id="x", validation_status="VERIFIED", final_setting={"temperature_c": -1})
    with pytest.raises(ValidationError):
        ApplianceSetting(setting_id="x", validation_status="FIXTURE_VALIDATED", final_setting={"temperature_c": 180}, data_mode="fixture")


def test_preheat_and_container_are_explicit_context(bundle):
    provider, conditions, specs = bundle
    condition, rule, spec = conditions["oven"], provider.rules[0], specs["oven"]
    condition.preheat, rule.preheat = True, True
    spec.modes["AIR_FRY"].preheat = "UNSUPPORTED"
    result = calculate_appliance(condition, spec, [rule], data_mode="fixture")
    assert result.validation_status == "FAILED" and result.final_setting is None
    assert "PREHEAT_UNSUPPORTED" in {issue.code for issue in result.validation_issues}


def test_rounding_power_cannot_keep_time_calculated_for_other_power(bundle):
    provider, _, _ = bundle
    raw = next(rule for rule in provider.rules if rule.rule_type == "POWER_TIME").model_dump()
    raw["rounding_policy"] = {"power_w": {"policy":"ceil","max_deviation":100}}
    rule = ConversionRule.model_validate(raw)
    mode = ModeSpec(power_w=Domain(values=[600,800,1000]), duration_sec=Domain(minimum=10,maximum=1800,step=10))
    result, _, failures = apply_intervals(SettingValues(power_w=700,duration_sec=180), mode, rule)
    assert result is None and "JOINT_ROUNDING_UNVERIFIED" in failures


def test_verified_metadata_does_not_make_missing_interval_complete(bundle):
    provider, _, _ = bundle
    raw = next(raw for raw in provider.specs if raw['appliance_type'] == 'oven')
    raw["capabilities"]["mode_specs"]["AIR_FRY"]["temperature_c"].pop("step")
    result = normalize_appliance(raw, data_mode="fixture")
    assert result.verification.verified and result.normalization_status == "PARTIAL"

"""Rule repository and exact applicability checks. Retrieved documents are not approvals."""
import json
from pathlib import Path

from .models import ConversionRule, evidenced
from .normalize import normalize_mode

RULE_DIR = Path(__file__).resolve().parents[2] / "appliance_rules"
FIXTURE_RULE_DIR = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "appliance_rules"


def load_rules(*, data_mode="live", directory=None):
    if data_mode not in {"live", "fixture"}:
        raise ValueError("invalid rule data mode")
    root = Path(directory) if directory else FIXTURE_RULE_DIR if data_mode == "fixture" else RULE_DIR
    rules, seen = [], set()
    for path in sorted(root.glob("*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        for item in raw if isinstance(raw, list) else [raw]:
            rule = ConversionRule.model_validate(item)
            key = (rule.rule_id, rule.rule_version)
            if key in seen:
                raise ValueError("duplicate rule ID and version")
            if data_mode == "live" and rule.source.kind == "fixture":
                raise ValueError("fixture rule cannot enter live rule repository")
            seen.add(key)
            rules.append(rule)
    return rules


def applicability(rule, condition, spec, data_mode):
    reasons = []
    if not rule.verification.verified or not evidenced(rule.source):
        reasons.append("RULE_UNVERIFIED")
    if data_mode == "live" and rule.source.kind == "fixture":
        reasons.append("FIXTURE_RULE_IN_LIVE")
    if rule.source_mode != normalize_mode(condition.source_mode):
        reasons.append("SOURCE_MODE_MISMATCH")
    if condition.source_model not in rule.source_models or spec.model_code not in rule.target_models:
        reasons.append("RULE_MODEL_MISMATCH")
    if condition.food_type not in rule.food_types:
        reasons.append("FOOD_TYPE_MISMATCH")
    if condition.food_state not in rule.food_states:
        reasons.append("FOOD_STATE_MISMATCH")
    if not rule.weight_range_g[0] <= condition.weight_g <= rule.weight_range_g[1]:
        reasons.append("WEIGHT_SCOPE_MISMATCH")
    if condition.preheat is None or condition.preheat != rule.preheat:
        reasons.append("PREHEAT_MISMATCH")
    if not condition.cookware or not set(condition.cookware) <= set(rule.cookware):
        reasons.append("COOKWARE_MISMATCH")
    if not any(v is not None for v in rule.required_source_setting.model_dump().values()):
        reasons.append("SOURCE_CONDITIONS_MISSING")
    if condition.source_setting != rule.required_source_setting:
        reasons.append("SOURCE_SETTING_MISMATCH")
    mode = spec.modes.get(rule.target_mode)
    if mode is None or mode.support != "SUPPORTED":
        reasons.append("TARGET_MODE_UNCONFIRMED")
    if rule.rule_type == "DIRECT_MATCH" and (rule.source_mode != rule.target_mode or condition.source_model != spec.model_code):
        reasons.append("DIRECT_MODEL_OR_MODE_MISMATCH")
    return sorted(set(reasons))


def rank(rule):
    category = {"DIRECT_MATCH": 0, "OFFICIAL_MAPPING": 1}.get(rule.rule_type, 2)
    # A narrower verified scope wins within the same evidence route. No arbitrary
    # rule-ID tie breaker is used to decide conflicting physical settings.
    return (category, len(rule.source_models) + len(rule.target_models), len(rule.food_types), len(rule.food_states),
            rule.weight_range_g[1] - rule.weight_range_g[0])


def select_rule(rules, condition, spec, data_mode):
    accepted, trace = [], []
    for rule in rules:
        reasons = applicability(rule, condition, spec, data_mode)
        trace.append({"step": "rule_applicability", "rule_id": rule.rule_id, "rule_version": rule.rule_version,
                      "accepted": not reasons, "reasons": reasons})
        if not reasons:
            accepted.append(rule)
    accepted.sort(key=rank)
    if not accepted:
        return None, "RULE_NOT_FOUND", trace
    if len(accepted) > 1 and rank(accepted[0]) == rank(accepted[1]):
        return None, "RULE_CONFLICT", trace
    return accepted[0], None, trace

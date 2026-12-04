"""Read-only real catalog audit. No environment values or user registrations printed."""
from collections import Counter
from datetime import datetime
import hashlib
import json
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
from dotenv import load_dotenv
from agent.planning.repository import ApplianceRepository, CatalogUnavailable, read_planning_catalog
from agent.planning.appliance.normalize import normalize_appliance
from agent.planning.appliances import calculate_appliance
from agent.planning.appliance.rules import load_rules


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    env_file = BACKEND / ".env"
    before = hashlib.sha256(env_file.read_bytes()).hexdigest()
    load_dotenv(env_file, override=False)
    try:
        rows = ApplianceRepository().list_models()
        with read_planning_catalog() as conn:
            readonly = conn.execute("SHOW transaction_read_only").fetchone()["transaction_read_only"]
            registrations = conn.execute("SELECT count(*) AS n FROM oneshot.user_appliances").fetchone()["n"]
        normalized = [normalize_appliance(raw, requested_model=raw["model_code"]) for raw in rows]
        rules = load_rules()
        metrics = {
            "query_success": len(rows), "normalization_status": dict(Counter(spec.normalization_status for spec in normalized)),
            "appliance_types": dict(Counter(spec.appliance_type for spec in normalized)),
            "mode_confirmed": sum(any(mode.support == "SUPPORTED" for mode in spec.modes.values()) for spec in normalized),
            "raw_mode_field_present": sum(bool(row["capabilities"].get("modes_supported")) for row in rows),
            "temperature_range_observed": sum(spec.observed_temperature_c is not None for spec in normalized),
            "output_list_observed": sum(bool(spec.observed_power_w) for spec in normalized),
            "mode_setting_interval_known": sum(any(domain is not None and domain.step is not None for mode in spec.modes.values()
                                                    for domain in [mode.temperature_c, mode.duration_sec, mode.power_w, mode.heat_level]) for spec in normalized),
            "exact_model_confirmed": sum(spec.exact_model for spec in normalized),
            "verified_spec_evidence": sum(spec.verification.verified for spec in normalized),
            "registered_appliance_count": registrations, "verified_live_rule_count": sum(r.verification.verified for r in rules),
            "transaction_read_only": readonly,
        }
        examples = []
        for code, name in [("MLJ28ERN", "oven"), ("MW22CAI", "microwave"), ("BEF3ABWLE", "induction")]:
            spec = next(spec for spec in normalized if spec.model_code == code)
            raw = json.loads((BACKEND / "agent" / "tests" / "fixtures" / "appliance_conditions" / (name + ".json")).read_text(encoding="utf-8"))
            raw["source"]["kind"] = "retrieved"
            raw["verification"]["verified"] = False
            result = calculate_appliance(raw, spec, rules, data_mode="live")
            examples.append({"model_code": code, "source_refs": spec.source_refs, "normalization_status": spec.normalization_status,
                             "input_origin": "synthetic probe condition with real catalog model; not a real cooking validation",
                             "compatibility": result.compatibility, "final_setting": result.final_setting,
                             "validation_codes": [issue.code for issue in result.validation_issues]})
        unchanged = before == hashlib.sha256(env_file.read_bytes()).hexdigest()
        report = {"checked_on": datetime.now(ZoneInfo("Asia/Seoul")).date().isoformat(), "metrics": metrics, "examples": examples,
                  "env_file_unchanged": unchanged, "models": [{"model_code": spec.model_code, "status": spec.normalization_status,
                                                               "exact_model": spec.exact_model, "issues": spec.normalization_issues} for spec in normalized]}
        destination = Path(sys.argv[1]) if len(sys.argv) > 1 else BACKEND / ".local" / "appliance-validation.json"
        destination.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
        print(json.dumps({"metrics": metrics, "examples": examples, "env_file_unchanged": unchanged}, ensure_ascii=False))
        return 0
    except CatalogUnavailable:
        print(json.dumps({"catalog_query": "unavailable", "fixture_fallback": False}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

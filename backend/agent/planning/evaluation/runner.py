"""Planning evaluation runner: live (recorded, budgeted) or replay, with label-based metrics.

Usage (from backend/):
  python -m agent.planning.evaluation.runner --mode live --select live --max-calls 30 \
      --record agent/planning/evaluation/data/recordings/baseline.jsonl --out .local/planning-eval/baseline-live.json
  python -m agent.planning.evaluation.runner --mode replay \
      --recordings agent/planning/evaluation/data/recordings/baseline.jsonl --out .local/planning-eval/replay.json

Only Planning (and a Cooking start dry run, which stores nothing) is executed. No Backend, Worker or DB.
"""
import argparse
import csv
import json
import os
import statistics
import subprocess
from pathlib import Path
from time import perf_counter

from ..runtime import BudgetLimits, ExternalFailure, RequestRuntime
from .recorder import CallBudget, RecordingProvider, ReplayProvider
from .snapshot import DATA_DIR, SnapshotRepository

CASES = DATA_DIR / "cases.json"
LABELS = DATA_DIR / "labels.json"


def backend_limits(seconds=60):
    """Same per-request budget as Backend `detailed_planning.run` for auto_generate (seconds may be raised
    only for recording runs; Backend deadline compliance is then computed from recorded elapsed time)."""
    fields = dict(llm_calls=2, recipe_calls=2, evidence_calls=0, retries=0, search_calls=0, extract_calls=0, documents=0)
    if seconds <= 60:
        return BudgetLimits(seconds=seconds, **fields)
    # Recording runs only: the production model caps seconds at 60, so build without that cap.
    return BudgetLimits.model_construct(seconds=seconds, **fields)


def code_sha():
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True,
                              cwd=Path(__file__).parent).stdout.strip()
    except Exception:
        return os.getenv("EVAL_CODE_SHA", "UNKNOWN")


def request_for(case):
    return {"recipe_ids": case["recipe_ids"], "servings": case.get("servings", 2),
            "preferences": case.get("preferences", {}), "appliance_ids": case.get("appliance_ids", []),
            "guide_mode": "detailed", "auto_generate": True, "base_servings": case.get("base_servings", {}),
            **({"context": case["context"]} if case.get("context") else {})}


def cooking_dry_run(output):
    """Backend `agent_cooking.startable` without the feature flag: nothing is stored."""
    if output["plan_status"] != "READY":
        return {"accepted": False, "code": "NOT_READY"}
    from agent.entrypoints import start_cooking_session
    from agent.cooking.validator import CookingContractError
    from app.services.agent_cooking import agent_plan, context_for
    plan = agent_plan(output)
    context = context_for(plan)
    # Hotfix v4: the user-confirmed in-recipe container counts (Backend context_for gets them in STEP 6).
    for analysis in plan["plan"].get("recipe_analysis") or []:
        confirmed = ((analysis or {}).get("in_recipe_parallel") or {}).get("confirmed_capacities") or {}
        context["capacities"] = {**context["capacities"], **{k: v for k, v in confirmed.items() if type(v) is int and v >= 0}}
    try:
        response = start_cooking_session({"session_id": "eval", "plan_id": "eval", "plan_version": 0,
                                          "plan": plan, "context": context})
    except CookingContractError as exc:
        return {"accepted": False, "code": exc.code}
    result = response["event_result"]
    return {"accepted": result["status"] == "ACCEPTED", "code": result.get("code")}


def run_case(case, provider, repository, seconds=60):
    from ..graph import run_planning
    from ..schemas import DetailedPlanningOutput
    runtime = RequestRuntime(llm=provider, limits=backend_limits(seconds))
    started = perf_counter()
    try:
        plan, trace = run_planning(request_for(case), data_mode="live", repository=repository, runtime=runtime)
        output = DetailedPlanningOutput(plan=plan, plan_status=plan.plan_status, task_drafts=[],
                                        execution_trace=trace).model_dump(mode="json")
        error = None
    except Exception as exc:  # recorded, never hidden
        output, error = None, type(exc).__name__ + ":" + str(getattr(exc, "code", ""))[:80]
    elapsed = round(perf_counter() - started, 3)
    cooking = cooking_dry_run(output) if output else {"accepted": False, "code": "NO_OUTPUT"}
    return {"case_id": case["case_id"], "set": case.get("set"), "recipe_ids": case["recipe_ids"],
            "servings": case.get("servings", 2), "base_servings": case.get("base_servings", {}),
            "appliance_ids": case.get("appliance_ids", []), "output": output, "error": error,
            "elapsed_sec": elapsed, "usage": {k: v for k, v in runtime.stats().items() if k != "events"},
            "runtime_events": runtime.stats()["events"], "cooking": cooking}


def _analysis(plan):
    return next((x for x in plan.get("recipe_analysis", []) if isinstance(x, dict)
                 and x.get("kind") == "autogenerated-plan/v1"), {})


def recipe_metrics(result, rid, label):
    """Per-recipe metrics against a draft/human label. None = NOT_MEASURED."""
    plan = (result.get("output") or {}).get("plan") or {}
    analysis = _analysis(plan)
    details = {k: v for k, v in (analysis.get("tasks") or {}).items() if k.startswith(rid + ":")}
    tasks = [t for t in plan.get("cooking_tasks", []) if t.get("recipe_id") == rid]
    generated = bool(details)
    steps = label.get("step_count")
    covered = {d.get("source_step") for d in details.values() if d.get("source_step")}
    cook_steps = {d.get("source_step") for d in details.values() if d.get("action") == "COOK"}
    prep_steps = {d.get("source_step") for d in details.values() if d.get("action") == "PREP"}
    gate = any(t["task_id"] == rid + ":safety-core-temperature" for t in tasks)
    gate_rule = next((r for d in details.values() for r in d.get("safety_requirements", [])), None)
    ingredients = [x for x in plan.get("ingredients", []) if x.get("recipe_id") == rid]
    extras = [x.get("name") for x in ingredients if str(x.get("key", "")).startswith("extra-")]
    want_extra = label.get("step_only_ingredients", [])
    found_extra = [n for n in want_extra if any(n in (e or "") or (e or "") in n for e in extras)]
    times = [d.get("time") for d in details.values() if d.get("time")]

    def ratio(part, whole):
        return None if not whole else round(part / whole, 4)

    heat = set(label.get("heat_steps", []))
    cut = set(label.get("cut_steps", []))
    return {
        "recipe_id": rid, "generated": generated, "tasks": len(tasks),
        "source_step_coverage": [len(covered & set(range(1, (steps or 0) + 1))), steps] if generated else None,
        "heat_step_recall": [len(heat & cook_steps), len(heat)] if generated and heat else None,
        "prep_step_recall": [len(cut & prep_steps), len(cut)] if generated and cut else None,
        "cook_on_nonheat_steps": sorted(cook_steps - heat) if generated else None,
        "step_only_ingredient_recall": [len(found_extra), len(want_extra)] if generated and want_extra else None,
        "extra_ingredients": extras,
        "needs_core_temp": label.get("needs_core_temp"), "core_gate": gate,
        # D-001: the gate keeps the rule as a reference standard (no measurement); older plans had minimum_c.
        "core_gate_rule_c": (gate_rule.get("reference_standard") or gate_rule).get("minimum_c") if gate_rule else None,
        "label_rule_c": label.get("core_temp_c"),
        "time_source": sum(1 for t in times if t.get("origin") == "SOURCE"),
        "time_ai": sum(1 for t in times if t.get("origin") == "AI_ESTIMATED"),
        "tool_names": sorted({t["name"] for t in plan.get("required_tools", [])}),
        "cookable_label": label.get("cookable"),
        "ratio_heat": ratio(len(heat & cook_steps), len(heat)) if generated else None,
    }


def summarize(results, labels):
    rows = []
    for result in results:
        out = result.get("output") or {}
        plan = out.get("plan") or {}
        issues = plan.get("validation_issues", [])
        errors = (_analysis(plan).get("errors") or
                  next((x.get("errors") for x in plan.get("recipe_analysis", []) if isinstance(x, dict)
                        and x.get("errors")), {}))
        row = {"case_id": result["case_id"], "set": result["set"], "recipe_ids": "+".join(result["recipe_ids"]),
               "servings": result["servings"], "base_servings": json.dumps(result["base_servings"]),
               "appliance_ids": "+".join(result["appliance_ids"]),
               "plan_status": out.get("plan_status", "ERROR"), "cooking_start": result["cooking"]["accepted"],
               "cooking_code": result["cooking"]["code"], "run_error": result["error"],
               "issue_codes": ";".join(sorted({f"{i['code']}/{i['severity']}" for i in issues})),
               "autogen_errors": json.dumps(errors, ensure_ascii=False) if errors else "",
               "tasks": len(plan.get("cooking_tasks", [])), "llm_calls": result["usage"].get("llm_calls"),
               "retries": result["usage"].get("retries"),
               "input_tokens": result["usage"].get("input_tokens"), "output_tokens": result["usage"].get("output_tokens"),
               "token_usage_complete": result["usage"].get("token_usage_complete"),
               "elapsed_sec": result["elapsed_sec"]}
        # TASK-2..4 fields (absent on the baseline code, reported as "")
        assessment = _analysis(plan).get("execution_assessment") or {}
        bases = _analysis(plan).get("base_servings") or {}
        gates = [d for k, d in (_analysis(plan).get("tasks") or {}).items() if k.endswith("safety-core-temperature")]
        row.update({"generation_status": (assessment.get("generation") or {}).get("status", ""),
                    "agent_start": (assessment.get("start") or {}).get("agent", ""),
                    "integration_gap": (assessment.get("start") or {}).get("integration_gap", ""),
                    "conditional_tasks": sum(1 for t in (assessment.get("tasks") or {}).values() if t["status"] == "CONDITIONAL"),
                    "restricted_tasks": sum(1 for t in (assessment.get("tasks") or {}).values() if t["status"] == "RESTRICTED"),
                    "code_fixes": (assessment.get("generation") or {}).get("code_fixes", ""),
                    "repair": json.dumps((assessment.get("generation") or {}).get("repair") or {}, ensure_ascii=False),
                    "servings_mode": "+".join(b.get("mode", "") for b in bases.values()),
                    "gate_kind": "+".join("CONFIRMATION" if d.get("doneness_guidance") is not None or any(r.get("kind") == "DONENESS_CONFIRMATION" for r in d.get("safety_requirements", [])) else "ALTERNATIVE" if d.get("alternative_check") else "MEASUREMENT" for d in gates),
                    "reused_analysis": any((x or {}).get("reused_analysis") for x in (_analysis(plan).get("generation_recovery") or {}).values())})
        for rid in result["recipe_ids"]:
            if rid in labels:
                metrics = recipe_metrics(result, rid, labels[rid])
                for key in ["generated", "source_step_coverage", "heat_step_recall", "prep_step_recall",
                            "cook_on_nonheat_steps", "step_only_ingredient_recall", "needs_core_temp", "core_gate",
                            "core_gate_rule_c", "label_rule_c", "time_source", "time_ai", "cookable_label"]:
                    row.setdefault("m_" + key, [])
                    row["m_" + key].append(metrics[key])
        rows.append(row)
    return rows


def aggregate(rows):
    def count(pred, base=lambda r: True):
        part = sum(1 for r in rows if base(r) and pred(r))
        whole = sum(1 for r in rows if base(r))
        return {"count": part, "denominator": whole, "ratio": round(part / whole, 4) if whole else None}

    def pairs(key):
        values = [v for r in rows for v in r.get("m_" + key, []) if v]
        part, whole = sum(v[0] for v in values), sum(v[1] for v in values)
        return {"count": part, "denominator": whole, "ratio": round(part / whole, 4) if whole else None}

    gates = [(n, g) for r in rows for n, g in zip(r.get("m_needs_core_temp", []), r.get("m_core_gate", []))
             if r.get("m_generated", [False])[0]]
    elapsed = sorted(r["elapsed_sec"] for r in rows)
    calls = [r["llm_calls"] or 0 for r in rows]
    return {
        "runs": len(rows),
        "status": {s: sum(1 for r in rows if r["plan_status"] == s) for s in ["READY", "LIMITED", "BLOCKED", "ERROR"]},
        "ready": count(lambda r: r["plan_status"] == "READY"),
        "cooking_start_accepted": count(lambda r: r["cooking_start"]),
        "generated": count(lambda r: all(r.get("m_generated") or [False])),
        "unnecessary_block": count(lambda r: r["plan_status"] != "READY",
                                   lambda r: all(x is True for x in r.get("m_cookable_label") or [None])),
        "agent_start_allowed": count(lambda r: str(r.get("agent_start", "")).startswith("ALLOWED")),
        "agent_unnecessary_block": count(lambda r: not str(r.get("agent_start", "")).startswith("ALLOWED"),
                                         lambda r: all(x is True for x in r.get("m_cookable_label") or [None])),
        "integration_gap": count(lambda r: r.get("integration_gap") is True),
        "generation_status": {s: sum(1 for r in rows if r.get("generation_status") == s)
                              for s in ["COMPLETE", "RECOVERED", "RECOVERED_WITH_SOURCE_FALLBACK", "FAILED", ""]},
        "conditional_tasks_total": sum(r.get("conditional_tasks") or 0 for r in rows),
        "reused_analysis_runs": sum(1 for r in rows if r.get("reused_analysis")),
        "source_step_coverage": pairs("source_step_coverage"),
        "heat_step_recall": pairs("heat_step_recall"),
        "prep_step_recall": pairs("prep_step_recall"),
        "step_only_ingredient_recall": pairs("step_only_ingredient_recall"),
        "core_gate_missing": {"count": sum(1 for n, g in gates if n and not g),
                              "denominator": sum(1 for n, _ in gates if n)},
        "core_gate_unneeded": {"count": sum(1 for n, g in gates if n is False and g),
                               "denominator": sum(1 for n, _ in gates if n is False)},
        "llm_calls_total": sum(calls),
        "llm_calls_per_run_mean": round(statistics.mean(calls), 3) if calls else None,
        "elapsed_sec": {"mean": round(statistics.mean(elapsed), 3) if elapsed else None,
                        "median": round(statistics.median(elapsed), 3) if elapsed else None,
                        "p95": elapsed[max(0, int(round(0.95 * len(elapsed))) - 1)] if elapsed else None,
                        "max": elapsed[-1] if elapsed else None},
        "input_tokens": sum(r["input_tokens"] or 0 for r in rows),
        "output_tokens": sum(r["output_tokens"] or 0 for r in rows),
    }


def write_csv(rows, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=keys)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v
                             for k, v in row.items()})


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["live", "replay"], required=True)
    parser.add_argument("--cases", default=str(CASES))
    parser.add_argument("--labels", default=str(LABELS))
    parser.add_argument("--select", default="all", help="all | live | comma separated case ids")
    parser.add_argument("--record")
    parser.add_argument("--recordings", nargs="*", default=[])
    parser.add_argument("--allow-loose", action="store_true")
    parser.add_argument("--max-calls", type=int, default=0)
    parser.add_argument("--out", required=True)
    parser.add_argument("--run-label", default="")
    parser.add_argument("--provider-timeout", type=float, default=None,
                        help="recording runs only: longer per-call timeout; real elapsed time is recorded")
    parser.add_argument("--request-seconds", type=float, default=60)
    parser.add_argument("--stop-after-failures", type=int, default=0,
                        help="stop paid calls after N consecutive provider failures (outage guard)")
    args = parser.parse_args(argv)

    cases = json.loads(Path(args.cases).read_text(encoding="utf-8"))["cases"]
    if args.select == "live":
        cases = [c for c in cases if c.get("live")]
    elif args.select != "all":
        wanted = args.select.split(",")
        cases = [c for c in cases if c["case_id"] in wanted]
    labels = json.loads(Path(args.labels).read_text(encoding="utf-8"))["labels"] if Path(args.labels).exists() else {}
    repository = SnapshotRepository()
    if args.mode == "live":
        from ..llm.provider import OpenAIProvider
        if not args.record or args.max_calls <= 0:
            raise SystemExit("live mode needs --record and a positive --max-calls")
        budget = CallBudget(args.max_calls)
        provider = RecordingProvider(OpenAIProvider(), args.record, budget, label=args.run_label,
                                     timeout=args.provider_timeout)
    else:
        budget = None
        model = os.getenv("PLANNING_LLM_MODEL", "replay")
        provider = ReplayProvider(args.recordings, model, allow_loose=args.allow_loose)
    results = []
    for case in cases:
        if budget is not None and budget.used >= budget.limit:
            results.append({"case_id": case["case_id"], "skipped": "EVAL_BUDGET_EXHAUSTED"})
            continue
        if args.mode == "live" and args.stop_after_failures and provider.consecutive_failures >= args.stop_after_failures:
            results.append({"case_id": case["case_id"], "skipped": "PROVIDER_FAILURE_GUARD"})
            continue
        if args.mode == "live":
            provider.label = case["case_id"]
        result = run_case(case, provider, repository, seconds=args.request_seconds)
        results.append(result)
        print(json.dumps({"case": case["case_id"], "status": (result["output"] or {}).get("plan_status"),
                          "calls": result["usage"].get("llm_calls"), "elapsed": result["elapsed_sec"],
                          "start": result["cooking"]["accepted"]}, ensure_ascii=False), flush=True)
    executed = [r for r in results if "output" in r]
    rows = summarize(executed, labels)
    report = {"schema": "planning-eval-run/v1", "mode": args.mode, "run_label": args.run_label,
              "code_sha": code_sha(), "model": provider.model,
              "prompt_version": __import__("agent.planning.llm.provider", fromlist=["x"]).PROMPT_VERSION,
              "safety_rules_version": __import__("agent.planning.autogen", fromlist=["x"]).SAFETY["version"],
              "labels_human_reviewed": json.loads(Path(args.labels).read_text(encoding="utf-8")).get("human_reviewed")
              if Path(args.labels).exists() else None,
              "paid_calls": budget.used if budget else 0,
              "replay_events": getattr(provider, "events", None),
              "skipped": [r for r in results if "skipped" in r],
              "aggregate": aggregate(rows), "rows": rows, "results": executed}
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    write_csv(rows, out.with_suffix(".csv"))
    print(json.dumps(report["aggregate"], ensure_ascii=False))


if __name__ == "__main__":
    main()

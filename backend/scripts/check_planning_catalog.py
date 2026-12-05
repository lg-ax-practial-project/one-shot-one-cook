"""Read-only Planning smoke check. Prints public recipe facts, never connection values."""
import hashlib
import json
from pathlib import Path
import sys

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from dotenv import load_dotenv
from agent.planning import run_planning
from agent.planning.repository import CatalogUnavailable, LiveRecipeRepository, read_planning_catalog


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    env_path = BACKEND / ".env"
    before = hashlib.sha256(env_path.read_bytes()).hexdigest() if env_path.exists() else None
    load_dotenv(env_path, override=False)
    repository = LiveRecipeRepository()
    try:
        with read_planning_catalog() as conn:
            readonly = conn.execute("SHOW transaction_read_only").fetchone()["transaction_read_only"]
        demos = repository.find_demo_recipes()
        results = []
        for recipe in demos:
            plan, trace = run_planning({"recipe_ids": [recipe["recipe_id"]], "servings": 2,
                                        "preferences": {}, "appliance_ids": []}, repository=repository)
            results.append({"recipe": recipe, "plan_status": plan.plan_status,
                            "execution_ready": plan.execution_ready, "issue_codes": [i.code for i in plan.validation_issues],
                            "nodes": [event["node"] for event in trace]})
        print(json.dumps({"catalog_query": "success", "transaction_read_only": readonly,
                          "demo_matches": results}, ensure_ascii=False, default=str, indent=2))
        pairs = [
            [r["recipe_id"] for r in demos if "카레" in r["title"]],
            [r["recipe_id"] for r in demos if any(k in r["title"] for k in ["가라아게", "카라아게"])]
        ]
        print(json.dumps({"curry_ids": pairs[0], "karaage_ids": pairs[1],
                          "backend_fixture_ids_present": {rid: repository.get_original(rid) is not None
                                                          for rid in ["rcp_curry_v1", "rcp_karaage_v1"]}}, ensure_ascii=False))
    except CatalogUnavailable:
        print(json.dumps({"catalog_query": "unavailable", "data_mode": "live", "fixture_fallback": False}))
        return 1
    finally:
        after = hashlib.sha256(env_path.read_bytes()).hexdigest() if env_path.exists() else None
        print(json.dumps({"env_file_unchanged": before == after}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

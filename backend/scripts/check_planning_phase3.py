"""Small explicitly authorized public-catalog/API samples; never bulk-analyzes the DB."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
from dotenv import load_dotenv
from agent.planning import run_planning
from agent.planning.appliances import CatalogSelectionProvider
from agent.planning.enrichment import live_runtime
from agent.planning.llm.recipe_parser import structure_recipes
from agent.planning.repository import ApplianceRepository, LiveRecipeRepository, read_planning_catalog
from agent.planning.runtime import ExternalFailure


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=["recipes", "evidence", "graph"])
    parser.add_argument("--model")
    args = parser.parse_args()
    env_file = BACKEND / ".env"
    before = hashlib.sha256(env_file.read_bytes()).hexdigest()
    load_dotenv(env_file, override=False)
    if args.model:
        os.environ["PLANNING_LLM_MODEL"] = args.model
    destination = BACKEND / ".local" / ("planning-phase3-" + args.stage + ".json")
    repository, catalog = LiveRecipeRepository(), ApplianceRepository()
    records = []
    if args.stage == "recipes":
        with read_planning_catalog() as conn:
            ovens = conn.execute("SELECT recipe_id FROM oneshot.recipes WHERE steps::text LIKE %s ORDER BY recipe_id LIMIT 2", ("%오븐%",)).fetchall()
            qualitative = conn.execute("SELECT recipe_id FROM oneshot.recipes WHERE ingredients::text LIKE %s ORDER BY recipe_id LIMIT 1", ("%적당량%",)).fetchall()
        ids = list(dict.fromkeys(["MF-8-v1", *(row["recipe_id"] for row in ovens), *(row["recipe_id"] for row in qualitative), "FS-1065-v1", "FS-3270-v1"]))[:5]
        for rid in ids:
            raw = repository.get_original(rid)
            runtime = live_runtime()
            try:
                normalized, analysis = structure_recipes([raw], runtime, 2)
                record = {"recipe_id": rid, "schema_valid": True, "usable_unverified": bool(normalized), "analysis": analysis}
            except ExternalFailure as exc:
                record = {"recipe_id": rid, "schema_valid": False, "error": exc.code}
                if runtime.cache.get("schema_failure_payload"):
                    (BACKEND / ".local" / ("schema-failure-" + rid + ".json")).write_text(json.dumps(runtime.cache["schema_failure_payload"], ensure_ascii=False, default=str), encoding="utf-8")
            record["api_usage"] = runtime.stats()
            records.append(record)
            destination.write_text(json.dumps(records, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
            print(json.dumps({k:v for k,v in record.items() if k != "analysis"}, ensure_ascii=False), flush=True)
    elif args.stage == "evidence":
        from agent.planning.evidence.search import retrieve_documents
        from agent.planning.evidence.extractor import extract_guidance
        from agent.planning.evidence.validator import validate_evidence
        from agent.planning.appliance.normalize import normalize_appliance
        for code in ["MLJ28ERN", "MW22CAI", "BEF3ABWLE"]:
            runtime, raw = live_runtime(), catalog.get_model(code)
            events, documents = [], []
            try:
                documents, events = retrieve_documents([raw], runtime, ["SETTING_INTERVAL_MISSING"])
                relevant = any(code in document["body"].upper() and any(word in document["body"] for word in ["간격", "단위", "출력", "온도"]) for document in documents)
                if not relevant:
                    extra, fallback = retrieve_documents([raw], runtime, ["SETTING_INTERVAL_MISSING"], fallback=True)
                    documents += extra
                    events += fallback
                extraction = extract_guidance(documents, runtime, [{"model_code": code}]) if documents else None
                findings, supplements = validate_evidence(extraction, documents, [normalize_appliance(raw)]) if extraction else ([], [])
                record = {"model_code": code, "events": events, "document_urls": [doc["url"] for doc in documents],
                          "body_count": len(documents), "evidence": findings, "spec_supplements": supplements,
                          "final_setting": None, "status": "LIMITED"}
            except ExternalFailure as exc:
                record = {"model_code": code, "error": exc.code, "events": events, "body_count": len(documents), "final_setting": None}
            record["api_usage"] = runtime.stats()
            records.append(record)
            destination.write_text(json.dumps(records, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
            print(json.dumps({k:v for k,v in record.items() if k not in {"evidence", "spec_supplements"}}, ensure_ascii=False), flush=True)
    else:
        for rid, code in [("MF-8-v1", "MW22CAI"), ("FS-3270-v1", "MLJ28ERN"), ("FS-1065-v1", "BEF3ABWLE")]:
            runtime = live_runtime()
            plan, trace = run_planning({"recipe_ids":[rid], "servings":2, "preferences":{}, "appliance_ids":["catalog:"+code]},
                                      appliance_provider=CatalogSelectionProvider(), runtime=runtime)
            record = {"input":{"recipe_ids":[rid],"servings":2,"preferences":{},"appliance_ids":["catalog:"+code]},
                      "plan":plan.model_dump(mode="json"),"trace":trace}
            records.append(record)
            destination.write_text(json.dumps(records, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
            print(json.dumps({"recipe_id":rid,"model_code":code,"status":plan.plan_status,"nodes":[item["node"] for item in trace],"api_usage":plan.api_usage},ensure_ascii=False),flush=True)
    print(json.dumps({"env_file_unchanged":before==hashlib.sha256(env_file.read_bytes()).hexdigest()}))


if __name__ == "__main__":
    main()

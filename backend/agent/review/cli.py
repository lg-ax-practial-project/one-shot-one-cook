"""Generate review-only packages from a local read-only DB/document collection."""
import argparse
import json
from pathlib import Path
import re

from dotenv import load_dotenv

from agent.planning.enrichment import live_runtime
from agent.planning.runtime import BudgetLimits, ExternalFailure
from .candidates import collect_candidate


def main():
    backend = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle', required=True, type=Path)
    args = parser.parse_args()
    source = args.bundle.resolve()
    if not source.is_relative_to(backend / '.local'):
        parser.error('bundle must be under backend/.local')
    load_dotenv(backend / '.env', override=False)
    rows = json.loads(source.read_text(encoding='utf-8'))
    if not isinstance(rows, list) or not 1 <= len(rows) <= 5:
        parser.error('one to five recipes required')
    for row in rows:
        rid = row['original']['recipe_id']
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', rid):
            parser.error('invalid recipe ID')
        path = backend / 'agent/data/review_candidates' / ('official-review-' + rid + '.json')
        if path.exists():
            print(json.dumps({'recipe_id':rid,'status':'EXISTS_NO_OVERWRITE'}));continue
        runtime = live_runtime(BudgetLimits(search_calls=0, extract_calls=0, llm_calls=3))
        try:
            result = collect_candidate(row['original'], row['documents'][:3], runtime, appliance=row.get('appliance',False))
            with path.open('x', encoding='utf-8') as file:
                json.dump(result, file, ensure_ascii=False, indent=2)
            print(json.dumps({'recipe_id':rid,'status':'CANDIDATE','plan_status':result['planning_validation']['plan_status'],
                'new_facts':len(result['new_supplement_facts']),'checkpoints':len(result['vision_checkpoint_candidates']),
                'api_counts':runtime.stats()},ensure_ascii=False),flush=True)
        except ExternalFailure as exc:
            record={'recipe_id':rid,'error':exc.code,'api_usage':runtime.stats()}
            with (backend / '.local' / ('review-error-'+rid+'.json')).open('w',encoding='utf-8') as file:
                json.dump(record,file,ensure_ascii=False,indent=2)
            print(json.dumps(record,ensure_ascii=False),flush=True)


if __name__ == '__main__':
    main()

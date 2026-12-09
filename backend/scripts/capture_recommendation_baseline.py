"""Capture pre-change service outputs; historical cases are NOT independent gold."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists() or not args.output.resolve().is_relative_to(ROOT / '.local'):
        parser.error('Use a new file under backend/.local')
    from playground.bootstrap import prepare_playground
    prepare_playground(ROOT)
    from agent.entrypoints import run_menu_recognition_detailed
    from agent.planning.repository import read_planning_catalog
    from app.repositories import catalog
    from app.schemas.contracts import Ingredients
    from app.services import menu
    expected = json.loads((ROOT.parent / 'docs/evidence/recognition/search-quality-expectations.json').read_text(encoding='utf-8'))
    cases = [{'kind': 'TEXT', 'text': r['text']} for r in expected['menu_cases'] + expected['heldout_menus']]
    cases += [{'kind': 'TEXT', 'text': q} for q in expected['unknown_menus']]
    cases += [{'kind': 'INGREDIENTS', 'ingredients': [{'name': n} for n in r['ingredients']]}
              for r in expected['ingredient_cases']]
    result = {'code_sha': subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip(),
              'kind': 'historical-case-replay-not-independent-evaluation',
              'metrics': 'NOT_MEASURED: independent human recommendation labels pending',
              'http_validation': False, 'cases': [], 'counts': {}, 'database_writes': 0}
    snapshot = ROOT / '.local/recommendation-v4-review/catalog-snapshot.json'
    result['db_snapshot_sha256'] = hashlib.sha256(snapshot.read_bytes()).hexdigest()
    policy = ROOT / 'agent/recommendation/name_policy.json'
    if not policy.exists():
        policy = ROOT / 'agent/recognition/search_policy.json'
    result['policy_sha256'] = hashlib.sha256(policy.read_bytes()).hexdigest()
    with patch.object(catalog, 'read_catalog', read_planning_catalog):
        for index, request in enumerate(cases):
            record = {'case_id': f'historical-{index + 1:02}', 'input': request}
            for path in ['graph', 'catalog', 'legacy_seed']:
                start = time.perf_counter()
                try:
                    if path == 'graph':
                        response = run_menu_recognition_detailed(request)
                        record[path] = response
                        for key in ['vision_calls', 'llm_calls', 'embedding_calls', 'input_tokens', 'output_tokens']:
                            result['counts'][key] = result['counts'].get(key, 0) + response['statistics'].get(key, 0)
                    elif path == 'catalog':
                        names = [i['name'] for i in request.get('ingredients', [])]
                        rows = catalog.recommend_recipes(names) if names else catalog.recipes(request['text'])
                        record[path] = {'recipe_ids': [r['recipe_id'] for r in rows],
                                        'operation': 'recommendation' if names else 'title_listing'}
                    elif request['kind'] == 'INGREDIENTS':
                        record[path] = menu.recommendations(Ingredients(ingredients=[i['name'] for i in request['ingredients']]))
                    else:
                        record[path] = {'status': 'UNSUPPORTED_INPUT'}
                except Exception as exc:
                    record[path] = {'status': 'FAILED', 'code': getattr(exc, 'code', type(exc).__name__)}
                record[path]['measured_elapsed_sec'] = round(time.perf_counter() - start, 6)
            result['cases'].append(record)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding='utf-8')
    print(json.dumps({'cases': len(result['cases']), 'counts': result['counts'],
                      'failures': sum(r[p].get('status') == 'FAILED' for r in result['cases'] for p in ['graph','catalog','legacy_seed'])}))


if __name__ == '__main__':
    main()

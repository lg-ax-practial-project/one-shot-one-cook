"""Run the independent recommendation evaluation set through the Recognition Graph (single entry point).

Read-only. Group flags are explicit and recorded. Cases whose input does not exist (image/URL placeholders)
are INPUT_NOT_AVAILABLE, never dropped. Errors and empty results stay in the denominators.
Recipes/labels/popularity for the current code come from the local catalog copy (--local-db); vector search
and the baseline (--code-root of an exported older commit) read the shared catalog read-only.
"""
import argparse
from contextlib import contextmanager
import json
import os
import re
from pathlib import Path
import statistics
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
ACTIONS = ['CANDIDATES', 'WAIT_INPUT', 'OUT_OF_SCOPE', 'NO_MATCH', 'RETAKE', 'REVIEW_REQUIRED']


def prepare_environment(group):
    import dotenv
    dotenv.load_dotenv(ROOT / '.env', override=False)
    if not os.getenv('DEMO_TOKEN_01') or os.getenv('DEMO_TOKEN_01') == os.getenv('DEMO_TOKEN_02'):
        os.environ.update(DEMO_TOKEN_01='eval-token-01', DEMO_TOKEN_02='eval-token-02')  # process-local only
    os.environ.setdefault('APP_ENV', 'local')
    for key in ('PLANNING_LLM_MODEL', 'RECOGNITION_LLM_MODEL'):
        value = os.getenv(key, '').strip()
        if ' ' in value:
            os.environ[key] = value.lower().replace(' ', '-')
    # v3 TASK 0: DB_* (with DB_SSLMODE) when DATABASE_URL is empty.
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from app.core.db_settings import fill_database_url
    if fill_database_url() is None:
        raise RuntimeError('READ_ONLY_CATALOG_CONFIGURATION_REQUIRED')
    os.environ.update(RECOMMEND_ROLE_MODE=group['role_mode'], RECOGNITION_LLM_REVIEW_MODE=group['llm_review'],
                      RECOGNITION_POPULARITY_ENABLED='true' if group['popularity'] else 'false')


def repository_factory(local_db):
    from agent.recognition.retrieval import CatalogRepository
    if not local_db:
        return CatalogRepository
    import psycopg
    from psycopg.rows import dict_row

    @contextmanager
    def local():
        with psycopg.connect(local_db, row_factory=dict_row) as conn:
            yield conn

    class LocalCatalog(CatalogRepository):
        def recommendation_data(self, request, runtime):
            shared, self.connection_factory = self.connection_factory, local
            self._shared = shared
            try:
                return super().recommendation_data(request, runtime)
            finally:
                self.connection_factory = shared

        def vector_search(self, query, runtime, limit=3):
            current, self.connection_factory = self.connection_factory, getattr(self, '_shared', self.connection_factory)
            try:
                return super().vector_search(query, runtime, limit)
            finally:
                self.connection_factory = current
    return LocalCatalog


def query_for(case, baseline):
    kind = case['input_kind']
    if kind in {'IMAGE', 'URL'}:
        return None
    if kind == 'TEXT':
        return {'kind': 'TEXT', 'text': case['input']['text']}
    names = case['confirmed_ingredients'] or case['input']['ingredients']
    if baseline:
        return {'kind': 'INGREDIENTS', 'ingredients': [{'name': n} for n in names]}
    hard = dict(case.get('explicit_constraints') or {})
    body = {'intent': 'RECOMMEND', 'confirmed_ingredients': names, 'selection_mode': case['selection_mode'],
            'main_ingredients': case['selected_main_ingredients'] if case['selection_mode'] == 'MAIN_SELECTED' else [],
            'hard_constraints': hard, 'preferences': case.get('preferences') or {}}
    return {'kind': 'RECOMMEND', 'recommendation': body}


def normalize_output(output):
    """(action, rows) where rows carry recipe_id plus whatever detail the path exposes."""
    if output.get('schema_version') == 'recommendation/v1':
        return output['status'], [dict(r) for r in output.get('ranked_candidates', [])], output
    details = (output.get('statistics') or {}).get('recommendation_details') or {}
    rows = [{**c, **details.get(c['recipe_id'], {})} for c in output.get('candidates', [])]
    issues = output.get('issues') or []
    status = output.get('status')
    if status == 'CANDIDATES':
        action = 'CANDIDATES'
    elif 'UNRELATED_INPUT' in issues:
        action = 'OUT_OF_SCOPE'
    elif {'RECOMMENDATION_DETAILS_REQUIRED', 'NON_SEASONING_INGREDIENT_REQUIRED'} & set(issues):
        action = 'WAIT_INPUT'
    elif 'UNRELATED_OR_UNCLEAR_INPUT' in issues:
        action = 'UNCLEAR'
    elif status == 'NO_MATCH':
        action = 'NO_MATCH'
    else:
        action = 'REVIEW_REQUIRED'
    return action, rows, output


def run(cases, group, *, baseline, local_db, recipes_by_id, check_recipe):
    from agent.entrypoints import run_menu_recognition_detailed
    if group.get('main_rule'):
        from agent.recommendation import engine
        engine.POLICY['main_selected_rule'] = group['main_rule']
    repository = repository_factory(local_db)()
    results = []
    for case in cases:
        query = query_for(case, baseline)
        row = {'case_id': case['case_id'], 'group': group['name'], 'input_kind': case['input_kind'],
               'expected_action': case['expected_action']}
        if query is None:
            results.append({**row, 'actual_action': 'INPUT_NOT_AVAILABLE', 'top': [], 'latency_sec': None})
            continue
        started = time.perf_counter()
        try:
            output = run_menu_recognition_detailed(query, repository=repository)
            action, rows, raw = normalize_output(output)
            error = None
        except Exception as exc:  # recorded, never dropped
            action, rows, raw, error = 'ERROR', [], {}, f'{type(exc).__name__}:{str(exc)[:200]}'
        latency = time.perf_counter() - started
        stats = raw.get('statistics') or {}
        top = []
        for r in rows[:5]:
            recipe = recipes_by_id.get(r['recipe_id'], {})
            constraint = check_recipe(recipe, {'hard_constraints': case.get('explicit_constraints') or {},
                                               'preferences': case.get('preferences') or {}}) if recipe else None
            top.append({'recipe_id': r['recipe_id'], 'menu_name': r.get('menu_name') or recipe.get('title'),
                        'status': r.get('recommendation_status'), 'fit_tier': r.get('fit_tier'),
                        'fit_score': r.get('fit_score'), 'role_basis': r.get('role_basis'),
                        'matched': r.get('matched_ingredients'), 'missing': r.get('missing_ingredients'),
                        'missing_core_count': r.get('missing_core_count'), 'popularity_status': r.get('popularity_status'),
                        'popularity_score': r.get('popularity_score'), 'llm_review_status': r.get('llm_review_status'),
                        'constraint_check': r.get('constraint_check'),
                        'independent_constraint_hits': constraint['confirmed'] if constraint else None})
        pool = [{'recipe_id': r['recipe_id'], 'fit_score': r.get('fit_score'), 'fit_tier': r.get('fit_tier'),
                 'popularity_score': r.get('popularity_score'), 'popularity_status': r.get('popularity_status'),
                 'role_basis': r.get('role_basis'), 'constraint_check': bool(r.get('constraint_check'))} for r in rows[:30]]
        results.append({**row, 'actual_action': action, 'error': error, 'top': top, 'pool': pool, 'latency_sec': round(latency, 3),
                        'issues': raw.get('issues', []),
                        'review_count': len(raw.get('review_candidates', []) or []),
                        'allergy_check_count': len(raw.get('allergy_check_candidates', []) or []),
                        'llm_calls': stats.get('llm_calls', 0), 'embedding_calls': stats.get('embedding_calls', 0),
                        'input_tokens': stats.get('input_tokens', 0), 'output_tokens': stats.get('output_tokens', 0)})
    return results


SCORING_BASIS = 'RECIPE_FAMILY: recipe_id compared without its -vN version suffix (expected answers unchanged)'


def family(recipe_id):
    return re.sub(r'-v\d+$', '', recipe_id or '')


def ratio(num, den):
    return {'value': round(num / den, 4) if den else None, 'num': num, 'den': den}


def metrics(results, cases):
    by_case = {c['case_id']: c for c in cases}
    measured = [r for r in results if r['actual_action'] != 'INPUT_NOT_AVAILABLE']
    cand = [r for r in measured if r['expected_action'] == 'CANDIDATES']
    # v3 TASK 11.3: the expected answers name v1 IDs, while the catalog now serves the same recipe family as v2/v3
    # (v1 retired). Exact ID comparison scored every answer wrong (0/22). The answers are unchanged; IDs are compared
    # by recipe family (the -vN version suffix is ignored), for acceptable and forbidden alike.
    def acceptable(r):
        return {family(x) for x in by_case[r['case_id']]['acceptable_recipe_ids']}
    def forbidden(r):
        return {family(x) for x in by_case[r['case_id']]['forbidden_recipe_ids']}
    def ids(r, n):
        return [family(t['recipe_id']) for t in r['top'][:n]]
    top1 = sum(bool(ids(r, 1)) and ids(r, 1)[0] in acceptable(r) for r in cand)
    top3_any = sum(bool(set(ids(r, 3)) & acceptable(r)) for r in cand)
    top3_all = sum(len(ids(r, 3)) == 3 and set(ids(r, 3)) <= acceptable(r) for r in cand)
    top5_hits = sum(len(set(ids(r, 5)) & acceptable(r)) for r in cand)
    top5_den = sum(len(ids(r, 5)) for r in cand)
    def violation(r):
        return bool(set(ids(r, 5)) & forbidden(r)) or any(t.get('independent_constraint_hits') for t in r['top'])
    violations = sum(violation(r) for r in measured)
    outside = [(r['case_id'], t['recipe_id']) for r in cand for t in r['top'] if family(t['recipe_id']) not in acceptable(r) | forbidden(r)]
    branch = sum(r['actual_action'] == r['expected_action'] for r in measured)
    success = sum(r['actual_action'] == 'CANDIDATES' and bool(ids(r, 1)) and ids(r, 1)[0] in acceptable(r) and not violation(r)
                  for r in cand)
    empty = sum(r['actual_action'] != 'CANDIDATES' for r in cand)
    ingredient = [r for r in cand if r['input_kind'] == 'INGREDIENTS' and r['top']]
    def use(r):
        names = by_case[r['case_id']]['confirmed_ingredients']
        return len(r['top'][0].get('matched') or []) / len(names) if names else 0
    latency = sorted(r['latency_sec'] for r in measured if r['latency_sec'] is not None)
    combo = [r for r in measured if r['case_id'].endswith(('-02', '-22'))]
    pop_rows = [t for r in cand for t in r['top']]
    missing_core = [r['top'][0]['missing_core_count'] for r in ingredient if r['top'][0].get('missing_core_count') is not None]
    return {
        'scoring_basis': SCORING_BASIS,
        'cases_total': len(results), 'input_not_available': len(results) - len(measured), 'measured_cases': len(measured),
        'candidate_cases': len(cand),
        'top1_accuracy': ratio(top1, len(cand)), 'top3_any_hit': ratio(top3_any, len(cand)),
        'top3_all_acceptable': ratio(top3_all, len(cand)), 'top5_acceptable_ratio': ratio(top5_hits, top5_den),
        'hard_violation_cases': ratio(violations, len(measured)),
        'irrelevant': {'value': 'NOT_MEASURED', 'reason': 'outside-list candidates need blind human review',
                       'outside_list_candidates': len(outside)},
        'branch_accuracy': ratio(branch, len(measured)), 'normal_success': ratio(success, len(cand)),
        'empty_or_hold': ratio(empty, len(cand)),
        'ingredient_use_top1_mean': round(statistics.mean(use(r) for r in ingredient), 4) if ingredient else None,
        'ingredient_use_den': len(ingredient),
        'missing_core_top1_mean': round(statistics.mean(missing_core), 4) if missing_core else 'NOT_MEASURED',
        'latency_mean_sec': round(statistics.mean(latency), 3) if latency else None,
        'latency_p95_sec': latency[max(0, int(round(.95 * len(latency))) - 1)] if latency else None,
        'llm_calls': sum(r.get('llm_calls', 0) for r in measured),
        'embedding_calls': sum(r.get('embedding_calls', 0) for r in measured),
        'tokens': {'input': sum(r.get('input_tokens', 0) for r in measured), 'output': sum(r.get('output_tokens', 0) for r in measured)},
        'combination_fulfillment': {'value': 0 if combo else None, 'den': len(combo),
                                    'note': 'multi-dish combination is not supported; per-dish fit is counted in top-k only (D5)'},
        'popularity_coverage_top5': ratio(sum(t.get('popularity_status') == 'MEASURED' for t in pop_rows), len(pop_rows)),
        'errors': sum(r['actual_action'] == 'ERROR' for r in measured),
        'outside_list': outside,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cases', type=Path, required=True)
    parser.add_argument('--recipes', type=Path, required=True, help='catalog snapshot json (for independent checks)')
    parser.add_argument('--group', required=True)
    parser.add_argument('--role-mode', default='HEURISTIC', choices=['HEURISTIC', 'STRICT'])
    parser.add_argument('--popularity', action='store_true')
    parser.add_argument('--llm-review', default='OFF', choices=['OFF', 'CONDITIONAL', 'ALWAYS'])
    parser.add_argument('--main-rule', choices=['ANY_MAIN', 'ALL_MAIN'])
    parser.add_argument('--code-root', type=Path, default=ROOT, help='backend dir of the code under test')
    parser.add_argument('--baseline', action='store_true', help='pre-v4 API: ingredients go through kind INGREDIENTS')
    parser.add_argument('--local-db')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    group = {'name': args.group, 'role_mode': args.role_mode, 'popularity': args.popularity, 'llm_review': args.llm_review,
             'main_rule': args.main_rule}
    prepare_environment(group)
    # The independent constraint check always uses the current policy, also when an older tree is under test.
    sys.path.insert(0, str(ROOT))
    from agent.recommendation.constraints import check_recipe
    if args.code_root.resolve() != ROOT:
        for name in [m for m in sys.modules if m.split('.')[0] in {'agent', 'app', 'playground'}]:
            del sys.modules[name]
        sys.path.remove(str(ROOT))
        sys.path.insert(0, str(args.code_root.resolve()))
    cases = [json.loads(line) for line in args.cases.read_text(encoding='utf-8').splitlines() if line.strip()]
    recipes = {r['recipe_id']: r for r in json.loads(args.recipes.read_text(encoding='utf-8'))}
    results = run(cases, group, baseline=args.baseline, local_db=args.local_db, recipes_by_id=recipes, check_recipe=check_recipe)
    sha = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=args.code_root, capture_output=True, text=True).stdout.strip()
    marker = args.code_root.resolve().parent / 'SHA'
    if args.code_root.resolve() != ROOT and marker.exists():
        sha = 'export:' + marker.read_text(encoding='utf-8').strip()
    summary = {'group': group, 'code_root': str(args.code_root), 'code_sha': sha or 'EXPORTED_TREE',
               'models': {k: os.getenv(k) for k in ('RECOGNITION_LLM_MODEL', 'PLANNING_LLM_MODEL')},
               'local_db': bool(args.local_db), 'metrics': metrics(results, cases)}
    try:
        from agent.recommendation.engine import POLICY
        summary['policy_version'] = POLICY['version']; summary['main_selected_rule'] = POLICY.get('main_selected_rule')
    except Exception:
        summary['policy_version'] = 'BASELINE'
    args.output.with_suffix('.jsonl').write_text('\n'.join(json.dumps(r, ensure_ascii=False) for r in results) + '\n', encoding='utf-8')
    args.output.with_suffix('.json').write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps({k: v for k, v in summary['metrics'].items() if k != 'outside_list'}, ensure_ascii=False))


if __name__ == '__main__':
    main()

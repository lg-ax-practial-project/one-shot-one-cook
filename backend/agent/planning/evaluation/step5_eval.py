"""STEP 5 before/after evaluation for the representative recipes.

Run from backend/ (of any checkout, e.g. a detached worktree of the "before" SHA) with APP_ENV=test:
  python <this file> <label> <out.json> [--recordings FILE ...] [--exact-only]
  python <this file> <label> <out.json> --live 3 --record live.jsonl --budget-file budget.json --max-total 30 --env-file <backend/.env>

Replay: every user/servings/taste variant is computed from recorded LLM answers (no external API).
Live: N real Planning calls per recipe (user C, 2 servings), each recorded for exact replay. A shared
budget file caps paid requests across runs (failures and retries count). The env file is read only for
missing variables, never printed or written. The model must already be gpt-6.1-terra (D-014); it is
never changed here. Metrics come from the Agent output only (no Streamlit).
"""
import argparse, hashlib, json, os, subprocess, sys
from collections import Counter
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

sys.path.insert(0, '.')
from agent.planning.evaluation.recorder import CallBudget, RecordingProvider, ReplayProvider
from agent.planning.evaluation.runner import backend_limits
from agent.planning.evaluation.snapshot import SnapshotRepository
from agent.planning.graph import run_planning
from agent.planning.runtime import RequestRuntime
from agent.planning.schemas import DetailedPlanningOutput

DATA = Path('agent/planning/evaluation/data')
USERS = {'A': ['BEF3WBQT'], 'B': ['MLJ39KR'], 'C': ['BEF3WBQT', 'MLJ39KR'], 'D': []}
DEV = ['MF-8-v1', 'maff-chicken-karaage-v1']
REQUIRED_MODEL = "gpt-6.1-terra"
HYGIENE_WORDS = ('손 씻', '손을', '세척', '소독', '씻은 뒤')


def git(*a):
    return subprocess.run(['git', *a], capture_output=True, text=True).stdout.strip()


NEVER_LOADED = {'DATABASE_URL'}  # with every DB_* name: evaluation never connects to the shared DB


def load_env(path):
    """Fill only missing variables from KEY=VALUE lines. Values are never printed, logged or written."""
    names = []
    for line in Path(path).read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        key = key.strip().removeprefix('export ').strip()
        if key and key not in os.environ and key not in NEVER_LOADED and not key.startswith('DB_'):
            os.environ[key] = value.strip().strip('"').strip("'")
            names.append(key)
    return sorted(names)


class SharedBudget(CallBudget):
    """CallBudget whose count persists in a JSON file, so separate runs share one paid-request cap."""

    def __init__(self, limit, path):
        self.path = Path(path)
        data = json.loads(self.path.read_text(encoding='utf-8')) if self.path.exists() else {'used': 0, 'log': []}
        super().__init__(limit=limit, used=data['used'], log=data['log'])

    def take(self, purpose):
        super().take(purpose)
        self.path.write_text(json.dumps({'used': self.used, 'limit': self.limit, 'log': self.log}, ensure_ascii=False), encoding='utf-8')


def run_one(recipe, servings, user, preferences=None, base=None, recordings=None, exact_only=False, capacities=None, provider=None):
    request = {'recipe_ids': [recipe], 'servings': servings, 'preferences': {recipe: preferences} if preferences else {},
               'appliance_ids': ['catalog:' + m for m in USERS[user]], 'guide_mode': 'detailed', 'auto_generate': True}
    if base:
        request['base_servings'] = {recipe: base}
    from agent.planning.servings import ANALYSIS_CACHE
    ANALYSIS_CACHE.clear()  # every run asks its provider; no in-process reuse between variants
    provider = provider or ReplayProvider(recordings, os.getenv('PLANNING_LLM_MODEL', 'replay'), allow_loose=not exact_only)
    runtime = RequestRuntime(llm=provider, limits=backend_limits())
    plan, trace = run_planning(request, data_mode='live', repository=SnapshotRepository(), runtime=runtime, capacities=capacities)
    out = DetailedPlanningOutput(plan=plan, plan_status=plan.plan_status, task_drafts=[], execution_trace=trace).model_dump(mode='json')
    return request, out, Counter(e['match'] for e in getattr(provider, 'events', []))


def has_cycle(tasks):
    graph = {t['task_id']: t.get('depends_on') or [] for t in tasks}
    seen, stack = set(), set()
    def visit(n):
        if n in stack: return True
        if n in seen: return False
        seen.add(n); stack.add(n)
        bad = any(visit(d) for d in graph.get(n, []) if d in graph)
        stack.discard(n); return bad
    return any(visit(n) for n in graph)


def simulate(out):
    """Drive the Agent Cooking engine through the local test adapter (same context as the Backend) and report
    the maximum number of concurrently active tasks. Starts every startable task before completing one."""
    from app.services.agent_cooking import agent_plan, context_for
    from agent.cooking.validator import CookingContractError
    from playground.cooking_adapter import CookingTestAdapter
    if out['plan_status'] != 'READY':
        return {'started': False, 'code': 'NOT_READY'}
    plan = agent_plan(out); ctx = context_for(plan)
    gen = next((x for x in plan['plan'].get('recipe_analysis', []) if x.get('kind') == 'autogenerated-plan/v1'), {})
    # STEP 6 change request: Backend context_for should pass the user-confirmed in-recipe capacities too.
    ctx['capacities'] = {**ctx['capacities'], **((gen.get('in_recipe_parallel') or {}).get('confirmed_capacities') or {})}
    try:
        a = CookingTestAdapter({'session_id': 'e', 'plan_id': 'e', 'plan_version': 0, 'plan': plan, 'context': ctx}); a.start()
    except CookingContractError as e:
        return {'started': False, 'code': e.code}
    if a.state is None:  # older adapters record a rejected start instead of raising
        return {'started': False, 'code': 'START_REJECTED:' + str(((a.last_response or {}).get('event_result') or {}).get('code'))}
    max_active = 0; rejected = []; approved = set(); mock_commands = 0
    for _ in range(300):
        if a.state['session_status'] != 'cooking': break
        view = a.view(); max_active = max(max_active, len(view['current_actions']))
        # Registered appliance settings: the user approves (Mock only), the Mock transport reports settings_applied.
        pending = [p for p in view['pending_approvals'] if p['task_id'] not in approved]
        if pending:
            key = pending[0]['task_id']; approved.add(key)
            r = a.send('appliance_approved', key)
            if r['event_result']['status'] != 'ACCEPTED': rejected.append(r['event_result']['code']); break
            mock_commands += len(r.get('proposed_commands') or [])
            a.dispatch_mock_outbox(); command = (a.progress(key).get('appliance') or {}).get('command_id')
            a.send('appliance_status', key, trusted=True, command_id=command, appliance_status='settings_applied')
            continue
        manual = [x for x in view['current_actions'] if x.get('awaiting_manual_start')]
        if manual:
            r = a.send('appliance_started', manual[0]['task_id'], user_confirmed=True)
            if r['event_result']['status'] != 'ACCEPTED': rejected.append(r['event_result']['code']); break
            continue
        startable = [x['task_id'] for x in view['upcoming_steps'] if x['can_start']]
        if startable:
            r = a.send('task_started', startable[0])
            if r['event_result']['status'] != 'ACCEPTED': rejected.append(r['event_result']['code']); break
            continue
        cur = view['current_actions']
        if not cur: break
        row = cur[0]
        for c in row['pending_checks']:
            if c['check_type'] == 'OPTIONAL_VISION': continue
            extra = {'measurement': {'temperature_c': 75.0, 'held_sec': 60, 'method': 'FOOD_THERMOMETER'}} if c['code'] == 'CORE_MEASUREMENT_REQUIRED' else {}
            a.send('check_confirmed', row['task_id'], check_id=c['check_id'], user_confirmed=True, **extra)
        appliance = a.progress(row['task_id']).get('appliance') or {}
        if appliance.get('command_id'):  # the Mock appliance reports the end of its program
            a.send('appliance_status', row['task_id'], trusted=True, command_id=appliance['command_id'], appliance_status='finished')
        r = a.send('task_completed', row['task_id'], user_confirmed=True)
        if r['event_result']['status'] != 'ACCEPTED': rejected.append(r['event_result']['code']); break
    return {'started': True, 'finished': a.state['session_status'] == 'finished', 'max_active': max_active,
            'capacities': ctx['capacities'], 'rejected': rejected, 'mock_commands': mock_commands, 'approvals': len(approved)}


def metrics(recipe, user, out):
    plan = out['plan']
    gen = next((x for x in plan.get('recipe_analysis', []) if x.get('kind') == 'autogenerated-plan/v1'), {})
    tasks = plan['cooking_tasks']
    guidance = (gen.get('appliance_guidance') or {})
    used_models = {g.get('model_code') for g in (guidance.get('tasks') or {}).values() if g.get('model_code')}
    settings = plan.get('appliance_settings') or []
    setting_models = {str(s.get('model_code') or s.get('appliance_id')) for s in settings}
    hygiene = [t['instruction'][:40] for t in tasks if any(w in t['instruction'] for w in HYGIENE_WORDS)]
    deps = sum(len(t.get('depends_on') or []) for t in tasks)
    windows = (gen.get('in_recipe_parallel') or {}).get('windows', [])
    sim = simulate(out)
    return {
        'plan_status': out['plan_status'], 'start': ((gen.get('execution_assessment') or {}).get('start') or {}).get('agent'),
        'tasks': len(tasks), 'deps': deps, 'cycle': has_cycle(tasks),
        'hygiene_tasks': len(hygiene), 'hygiene_dup': len(hygiene) - len(set(hygiene)), 'hygiene': hygiene,
        'safety_tasks': [t['task_id'] for t in tasks if 'safety' in t['task_id'] or '익었는지' in t['instruction']],
        'unowned_appliance': sorted(m for m in used_models | {m for m in setting_models if m in {'BEF3WBQT', 'MLJ39KR'}} if m not in USERS[user]),
        'guided_tasks': len(guidance.get('tasks') or {}), 'appliance_settings': len(settings),
        'parallel_windows': [{'wait': w.get('wait_task_id'), 'applied': w.get('applied'), 'reason': w.get('not_applied_reason')} for w in windows],
        'multi_task_stages': sum(1 for s in plan.get('stages', []) if len(s['task_ids']) > 1),
        'cooking': sim,
        'ingredients': [(i['name'], i.get('display_text') or i.get('amount_text'), bool(i.get('calculable'))) for i in plan.get('ingredients', [])],
        'issues': [i['code'] for i in plan.get('validation_issues', [])],
        'notices': [n['code'] for n in gen.get('notices', [])],
    }


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('label'); ap.add_argument('out')
    ap.add_argument('--recordings', nargs='*', default=[str(DATA / 'recordings/final-20261211.jsonl')])
    ap.add_argument('--exact-only', action='store_true'); ap.add_argument('--recipes', nargs='*', default=DEV)
    ap.add_argument('--live', type=int, default=0, help='real Planning calls per recipe (user C, 2 servings)')
    ap.add_argument('--record'); ap.add_argument('--budget-file'); ap.add_argument('--max-total', type=int, default=30)
    ap.add_argument('--env-file'); ap.add_argument('--skip-matrix', action='store_true')
    a = ap.parse_args()
    rows, live_rows = [], []
    if a.env_file:
        print('env names loaded:', load_env(a.env_file))
    if a.live:
        from agent.planning.llm.provider import OpenAIProvider
        model = os.getenv('PLANNING_LLM_MODEL', '').strip()
        print('planning model:', model)
        if model != REQUIRED_MODEL:
            raise SystemExit('PLANNING_LLM_MODEL must be ' + REQUIRED_MODEL + ' (D-014); not calling. Found: ' + (model or '(empty)'))
        if not os.getenv('OPENAI_API_KEY'):
            raise SystemExit('OPENAI_API_KEY is not set; not calling.')
        if not (a.record and a.budget_file):
            raise SystemExit('live mode needs --record and --budget-file')
        budget = SharedBudget(a.max_total, a.budget_file)
        failures = 0
        for recipe in a.recipes:
            for run in range(a.live):
                if budget.used >= budget.limit or failures >= 2:
                    live_rows.append({'recipe': recipe, 'run': run, 'skipped': 'BUDGET' if failures < 2 else 'FAILURE_GUARD'})
                    continue
                provider = RecordingProvider(OpenAIProvider(), a.record, budget, label=a.label + ':' + recipe + ':' + str(run))
                before = budget.used
                try:
                    req, out, _ = run_one(recipe, 2, 'C', provider=provider)
                except Exception as exc:  # the provider already recorded the failed request
                    failures += 1
                    live_rows.append({'recipe': recipe, 'run': run, 'error': type(exc).__name__, 'calls': budget.used - before})
                    continue
                usage = out['plan'].get('api_usage') or {}
                failures = failures + 1 if not usage.get('llm_calls') else 0
                live_rows.append({'recipe': recipe, 'run': run, 'calls': budget.used - before, 'api_usage': usage,
                                  'metrics': metrics(recipe, 'C', out), 'output': out})
                print('live', recipe[:8], run, out['plan_status'], 'calls', budget.used - before, 'total', budget.used, flush=True)
        a.recordings = [a.record] + [r for r in a.recordings if r != a.record]
        a.exact_only = True
    if a.skip_matrix:
        a.recipes = []
    for recipe in a.recipes:
        for user in 'ABCD':
            for servings, base, pref, caps in [(2, None, None, None), (1, None, None, None), (4, None, None, None),
                                               (1, 'B', None, None), (2, 'B', None, None), (4, 'B', None, None),
                                               (2, None, {'spicy': 'low', 'salt': 'low'}, None), (2, None, None, {'tool:bowl': 3})]:
                if user != 'C' and (servings != 2 or base or pref or caps):
                    continue  # servings/taste variations only for user C (both appliances)
                b = None
                if base:
                    b = json.loads((DATA / 'recipes' / f'{recipe}.json').read_text(encoding='utf-8'))['recipe'].get('base_servings')
                req, out, matches = run_one(recipe, servings, user, pref, b, a.recordings, a.exact_only, caps)
                rows.append({'recipe': recipe, 'user': user, 'servings': servings, 'base_servings': b, 'preferences': pref, 'capacities': caps,
                             'replay': dict(matches), 'request': req, 'metrics': metrics(recipe, user, out), 'output': out})
    meta = {'label': a.label, 'sha': git('rev-parse', 'HEAD'), 'dirty': bool(git('status', '--porcelain', '--', 'agent', 'app')),
            'model': os.getenv('PLANNING_LLM_MODEL', 'replay'), 'recordings': a.recordings, 'exact_only': a.exact_only,
            'data_version': {p.name: hashlib.sha256(p.read_bytes()).hexdigest()[:12] for p in sorted((DATA / 'recipes').glob('*.json')) if p.stem in a.recipes},
            'mode': 'replay-exact' if a.exact_only else 'replay-loose',
            'external_calls': sum(r.get('calls', 0) for r in live_rows)}
    compact = {'meta': meta, 'live': [{k: v for k, v in r.items() if k != 'output'} for r in live_rows],
               'rows': [{k: v for k, v in r.items() if k != 'output'} for r in rows]}
    Path(a.out).with_suffix('.summary.json').write_text(json.dumps(compact, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    Path(a.out).write_text(json.dumps({'meta': meta, 'live': live_rows, 'rows': rows}, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    for r in rows:
        m = r['metrics']
        print(r['recipe'][:8], r['user'], r['servings'], r['base_servings'], bool(r['preferences']), r.get('capacities'), r['replay'], m['plan_status'], m['start'],
              'tasks', m['tasks'], 'hyg', m['hygiene_tasks'], 'dup', m['hygiene_dup'], 'cyc', m['cycle'], 'unowned', m['unowned_appliance'],
              'guided', m['guided_tasks'], 'settings', m['appliance_settings'], 'stages>1', m['multi_task_stages'],
              'cook', m['cooking'], 'win', m['parallel_windows'])


if __name__ == '__main__':
    main()

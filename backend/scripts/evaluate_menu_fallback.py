"""Live check of the Agent common path (menu-request/v1) with real DB reads, Tavily and LLM calls.

Usage (inside a backend container with the runtime environment):
    python scripts/evaluate_menu_fallback.py OUT.json [--plan] [--only T02,T03]

Read-only: no DB writes, no device commands. Each case is one real run; nothing is retried or repeated.
Dish-photo cases here inject the dish name (dish_observer) and are recorded as NAME_INJECTED, not Vision.
"""
import json
import sys
import time
from datetime import datetime, timezone

CASES = [
    {'id': 'T01', 'input': {'kind': 'TEXT', 'text': '카레라이스'}, 'expect': 'DB_MATCH'},
    {'id': 'T02', 'input': {'kind': 'TEXT', 'text': '완자전'}, 'expect': 'WEB_FALLBACK'},
    {'id': 'T03', 'input': {'kind': 'TEXT', 'text': '완자전 만드는 법 알려줘'}, 'expect': 'WEB_FALLBACK'},
    {'id': 'T05-1', 'input': {'kind': 'TEXT', 'text': '동그랑땡'}, 'expect': 'WEB_FALLBACK'},
    {'id': 'T05-2', 'input': {'kind': 'TEXT', 'text': '감바스'}, 'expect': 'WEB_FALLBACK'},
    {'id': 'T05-3', 'input': {'kind': 'TEXT', 'text': '마파두부'}, 'expect': 'WEB_FALLBACK'},
    {'id': 'T05-4', 'input': {'kind': 'TEXT', 'text': '에그인헬'}, 'expect': 'WEB_FALLBACK'},
    {'id': 'T06', 'input': {'kind': 'TEXT', 'text': '감자, 양파, 돼지고기'}, 'expect': 'NO_FALLBACK'},
    {'id': 'T17', 'input': {'kind': 'DISH_PHOTO', 'image_ref': 'name-injected'}, 'dish_name': '치킨 가라아게 카레',
     'expect': 'COMPONENT_DISHES'},
    {'id': 'T19', 'input': {'kind': 'TEXT', 'text': '완자전'}, 'allow_external': False, 'expect': 'WEB_FALLBACK'},
]


def plan_external(out):
    from agent.entrypoints import run_selected_menu_planning
    from agent.planning.appliances import CatalogSelectionProvider
    from agent.planning.enrichment import live_runtime
    from agent.planning.runtime import BudgetLimits
    from agent.recognition.menu_flow import planning_repository
    repository, rid = planning_repository(out)
    payload = {'recipe_ids': [rid], 'selected_recipes': [{'recipe_id': rid, 'recipe_version': 1}], 'servings': 2,
               'preferences': {rid: {'spicy': 'normal', 'salt': 'normal'}}, 'appliance_ids': [],
               'guide_mode': 'detailed', 'auto_generate': True, 'base_servings': {}}
    # Same budget as the Streamlit/Backend detailed planning.
    runtime = live_runtime(BudgetLimits(seconds=60, llm_calls=2, recipe_calls=2, evidence_calls=0, retries=0,
                                        search_calls=0, extract_calls=0, documents=0))
    started = time.perf_counter()
    try:
        output = run_selected_menu_planning(payload, capacities={}, appliance_provider=CatalogSelectionProvider(),
                                            runtime=runtime, repository=repository)
    except Exception as exc:  # noqa: BLE001 - recorded
        return {'error': getattr(exc, 'code', type(exc).__name__), 'elapsed_sec': round(time.perf_counter() - started, 2)}
    plan = output['plan']
    return {'plan_status': plan.get('plan_status'), 'execution_ready': plan.get('execution_ready'),
            'elapsed_sec': round(time.perf_counter() - started, 2), 'tasks': len(plan.get('cooking_tasks') or []),
            'missing_fields': plan.get('missing_fields'),
            'validation_issues': [{k: i.get(k) for k in ('code', 'severity', 'reason')} for i in plan.get('validation_issues') or []],
            'api_usage': {k: (plan.get('api_usage') or {}).get(k) for k in ('llm_calls', 'input_tokens', 'output_tokens')}}


def summarize(case, out, elapsed):
    recognition = out.get('recognition') or {}
    stats = recognition.get('statistics') or {}
    source = out.get('menu_source') or {}
    web = out.get('web_search') or {}
    planning = source.get('planning_source') or {}
    return {
        'id': case['id'], 'input': case['input'], 'dish_name_injected': case.get('dish_name'),
        'expected_decision': case['expect'], 'decision': out['decision'], 'decision_reason': out.get('decision_reason'),
        'menu': out.get('menu'), 'recognition_status': recognition.get('status'),
        'recognition_nodes': [t['node'] for t in recognition.get('execution_trace', [])],
        'recognition_calls': {k: stats.get(k) for k in ('llm_calls', 'vision_calls', 'embedding_calls', 'search_calls',
                                                        'extract_calls', 'input_tokens', 'output_tokens')},
        'db_candidates': [(c.get('recipe_id'), c.get('menu_name')) for c in recognition.get('candidates', [])],
        'web_triggered': web.get('triggered'), 'source_status': source.get('status'), 'source_origin': source.get('origin'),
        'source_issues': source.get('issues'), 'source_url': (planning.get('source') or {}).get('url'),
        'source_title': planning.get('title'), 'base_servings': str(planning.get('base_servings')) if planning else None,
        'ingredients': len(planning.get('ingredients') or []), 'steps': len(planning.get('steps') or []),
        'measured_ingredients': sum(1 for x in planning.get('ingredients') or [] if any(ch.isdigit() for ch in x.get('amount_text') or '')),
        'web_api_usage': source.get('api_usage'), 'failure_reasons': source.get('failure_reasons'),
        'candidates': [{k: c.get(k) for k in ('query', 'url', 'title', 'title_match', 'body_chars', 'result')}
                       for c in source.get('candidates') or []],
        'component_lookup': out.get('component_lookup'), 'trace': out.get('trace'), 'elapsed_sec': elapsed,
    }


def main():
    from agent.entrypoints import run_menu_request
    out_path = sys.argv[1]
    plan = '--plan' in sys.argv
    only = next((a.split(',') for a in sys.argv[sys.argv.index('--only') + 1:sys.argv.index('--only') + 2]), None) \
        if '--only' in sys.argv else None
    rows = []
    for case in CASES:
        if only and case['id'] not in only:
            continue
        observer = (lambda ref, name=case.get('dish_name'): {'status': 'identified', 'dish_name': name, 'retake': None}) \
            if case.get('dish_name') else None
        started = time.perf_counter()
        try:
            out = run_menu_request(case['input'], allow_external=case.get('allow_external', True), dish_observer=observer)
        except Exception as exc:  # noqa: BLE001 - recorded
            rows.append({'id': case['id'], 'error': getattr(exc, 'code', type(exc).__name__),
                         'elapsed_sec': round(time.perf_counter() - started, 2)})
            continue
        row = summarize(case, out, round(time.perf_counter() - started, 2))
        if plan and out['decision'] == 'WEB_FALLBACK' and (out.get('menu_source') or {}).get('status') == 'FOUND':
            row['planning'] = plan_external(out)
        rows.append(row)
        print(json.dumps({k: row.get(k) for k in ('id', 'decision', 'recognition_status', 'source_status', 'source_url',
                                                  'ingredients', 'steps', 'elapsed_sec')}, ensure_ascii=False), flush=True)
    with open(out_path, 'w', encoding='utf-8') as f:
        json.dump({'generated_at': datetime.now(timezone.utc).isoformat(timespec='seconds'), 'cases': rows}, f,
                  ensure_ascii=False, indent=1, default=str)


if __name__ == '__main__':
    main()

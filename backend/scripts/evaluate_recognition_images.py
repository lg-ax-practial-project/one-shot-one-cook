"""Image cases of the independent set through the same calls Streamlit uses (real Vision model).

Records the model, recognised/uncertain ingredients, retake guidance, the branch, latency and tokens.
Images are copied into a private development store; the originals are not changed. Each image is
analysed once per run (no retries beyond the existing runtime policy).
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scripts'))


class UsageClient:
    """httpx client that keeps the provider's reported token usage (the product runtime does not record it)."""
    def __init__(self):
        import httpx
        self.client, self.usage = httpx.Client(), []

    def post(self, *args, **kwargs):
        response = self.client.post(*args, **kwargs)
        try:
            usage = response.json().get('usage') or {}
            self.usage.append({'input_tokens': usage.get('input_tokens'), 'output_tokens': usage.get('output_tokens')})
        except ValueError:
            self.usage.append({'input_tokens': None, 'output_tokens': None})
        return response


def run_video(case_id, url, model, expected):
    from playground.video_adapter import shared_operation
    stages, started = [], time.perf_counter()
    row = {'case_id': case_id, 'input_origin': 'USER_PROVIDED_URL', 'url': url, 'video_model': model,
           'expected_action_original': expected}
    try:
        result = shared_operation(url, model)(lambda stage, counts=None: stages.append(stage))
    except Exception as exc:
        return {**row, 'actual_action': 'ERROR', 'error': getattr(exc, 'code', type(exc).__name__), 'stages': stages,
                'api_counts': getattr(exc, 'api_counts', None), 'latency_sec': round(time.perf_counter() - started, 3)}
    lookup = result.get('db_lookup') or {}
    return {**row, 'stages': stages, 'latency_sec': round(time.perf_counter() - started, 3),
            'identity': result.get('identity'), 'usage': result.get('usage'), 'api_counts': result.get('api_counts'),
            'youtube_api_counts': result.get('youtube_api_counts'),
            'db_lookup_status': lookup.get('status'), 'db_lookup_issues': lookup.get('issues'),
            'db_candidates': [{'recipe_id': c.get('recipe_id'), 'menu_name': c.get('menu_name') or c.get('title')}
                              for c in (lookup.get('candidates') or [])[:5]],
            'lookup_basis': lookup.get('lookup_basis'), 'requires_user_confirmation': lookup.get('requires_user_confirmation'),
            'components': [{'text': p['text'], 'status': p['status'], 'same_identity': [c.get('menu_name') for c in p['candidates']]}
                           for p in lookup.get('components', [])],
            'result_keys': sorted(result)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cases', type=Path, required=True)
    parser.add_argument('--image', action='append', default=[], help='case_id=path')
    parser.add_argument('--video', action='append', default=[], help='case_id=youtube url')
    parser.add_argument('--video-model', default='')
    parser.add_argument('--repeat', type=int, default=1, help='analyse each image this many times (same conditions)')
    parser.add_argument('--skip-recommend', action='store_true')
    parser.add_argument('--origin', default='SYNTHETIC', help='SYNTHETIC or USER_PHOTO')
    parser.add_argument('--local-db')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    from evaluate_recognition_cases import prepare_environment, repository_factory
    prepare_environment({'role_mode': os.getenv('RECOMMEND_ROLE_MODE', 'HEURISTIC'), 'llm_review': 'OFF', 'popularity': False})
    from agent.entrypoints import run_ingredient_recognition, run_menu_recognition_detailed
    from agent.recognition.images import DevelopmentImageStore
    from agent.recognition.vision import OpenAIVisionProvider
    from agent.recommendation.normalization import ingredient_key
    gold = {json.loads(l)['case_id']: json.loads(l) for l in args.cases.read_text(encoding='utf-8').splitlines() if l}
    store = DevelopmentImageStore(ROOT / '.local/recognition-images/eval')
    repository = repository_factory(args.local_db)()
    results = []
    for spec, attempt in [(spec, n) for spec in args.image for n in range(1, args.repeat + 1)]:
        case_id, path = spec.split('=', 1)
        raw = Path(path).read_bytes()
        provider = OpenAIVisionProvider(client=UsageClient())
        started = time.perf_counter()
        row = {'case_id': case_id, 'attempt': attempt, 'image_origin': args.origin, 'image_sha256': hashlib.sha256(raw).hexdigest(),
               'vision_model': provider.model, 'expected_action': gold[case_id]['expected_action']}
        try:
            detail = run_ingredient_recognition({'image_ref': store.save(raw)}, resolver=store, provider=provider, detailed=True)
        except Exception as exc:  # recorded, never dropped
            results.append({**row, 'actual_action': 'ERROR', 'error': f'{type(exc).__name__}:{str(exc)[:200]}',
                            'latency_sec': round(time.perf_counter() - started, 3)})
            continue
        result, analysis = detail['result'], detail['analysis']
        names = [i['name'] for i in result['ingredients']]
        keys = list(dict.fromkeys(ingredient_key(n) for n in names))
        status = result['status']
        # Same branch rules as the app: retake, or ask the user to choose a mode when 2+ ingredients are confirmed.
        action = ('RETAKE' if status == 'RETAKE_REQUIRED' else 'OUT_OF_SCOPE' if status == 'NOT_INGREDIENT'
                  else 'WAIT_INPUT' if len(keys) >= 2 else 'CANDIDATES')
        row.update(actual_action=action, vision_status=status, recognised=names, normalised_keys=keys,
                   uncertain=[u['name'] for u in result['uncertain_ingredients']], retake=result.get('retake'),
                   latency_sec=round(time.perf_counter() - started, 3), statistics=analysis.get('statistics'),
                   observation=(lambda o: o.model_dump(mode='json') if hasattr(o, 'model_dump') else o)(analysis.get('observation')),
                   vision_api_calls=analysis.get('actual_api_calls'), vision_elapsed_sec=analysis.get('elapsed_sec'))
        row['vision_tokens'] = provider.client.usage
        if keys and not args.skip_recommend:
            follow = {}
            modes = [('ALL_AVAILABLE', [])] + ([('MAIN_SELECTED', names[:1])] if len(names) >= 2 else [])
            for mode, mains in modes:
                t = time.perf_counter()
                out = run_menu_recognition_detailed({'kind': 'RECOMMEND', 'recommendation': {
                    'confirmed_ingredients': names, 'selection_mode': mode, 'main_ingredients': mains}}, repository=repository)
                follow[mode] = {'main_ingredients': mains, 'status': out['status'], 'latency_sec': round(time.perf_counter() - t, 3),
                                'top5': [{'recipe_id': r['recipe_id'], 'menu_name': r['menu_name'], 'status': r['recommendation_status'],
                                          'matched': r['matched_ingredients']} for r in out['ranked_candidates'][:5]]}
            row['recommendation_after_confirmation'] = follow
        results.append(row)
    for spec in args.video:
        case_id, url = spec.split('=', 1)
        results.append(run_video(case_id, url, args.video_model, gold[case_id]['expected_action']))
    args.output.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps([{k: r.get(k) for k in ('case_id', 'attempt', 'vision_model', 'vision_status', 'actual_action', 'expected_action',
                                              'recognised', 'uncertain', 'latency_sec', 'vision_tokens', 'identity', 'db_lookup_status', 'db_candidates', 'error')} for r in results], ensure_ascii=False))


if __name__ == '__main__':
    main()

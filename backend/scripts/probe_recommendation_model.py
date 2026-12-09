"""Minimal account/model probe. Never prints response bodies, keys or endpoints."""
import argparse
import json
import os
from pathlib import Path
import sys
import time

import httpx
from dotenv import load_dotenv


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', help='Explicit development-only override; never edits .env')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    load_dotenv(root / '.env', override=False)
    configured = os.getenv('PLANNING_LLM_MODEL', '').strip()
    model = args.model or configured
    report = {'configured_model': configured, 'requested_model': model,
              'explicit_override': bool(args.model), 'calls': [], 'automatic_fallback': False}
    key = os.getenv('OPENAI_API_KEY')
    if not key or not model:
        report['status'] = 'CONFIGURATION_MISSING'
    else:
        with httpx.Client(timeout=30) as client:
            def call(method, path, **kwargs):
                started = time.perf_counter()
                try:
                    response = client.request(method, 'https://api.openai.com/v1/' + path,
                                              headers={'Authorization': 'Bearer ' + key}, **kwargs)
                    try:
                        body = response.json()
                    except ValueError:
                        body = {}
                    record = {'operation': path, 'http_status': response.status_code,
                              'elapsed_sec': round(time.perf_counter() - started, 3)}
                    if response.is_error:
                        code = body.get('error', {}).get('code')
                        record['error_code'] = code if isinstance(code, str) and len(code) <= 80 else 'HTTP_ERROR'
                    record['usage'] = body.get('usage', {}) if not response.is_error else {}
                    report['calls'].append(record)
                    return response, body
                except httpx.HTTPError as exc:
                    report['calls'].append({'operation': path, 'error_code': type(exc).__name__})
                    return None, {}
            response, body = call('GET', 'models')
            ids = [item['id'] for item in body.get('data', [])]
            report['configured_model_listed'] = model in ids
            # Only model IDs are retained, never account/organization metadata.
            report['available_text_models'] = sorted(x for x in ids if x.startswith('gpt-'))
            if response is not None and not response.is_error:
                response, body = call('POST', 'chat/completions', json={
                    'model': model, 'messages': [{'role': 'user', 'content': 'Return {"ok":true}.'}],
                    'response_format': {'type': 'json_schema', 'json_schema': {
                        'name': 'connection_probe', 'strict': True, 'schema': {
                            'type': 'object', 'properties': {'ok': {'type': 'boolean'}},
                            'required': ['ok'], 'additionalProperties': False}}},
                    'max_completion_tokens': 128,
                })
                valid = False
                if response is not None and not response.is_error:
                    try:
                        valid = json.loads(body['choices'][0]['message']['content']) == {'ok': True}
                    except (KeyError, IndexError, ValueError, TypeError):
                        pass
                report['status'] = 'STRUCTURED_OK' if valid else 'MODEL_VALIDATION_FAILED'
            else:
                report['status'] = 'ACCOUNT_PROBE_FAILED'
    target = root / ('.local/recommendation-v4-model-probe-explicit.json' if args.model
                     else '.local/recommendation-v4-model-probe.json')
    target.parent.mkdir(exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report['status'] == 'STRUCTURED_OK' else 2


if __name__ == '__main__':
    sys.exit(main())

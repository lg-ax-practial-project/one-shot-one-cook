"""Validate and load recommendation data (ingredient roles, menu popularity).

Read-only by default: every subcommand validates against a catalog snapshot and prints a report.
``--apply`` writes in one transaction with UPSERT, never touching dishes/recipes originals.
A non-local database additionally requires ``--cp1-approved`` (shared DB changes need CP-1 approval).

  roles       LLM summary.json or converted human JSON -> oneshot.recipe_ingredient_roles
  popularity  template | collect | normalize | load   (Naver DataLab search trend, anchor-relative)
"""
import argparse
from datetime import date, datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import sys
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from agent.recommendation.labels import content_hash, validate_labels

SNAPSHOT = ROOT / '.local/recommendation-v4-review/catalog-snapshot.json'
POPULARITY_SOURCE = 'NAVER_DATALAB_SEARCH'
NORMALIZATION_VERSION = 'datalab-anchor-v1'
STATUSES = {'MEASURED', 'UNMEASURED', 'INSUFFICIENT_DATA', 'FAILED', 'STALE'}
DATALAB_URL = 'https://openapi.naver.com/v1/datalab/search'


def load_snapshot(path):
    rows = json.loads(Path(path).read_text(encoding='utf-8'))
    return {r['recipe_id']: r for r in rows}


# ---------------------------------------------------------------- roles

def role_rows(document, recipes, *, source):
    """Label documents -> DB rows. Every recipe result is validated all-or-nothing against its hash."""
    results = document.get('results') if 'results' in document else document.get('recipes')
    if not isinstance(results, list) or not results:
        raise ValueError('NO_LABEL_RESULTS')
    rows, seen = [], set()
    for result in results:
        recipe = recipes.get(result.get('recipe_id'))
        if recipe is None:
            raise ValueError('UNKNOWN_RECIPE:' + str(result.get('recipe_id')))
        if result['recipe_id'] in seen:
            raise ValueError('DUPLICATE_RECIPE:' + result['recipe_id'])
        seen.add(result['recipe_id'])
        validate_labels(recipe, result)
        version = result.get('label_version') or document.get('prompt_version') or document.get('schema_version')
        for item in result['ingredients']:
            rows.append({'recipe_id': recipe['recipe_id'], 'recipe_version': recipe['version'],
                         'ingredient_key': item['ingredient_key'], 'role': item['role'],
                         'is_required': item['is_required'], 'role_source': source,
                         # Human answers are verified only when an independent author is recorded.
                         'role_verified': source == 'MANUAL' and bool(document.get('independently_labeled')),
                         'label_version': str(version), 'recipe_content_hash': content_hash(recipe)})
    return rows


ROLE_UPSERT = """INSERT INTO oneshot.recipe_ingredient_roles
    (recipe_id,recipe_version,ingredient_key,role,is_required,role_source,role_verified,label_version,recipe_content_hash)
    VALUES (%(recipe_id)s,%(recipe_version)s,%(ingredient_key)s,%(role)s,%(is_required)s,%(role_source)s,
            %(role_verified)s,%(label_version)s,%(recipe_content_hash)s)
    ON CONFLICT (recipe_id,recipe_version,ingredient_key) DO UPDATE SET
      role=EXCLUDED.role,is_required=EXCLUDED.is_required,role_source=EXCLUDED.role_source,
      role_verified=EXCLUDED.role_verified,label_version=EXCLUDED.label_version,
      recipe_content_hash=EXCLUDED.recipe_content_hash,updated_at=now()
    WHERE NOT (oneshot.recipe_ingredient_roles.role_verified AND NOT EXCLUDED.role_verified)"""


# ---------------------------------------------------------------- popularity

def popularity_template(recipes):
    dishes = {}
    for recipe in recipes.values():
        dishes.setdefault(recipe['dish_id'], recipe['title'])
    return [{'menu_id': dish_id, 'menu_name': title, 'search_terms': [title]} for dish_id, title in sorted(dishes.items())]


def datalab_batches(terms, anchor, size=4):
    """DataLab compares at most 5 keyword groups per request: anchor + 4 menus, so ratios share a scale."""
    for start in range(0, len(terms), size):
        yield [{'groupName': anchor, 'keywords': [anchor]}] + [
            {'groupName': t['menu_id'], 'keywords': t['search_terms'][:20]} for t in terms[start:start + size]]


def collect(terms, *, anchor, start, end, region, transport, now=None):
    """Raw collection only; normalization is a separate, reproducible step."""
    batches = []
    for groups in datalab_batches(terms, anchor):
        body = {'startDate': start, 'endDate': end, 'timeUnit': 'month', 'keywordGroups': groups}
        batches.append({'request': body, 'response': transport(body),
                        'collected_at': (now or datetime.now(timezone.utc)).isoformat()})
    return {'schema_version': 'datalab-raw/v1', 'source': POPULARITY_SOURCE, 'anchor_keyword': anchor,
            'region': region, 'period_start': start, 'period_end': end, 'batches': batches}


def normalize(raw, terms):
    """Anchor-relative: ratio(menu)/ratio(anchor) in the same batch, then 0-100 against the cohort max.

    A menu without data, or a batch whose anchor is zero, is never given a measured score.
    """
    names = {t['menu_id']: t['search_terms'] for t in terms}
    rows, relative = [], {}
    for batch in raw['batches']:
        series = {r['title']: [p['ratio'] for p in r.get('data', [])] for r in batch['response'].get('results', [])}
        anchor = sum(series.get(raw['anchor_keyword'], []))
        for group in batch['request']['keywordGroups'][1:]:
            menu_id = group['groupName']
            total = sum(series.get(menu_id, []))
            entry = {'menu_id': menu_id, 'raw_ratio': total, 'collected_at': batch['collected_at'],
                     'raw_data': {'anchor_sum': anchor, 'menu_sum': total, 'points': series.get(menu_id, [])}}
            if anchor > 0 and series.get(menu_id):
                relative[menu_id] = total / anchor
            rows.append(entry)
    top = max(relative.values(), default=0)
    out = []
    for entry in rows:
        rel = relative.get(entry['menu_id'])
        measured = rel is not None and top > 0
        cohort = '|'.join([POPULARITY_SOURCE, raw['region'], raw['period_start'], raw['period_end'], NORMALIZATION_VERSION])
        out.append({'id': hashlib.sha256((cohort + '|' + entry['menu_id']).encode()).hexdigest()[:32],
                    'menu_id': entry['menu_id'], 'source': POPULARITY_SOURCE,
                    'search_terms': names[entry['menu_id']], 'region': raw['region'],
                    'period_start': raw['period_start'], 'period_end': raw['period_end'],
                    'raw_ratio': entry['raw_ratio'], 'anchor_keyword': raw['anchor_keyword'],
                    'raw_data': entry['raw_data'] if measured else {},
                    'score': round(100 * rel / top, 4) if measured else None,
                    'status': 'MEASURED' if measured else 'INSUFFICIENT_DATA',
                    'normalization_version': NORMALIZATION_VERSION,
                    'collected_at': entry['collected_at'] if measured else None})
    return out


def validate_popularity(rows, dish_ids):
    """Mirror of the 0003 CHECK constraints plus catalog identity; fails on the first violation."""
    keys = set()
    for row in rows:
        if row['menu_id'] not in dish_ids:
            raise ValueError('UNKNOWN_MENU:' + row['menu_id'])
        key = (row['menu_id'], row['source'], row['region'], row['period_start'], row['period_end'], row['normalization_version'])
        if key in keys:
            raise ValueError('DUPLICATE_COHORT_MENU:' + row['menu_id'])
        keys.add(key)
        if row['status'] not in STATUSES or date.fromisoformat(row['period_start']) > date.fromisoformat(row['period_end']):
            raise ValueError('STATUS_OR_PERIOD_INVALID:' + row['menu_id'])
        if not isinstance(row['search_terms'], list) or not row['search_terms']:
            raise ValueError('SEARCH_TERMS_REQUIRED:' + row['menu_id'])
        if row['raw_ratio'] is not None and (not math.isfinite(row['raw_ratio']) or row['raw_ratio'] < 0):
            raise ValueError('RAW_RATIO_INVALID:' + row['menu_id'])
        if row['status'] == 'MEASURED':
            if (row['score'] is None or not 0 <= row['score'] <= 100 or row['raw_ratio'] is None
                    or not row['collected_at'] or not row['anchor_keyword'] or not row['raw_data']):
                raise ValueError('MEASURED_EVIDENCE_MISSING:' + row['menu_id'])
        elif row['score'] is not None:
            raise ValueError('UNMEASURED_WITH_SCORE:' + row['menu_id'])
    return {'rows': len(rows), 'measured': sum(r['status'] == 'MEASURED' for r in rows),
            'cohorts': len({k[1:] for k in keys})}


POPULARITY_UPSERT = """INSERT INTO oneshot.menu_popularity
    (id,menu_id,source,search_terms,region,period_start,period_end,raw_ratio,anchor_keyword,raw_data,score,status,
     normalization_version,collected_at)
    VALUES (%(id)s,%(menu_id)s,%(source)s,%(search_terms)s,%(region)s,%(period_start)s,%(period_end)s,%(raw_ratio)s,
            %(anchor_keyword)s,%(raw_data)s,%(score)s,%(status)s,%(normalization_version)s,%(collected_at)s)
    ON CONFLICT (menu_id,source,region,period_start,period_end,normalization_version) DO UPDATE SET
      search_terms=EXCLUDED.search_terms,raw_ratio=EXCLUDED.raw_ratio,anchor_keyword=EXCLUDED.anchor_keyword,
      raw_data=EXCLUDED.raw_data,score=EXCLUDED.score,status=EXCLUDED.status,collected_at=EXCLUDED.collected_at,
      updated_at=now()"""


# ---------------------------------------------------------------- database

def guarded_connection(url, cp1_approved):
    import psycopg
    target = urlsplit(url.replace('postgresql+psycopg://', 'postgresql://'))
    if target.hostname not in {'localhost', '127.0.0.1', '::1'} and not cp1_approved:
        raise SystemExit('Refusing to write a non-local database without --cp1-approved (CP-1).')
    return psycopg.connect(url.replace('postgresql+psycopg://', 'postgresql://'))


def apply_rows(url, statement, rows, *, cp1_approved, jsonb=()):
    from psycopg.types.json import Jsonb
    payload = [{**r, **{k: Jsonb(r[k]) for k in jsonb}} for r in rows]
    with guarded_connection(url, cp1_approved) as conn:
        with conn.transaction():
            before = conn.execute('SELECT count(*), md5(string_agg(recipe_id||version::text||ingredients::text, '
                                  "',' ORDER BY recipe_id)) FROM oneshot.recipes").fetchone()
            with conn.cursor() as cursor:
                cursor.executemany(statement, payload)
            after = conn.execute('SELECT count(*), md5(string_agg(recipe_id||version::text||ingredients::text, '
                                 "',' ORDER BY recipe_id)) FROM oneshot.recipes").fetchone()
            if before != after:
                raise RuntimeError('ORIGINAL_RECIPES_CHANGED')  # rolls back the whole load
    return {'written': len(rows), 'original_recipes_unchanged': True}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--snapshot', type=Path, default=SNAPSHOT)
    parser.add_argument('--database-url', default=os.getenv('RECOMMENDATION_DATA_DATABASE_URL'))
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--cp1-approved', action='store_true')
    sub = parser.add_subparsers(dest='command', required=True)
    roles = sub.add_parser('roles')
    roles.add_argument('labels', type=Path)
    roles.add_argument('--source', choices=['LLM', 'MANUAL'], required=True)
    pop = sub.add_parser('popularity')
    pop.add_argument('step', choices=['template', 'collect', 'normalize', 'load'])
    pop.add_argument('--terms', type=Path, help='template output (edited search terms)')
    pop.add_argument('--raw', type=Path)
    pop.add_argument('--rows', type=Path)
    pop.add_argument('--output', type=Path)
    pop.add_argument('--anchor', default='김치찌개')
    pop.add_argument('--start')
    pop.add_argument('--end')
    pop.add_argument('--region', default='KR')
    args = parser.parse_args(argv)
    recipes = load_snapshot(args.snapshot)

    if args.command == 'roles':
        rows = role_rows(json.loads(args.labels.read_text(encoding='utf-8')), recipes, source=args.source)
        report = {'recipes': len({r['recipe_id'] for r in rows}), 'rows': len(rows),
                  'roles': {k: sum(r['role'] == k for r in rows) for k in ['MAIN', 'SUB', 'SEASONING', 'UNKNOWN']},
                  'verified_rows': sum(r['role_verified'] for r in rows), 'applied': False}
        if args.apply:
            report.update(apply_rows(args.database_url, ROLE_UPSERT, rows, cp1_approved=args.cp1_approved), applied=True)
        print(json.dumps(report, ensure_ascii=False))
        return report

    def write(data):
        if not args.output:
            parser.error('--output is required')
        args.output.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
        return {'output': str(args.output)}

    if args.step == 'template':
        report = write(popularity_template(recipes))
    elif args.step == 'collect':
        client_id, secret = os.getenv('NAVER_CLIENT_ID'), os.getenv('NAVER_CLIENT_SECRET')
        if not client_id or not secret or not args.start or not args.end:
            parser.error('collect needs NAVER_CLIENT_ID/NAVER_CLIENT_SECRET and --start/--end')
        import httpx

        def transport(body):
            response = httpx.post(DATALAB_URL, json=body, timeout=20,
                                  headers={'X-Naver-Client-Id': client_id, 'X-Naver-Client-Secret': secret})
            response.raise_for_status()  # no automatic retry: re-run explicitly
            return response.json()
        terms = json.loads(args.terms.read_text(encoding='utf-8'))
        report = write(collect(terms, anchor=args.anchor, start=args.start, end=args.end,
                               region=args.region, transport=transport))
    elif args.step == 'normalize':
        rows = normalize(json.loads(args.raw.read_text(encoding='utf-8')), json.loads(args.terms.read_text(encoding='utf-8')))
        report = {**validate_popularity(rows, {r['dish_id'] for r in recipes.values()}), **write(rows)}
    else:
        rows = json.loads(args.rows.read_text(encoding='utf-8'))
        report = {**validate_popularity(rows, {r['dish_id'] for r in recipes.values()}), 'applied': False}
        if args.apply:
            report.update(apply_rows(args.database_url, POPULARITY_UPSERT, rows, cp1_approved=args.cp1_approved,
                                     jsonb=('search_terms', 'raw_data')), applied=True)
    print(json.dumps(report, ensure_ascii=False))
    return report


if __name__ == '__main__':
    main()

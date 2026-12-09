"""Human CSV forms -> validated role JSON / independent evaluation JSONL. No API or DB."""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from agent.recommendation.labels import content_hash, validate_labels
from prepare_recommendation_review import review_rows

EVAL_FIELDS = ['case_id', 'input_kind', 'user_input', 'confirmed_ingredients', 'intent',
               'selection_mode', 'main_ingredients', 'excluded_ingredients', 'hard_constraints_json',
               'preferences_json', 'expected_action', 'acceptable_menus', 'forbidden_menus', 'evidence']
KINDS = {'TEXT', 'INGREDIENTS', 'IMAGE', 'URL'}
ACTIONS = {'CANDIDATES', 'WAIT_INPUT', 'RETAKE', 'OUT_OF_SCOPE', 'NO_MATCH', 'REVIEW_REQUIRED'}


def read_csv(path):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def parts(value):
    return list(dict.fromkeys(x.strip() for x in value.split('|') if x.strip()))


def convert_roles(rows, recipes, author, snapshot_id):
    expected = {(r['recipe_id'], r['ingredient_key']): r for r in review_rows(recipes)}
    seen = set()
    labels = {r['recipe_id']: {'recipe_id': r['recipe_id'], 'recipe_version': r['version'],
                              'recipe_content_hash': content_hash(r), 'ingredients': []} for r in recipes}
    for row in rows:
        key = row.get('recipe_id'), row.get('ingredient_key')
        if key not in expected or key in seen:
            raise ValueError('UNKNOWN_OR_DUPLICATE_INGREDIENT_ROW')
        seen.add(key)
        source = expected[key]
        if any(row.get(k, '') != v for k, v in source.items() if k not in {'role','is_required','reason'}):
            raise ValueError('REFERENCE_COLUMNS_CHANGED')
        role, required, reason = row.get('role', '').strip().upper(), row.get('is_required', '').strip().lower(), row.get('reason', '').strip()
        if required not in {'true', 'false', 'null', 'unknown'}:
            raise ValueError('REQUIRED_MUST_BE_TRUE_FALSE_OR_NULL')
        labels[key[0]]['ingredients'].append({'ingredient_key': key[1], 'role': role,
                                            'is_required': {'true': True, 'false': False}.get(required), 'reason': reason})
    if seen != set(expected):
        raise ValueError('INGREDIENT_ROWS_MISSING')
    for recipe in recipes:
        validate_labels(recipe, labels[recipe['recipe_id']])
    return {'schema_version': 'ingredient-role-human-labels/v1', 'snapshot_id': snapshot_id,
            'label_author': author, 'independently_labeled': True,
            'labeled_at': datetime.now(timezone.utc).isoformat(), 'recipes': list(labels.values())}


def resolve_menus(values, catalog):
    ids = []
    for value in parts(values):
        matches = {r['recipe_id'] for r in catalog if value in {r['recipe_id'], r['dish_id'], r['title']}}
        if len(matches) != 1:
            raise ValueError('MENU_NOT_FOUND_OR_AMBIGUOUS_USE_RECIPE_ID')
        ids.extend(matches)
    return list(dict.fromkeys(ids))


def convert_evaluation(rows, catalog, author, snapshot_id):
    results, seen = [], set()
    for row in rows:
        if not row.get('user_input', '').strip() and not row.get('confirmed_ingredients', '').strip():
            if any(row.get(k, '').strip() for k in EVAL_FIELDS if k != 'case_id'):
                raise ValueError('PARTIALLY_FILLED_EVALUATION_ROW')
            continue
        case_id = row.get('case_id', '').strip()
        kind, intent, action = (row.get(k, '').strip().upper() for k in ['input_kind','intent','expected_action'])
        if not case_id or case_id in seen or kind not in KINDS or intent not in {'DISH','RECOMMEND','OUT_OF_SCOPE','GENERAL'} or action not in ACTIONS:
            raise ValueError('EVALUATION_ID_KIND_INTENT_ACTION_INVALID')
        seen.add(case_id)
        names, mains = parts(row.get('confirmed_ingredients', '')), parts(row.get('main_ingredients', ''))
        mode = row.get('selection_mode', '').strip().upper() or None
        if mode not in {None, 'MAIN_SELECTED', 'ALL_AVAILABLE'} or not set(mains).issubset(names):
            raise ValueError('SELECTION_MODE_OR_MAIN_INVALID')
        if mode == 'MAIN_SELECTED' and not mains:
            raise ValueError('MAIN_SELECTION_REQUIRED')
        hard = json.loads(row.get('hard_constraints_json', '').strip() or '{}')
        preferences = json.loads(row.get('preferences_json', '').strip() or '{}')
        if not isinstance(hard, dict) or not isinstance(preferences, dict):
            raise ValueError('CONDITIONS_MUST_BE_JSON_OBJECTS')
        if parts(row.get('excluded_ingredients', '')):
            if 'excluded_ingredients' in hard:
                raise ValueError('EXCLUDED_INGREDIENTS_DEFINED_TWICE')
            hard['excluded_ingredients'] = parts(row['excluded_ingredients'])
        allowed = resolve_menus(row.get('acceptable_menus', ''), catalog)
        forbidden = resolve_menus(row.get('forbidden_menus', ''), catalog)
        if set(allowed) & set(forbidden) or (action == 'CANDIDATES' and not allowed):
            raise ValueError('GOLD_MENUS_MISSING_OR_CONTRADICTORY')
        text = row.get('user_input', '').strip()
        if kind != 'INGREDIENTS' and not text:
            raise ValueError('USER_INPUT_REQUIRED')
        if kind == 'INGREDIENTS' and not names:
            raise ValueError('CONFIRMED_INGREDIENTS_REQUIRED')
        evidence = row.get('evidence', '').strip()
        if not evidence:
            raise ValueError('HUMAN_EVIDENCE_REQUIRED')
        results.append({'case_id': case_id, 'split': 'independent', 'input_kind': kind,
                        'input': {'ingredients': names} if kind == 'INGREDIENTS' else
                                 {dict(TEXT='text', URL='url', IMAGE='image_ref')[kind]: text},
                        'intent': intent, 'explicit_constraints': hard, 'preferences': preferences,
                        'inferred_conditions': {}, 'selection_mode': mode, 'selected_main_ingredients': mains,
                        'confirmed_ingredients': names, 'acceptable_recipe_ids': allowed,
                        'acceptable_dish_ids': sorted({r['dish_id'] for r in catalog if r['recipe_id'] in allowed}),
                        'forbidden_recipe_ids': forbidden, 'expected_action': action, 'constraint_checks': [],
                        'role_data_version': 'PENDING', 'db_snapshot_id': snapshot_id, 'policy_version': 'PENDING',
                        'label_author': author, 'labeled_at': datetime.now(timezone.utc).isoformat(),
                        'evidence': evidence, 'quantitative_include': True, 'exclusion_reason': None})
    if len(results) < 30:
        raise ValueError('AT_LEAST_30_COMPLETE_INDEPENDENT_CASES_REQUIRED')
    return results


def write_evaluation_forms(catalog, output):
    output.mkdir(parents=True, exist_ok=True)
    with (output / 'recommendation-evaluation-30.csv').open('x', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=EVAL_FIELDS)
        writer.writeheader()
        writer.writerows({'case_id': f'independent-{n:02}'} for n in range(1,31))
    with (output / 'menu-lookup.csv').open('x', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=['recipe_id','dish_id','title'])
        writer.writeheader()
        writer.writerows({k:r[k] for k in writer.fieldnames} for r in catalog)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['roles','evaluation','forms'])
    parser.add_argument('--csv', type=Path)
    parser.add_argument('--recipes', type=Path, required=True)
    parser.add_argument('--author')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if not args.output.resolve().is_relative_to(ROOT / '.local'):
        parser.error('Output must remain in backend/.local')
    recipes = json.loads(args.recipes.read_text(encoding='utf-8'))
    snapshot_id = hashlib.sha256(args.recipes.read_bytes()).hexdigest()
    if args.mode == 'forms':
        write_evaluation_forms(recipes, args.output)
        print('30 empty cases and menu lookup exported; gold answers generated: 0')
        return
    if not args.csv or not args.author or not args.author.strip() or args.output.exists():
        parser.error('Provide --csv, --author and a new --output')
    try:
        if args.mode == 'roles':
            result = convert_roles(read_csv(args.csv), recipes, args.author, snapshot_id)
            text = json.dumps(result, ensure_ascii=False, indent=2)
        else:
            result = convert_evaluation(read_csv(args.csv), recipes, args.author, snapshot_id)
            text = '\n'.join(json.dumps(r, ensure_ascii=False) for r in result) + '\n'
    except (ValueError, KeyError, TypeError) as exc:
        parser.exit(2, 'Validation failed: ' + (str(exc) if isinstance(exc, ValueError) and not isinstance(exc, json.JSONDecodeError) else type(exc).__name__) + '\n')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(text, encoding='utf-8')
    print('Validated human input written; DB writes: 0; API calls: 0')


if __name__ == '__main__':
    main()

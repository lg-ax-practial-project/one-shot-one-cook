"""Pure, versioned label validation shared by data tools and read-only retrieval."""
import hashlib
import json

ROLES = {'MAIN', 'SUB', 'SEASONING', 'UNKNOWN'}
HASH_FIELDS = ('recipe_id', 'version', 'title', 'ingredients', 'steps')


def content_hash(recipe):
    return hashlib.sha256(json.dumps({k: recipe.get(k) for k in HASH_FIELDS}, ensure_ascii=False,
                                    sort_keys=True, separators=(',', ':'), default=str).encode()).hexdigest()


def validate_labels(recipe, result):
    """All-or-nothing identity mapping: invalid results never become valid labels."""
    if (result.get('recipe_id') != recipe['recipe_id'] or
            type(result.get('recipe_version')) is not int or result['recipe_version'] != recipe['version'] or
            result.get('recipe_content_hash') != content_hash(recipe)):
        raise ValueError('RECIPE_ID_VERSION_HASH_MISMATCH')
    expected = [i['key'] for i in recipe['ingredients']]
    rows = result.get('ingredients', [])
    keys = [i.get('ingredient_key') for i in rows]
    if not expected or len(expected) != len(set(expected)) or len(keys) != len(set(keys)) or set(keys) != set(expected):
        raise ValueError('INGREDIENT_KEY_MAPPING_INVALID')
    for item in rows:
        if item.get('role') not in ROLES or (item.get('is_required') is not None and type(item['is_required']) is not bool):
            raise ValueError('ROLE_OR_REQUIRED_INVALID')
        if 'is_required' not in item or not isinstance(item.get('reason'), str) or not item['reason'].strip():
            raise ValueError('LABEL_FIELDS_MISSING')
        if item.get('role_verified'):
            raise ValueError('AUTOMATIC_VERIFICATION_FORBIDDEN')
    return {item['ingredient_key']: item for item in rows}


def compare_gold(recipes, predictions, gold):
    if not gold.get('independently_labeled') or not gold.get('label_author'):
        raise ValueError('INDEPENDENT_HUMAN_LABELS_REQUIRED')
    by_id = {r['recipe_id']: r for r in recipes}
    pred = {r['recipe_id']: r for r in predictions}
    answers = gold.get('recipes', [])
    if len(answers) < 20 or len({r['recipe_id'] for r in answers}) != len(answers):
        raise ValueError('AT_LEAST_20_UNIQUE_GOLD_RECIPES_REQUIRED')
    tp = fp = fn = main_correct = required_correct = total = unknown_gold = 0
    for answer in answers:
        recipe = by_id[answer['recipe_id']]
        human = validate_labels(recipe, answer)
        machine = validate_labels(recipe, pred[answer['recipe_id']])
        for key, expected in human.items():
            actual = machine[key]
            total += 1
            unknown_gold += int(expected['role'] == 'UNKNOWN' or expected['is_required'] is None)
            a, b = actual['role'] == 'MAIN', expected['role'] == 'MAIN'
            main_correct += int(a == b)
            tp += int(a and b); fp += int(a and not b); fn += int(not a and b)
            required_correct += int(actual['is_required'] is expected['is_required'])
    metrics = {'recipes': len(answers), 'ingredients': total, 'main_accuracy': main_correct / total,
               'main_precision': tp / (tp + fp) if tp + fp else 0,
               'main_recall': tp / (tp + fn) if tp + fn else 0,
               'required_accuracy': required_correct / total, 'unknown_gold': unknown_gold,
               'structured_validity': 1.0, 'id_mapping_accuracy': 1.0, 'original_changes': 0}
    # Unknown human answers cannot establish the mandatory quality gate.
    metrics['passed'] = (total > 0 and unknown_gold == 0 and metrics['main_accuracy'] >= .9
                         and metrics['required_accuracy'] >= .9)
    return metrics

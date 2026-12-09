"""Read-only catalog export for independent human labels. Does not assign answers."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


from agent.recommendation.labels import content_hash

REVIEW_FIELDS = ['title', 'name', 'amount_text', 'role', 'is_required', 'reason',
                 'all_ingredients', 'cooking_steps', 'group', 'recipe_id',
                 'recipe_version', 'recipe_content_hash', 'ingredient_key']


def review_rows(recipes):
    for r in recipes:
        all_ingredients = ' / '.join(i['name'] + (' ' + i.get('amount_text', '') if i.get('amount_text') else '')
                                     for i in r['ingredients'])
        steps = '\n'.join(f"{n}. {s.get('instruction', '')}" for n, s in enumerate(r.get('steps', []), 1))
        for i in r['ingredients']:
            yield {'recipe_id': r['recipe_id'], 'recipe_version': str(r['version']),
                   'recipe_content_hash': content_hash(r), 'title': r['title'],
                   'ingredient_key': i['key'], 'name': i['name'], 'group': i.get('group') or '',
                   'amount_text': i.get('amount_text') or '', 'all_ingredients': all_ingredients,
                   'cooking_steps': steps, 'role': '', 'is_required': '', 'reason': ''}


def write_review_csv(recipes, path):
    with path.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=REVIEW_FIELDS)
        writer.writeheader()
        writer.writerows(review_rows(recipes))


def representatives(recipes, count=25):
    """Stable coverage sample: named demonstration dishes then diverse source groups."""
    selected = {}
    for name in ['카레라이스', '치킨 가라아게', '김치볶음밥', '계란말이', '두부조림', '김치찌개',
                 '된장찌개', '감자수프', '연어오븐구이', '계란찜']:
        matches = sorted((r for r in recipes if r['title'] == name), key=lambda r: r['recipe_id'])
        if matches:
            selected[matches[0]['recipe_id']] = matches[0]
    rest = sorted(recipes, key=lambda r: hashlib.sha256(r['recipe_id'].encode()).hexdigest())
    groups = set()
    for row in rest:
        signature = tuple(sorted({str(i.get('group', '')) for i in row['ingredients']}))
        if signature not in groups and len(selected) < count:
            selected.setdefault(row['recipe_id'], row)
            groups.add(signature)
    for row in rest:
        if len(selected) >= count:
            break
        selected.setdefault(row['recipe_id'], row)
    return list(selected.values())[:count]


def export(recipes, output, count=25):
    output.mkdir(parents=True, exist_ok=False)
    snapshot = json.dumps(recipes, ensure_ascii=False, sort_keys=True, default=str)
    (output / 'catalog-snapshot.json').write_text(snapshot, encoding='utf-8')
    snapshot_id = hashlib.sha256(snapshot.encode()).hexdigest()
    sample = representatives(recipes, count)
    template = {'schema_version': 'ingredient-role-human-labels/v1', 'snapshot_id': snapshot_id,
                'label_author': None, 'independently_labeled': False,
                'recipes': [{'recipe_id': r['recipe_id'], 'recipe_version': r['version'],
                             'recipe_content_hash': content_hash(r), 'title': r['title'],
                             'ingredients': [{'ingredient_key': i['key'], 'name': i['name'],
                                              'role': None, 'is_required': None, 'reason': None}
                                             for i in r['ingredients']]} for r in sample]}
    (output / 'human-labels.template.json').write_text(json.dumps(template, ensure_ascii=False, indent=2), encoding='utf-8')
    (output / 'representative-recipes.json').write_text(json.dumps(sample, ensure_ascii=False, indent=2, default=str), encoding='utf-8')
    write_review_csv(sample, output / 'human-review.csv')
    return {'snapshot_id': snapshot_id, 'recipes': len(recipes), 'representatives': len(sample),
            'ingredients_to_review': sum(len(r['ingredients']) for r in sample), 'human_answers_generated': 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--count', type=int, choices=range(20, 31), default=25)
    args = parser.parse_args()
    if not args.output.resolve().is_relative_to(ROOT / '.local'):
        parser.error('Catalog snapshots must stay under backend/.local')
    from playground.bootstrap import prepare_playground
    prepare_playground(ROOT)
    from agent.planning.repository import read_planning_catalog
    with read_planning_catalog() as conn:
        recipes = conn.execute("""SELECT recipe_id,dish_id,version,title,ingredients,steps,
                                  verification,base_servings,source FROM oneshot.recipes
                                  WHERE verification IN ('imported','verified') ORDER BY recipe_id""").fetchall()
    print(json.dumps(export(recipes, args.output, args.count), ensure_ascii=False))


if __name__ == '__main__':
    main()

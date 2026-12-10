"""Read-only catalog quality scan (no DB writes, no API). DATA_DEFECT = cannot be recommended or evaluated
as-is: no ingredients, no steps, or an ingredient name that is empty/punctuation-only. WARN rows stay usable."""
import argparse
import collections
import csv
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from agent.recommendation.normalization import POLICY, compact

PUNCT = re.compile(r'^[\W_]*$')
GROUPISH = re.compile(r'(양념장|소스|양념|재료|드레싱|고명)\s*[:：]|^[•\-*\d.)]+\s*|\s{2,}')
NUMERIC = re.compile(r'^[\d.\s]+(g|kg|ml|l|개|큰술|작은술|컵|T|t)?$')


def scan(recipes):
    rows = []
    aliases = {compact(k) for k in POLICY['ingredient_aliases']}
    for r in recipes:
        ing = r.get('ingredients') or []
        steps = r.get('steps') or []
        text = ' '.join(str(s.get('instruction', '')) for s in steps)
        issues = []
        if not ing:
            issues.append(('DATA_DEFECT', 'NO_INGREDIENTS', ''))
        if not steps or not text.strip():
            issues.append(('DATA_DEFECT', 'NO_STEPS', ''))
        for i in ing:
            name = str(i.get('name') or '')
            if PUNCT.match(name) or NUMERIC.match(name.strip()):
                issues.append(('DATA_DEFECT', 'INVALID_INGREDIENT_NAME', name))
            elif GROUPISH.search(name):
                issues.append(('WARN', 'GROUP_PARSE_SUSPECT', name))
            if compact(name) in aliases and compact(name) != compact(POLICY['ingredient_aliases'][compact(name)]):
                issues.append(('WARN', 'ALIAS_NORMALIZED', name + '→' + POLICY['ingredient_aliases'][compact(name)]))
            if not str(i.get('amount_text') or '').strip():
                issues.append(('WARN', 'MISSING_QUANTITY', name))
        keys = collections.Counter(compact(str(i.get('name') or '')) for i in ing)
        for k, n in keys.items():
            if n > 1 and k:
                issues.append(('WARN', 'DUPLICATE_INGREDIENT', k))
        main_like = [str(i.get('name')) for i in ing if str(i.get('group', '')).startswith('주')]
        unused = [n for n in main_like if len(compact(n)) >= 2 and compact(n)[:2] not in compact(text)]
        if unused:
            issues.append(('WARN', 'MAIN_NOT_IN_STEPS', '|'.join(unused)))
        for level, code, detail in issues:
            rows.append({'recipe_id': r['recipe_id'], 'dish_id': r['dish_id'], 'title': r['title'], 'level': level,
                         'code': code, 'detail': detail})
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--recipes', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    recipes = json.loads(args.recipes.read_text(encoding='utf-8'))
    rows = scan(recipes)
    with args.output.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=['recipe_id', 'dish_id', 'title', 'level', 'code', 'detail'])
        writer.writeheader(); writer.writerows(rows)
    defect = sorted({r['recipe_id'] for r in rows if r['level'] == 'DATA_DEFECT'})
    summary = {'recipes': len(recipes), 'data_defect_recipes': len(defect),
               'by_code': collections.Counter(f"{r['level']}:{r['code']}" for r in rows),
               'recipes_with_warn': len({r['recipe_id'] for r in rows if r['level'] == 'WARN'}), 'data_defect_ids': defect}
    args.output.with_suffix('.json').write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps({k: v for k, v in summary.items() if k != 'data_defect_ids'}, ensure_ascii=False))


if __name__ == '__main__':
    main()

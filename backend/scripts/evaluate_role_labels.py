"""Compare LLM role labels with independent human labels (no API, no DB). Writes metrics + mismatch CSV."""
import argparse
import collections
import csv
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from agent.recommendation.labels import compare_gold, validate_labels


def evaluate(recipes, predictions, gold):
    metrics = compare_gold(recipes, predictions, gold)
    by_id = {r['recipe_id']: r for r in recipes}
    pred = {r['recipe_id']: validate_labels(by_id[r['recipe_id']], r) for r in predictions}
    confusion, rows, roles_total = collections.Counter(), [], 0
    tp = fp = fn = 0
    for answer in gold['recipes']:
        recipe = by_id[answer['recipe_id']]
        names = {i['key']: i['name'] for i in recipe['ingredients']}
        for item in answer['ingredients']:
            got = pred[answer['recipe_id']][item['ingredient_key']]
            confusion[(item['role'], got['role'])] += 1
            roles_total += item['role'] == got['role']
            rows.append({'recipe_id': recipe['recipe_id'], 'title': recipe['title'], 'ingredient': names[item['ingredient_key']],
                         'human_role': item['role'], 'llm_role': got['role'], 'human_required': item['is_required'],
                         'llm_required': got['is_required'], 'role_match': item['role'] == got['role'],
                         'main_match': (item['role'] == 'MAIN') == (got['role'] == 'MAIN'),
                         'required_match': item['is_required'] is got['is_required'], 'llm_reason': got.get('reason', '')})
    p, r = metrics['main_precision'], metrics['main_recall']
    metrics.update(role_accuracy=roles_total / metrics['ingredients'], main_f1=2 * p * r / (p + r) if p + r else 0,
                   confusion={f'{a}->{b}': n for (a, b), n in sorted(confusion.items())},
                   llm_unknown=sum(x['llm_role'] == 'UNKNOWN' for x in rows), llm_required_null=sum(x['llm_required'] is None for x in rows),
                   counts={'main_tp': sum(x['human_role'] == 'MAIN' and x['llm_role'] == 'MAIN' for x in rows),
                           'llm_main': sum(x['llm_role'] == 'MAIN' for x in rows), 'human_main': sum(x['human_role'] == 'MAIN' for x in rows),
                           'required_correct': sum(x['required_match'] for x in rows)})
    # Human UNKNOWN/null answers cannot judge the machine: the gate uses the judged denominator and says so.
    judged = [x for x in rows if x['human_role'] != 'UNKNOWN' and x['human_required'] is not None]
    jtp = sum(x['human_role'] == 'MAIN' and x['llm_role'] == 'MAIN' for x in judged)
    jp, jh = sum(x['llm_role'] == 'MAIN' for x in judged), sum(x['human_role'] == 'MAIN' for x in judged)
    gate = {'denominator': len(judged), 'excluded_unknown_gold': len(rows) - len(judged),
            'main_accuracy': sum(x['main_match'] for x in judged) / len(judged),
            'main_precision': jtp / jp if jp else 0, 'main_recall': jtp / jh if jh else 0,
            'required_accuracy': sum(x['required_match'] for x in judged) / len(judged),
            'counts': {'main_correct': sum(x['main_match'] for x in judged), 'main_tp': jtp, 'llm_main': jp, 'human_main': jh,
                       'required_correct': sum(x['required_match'] for x in judged)}}
    gate['passed'] = (metrics['structured_validity'] == 1 and metrics['id_mapping_accuracy'] == 1 and metrics['original_changes'] == 0
                      and all(gate[k] >= .9 for k in ('main_accuracy', 'main_precision', 'main_recall', 'required_accuracy')))
    metrics['gate_judged'] = gate
    return metrics, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--recipes', type=Path, required=True)
    parser.add_argument('--predictions', type=Path, required=True, help='label_recipe_roles summary.json')
    parser.add_argument('--gold', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True, help='prefix for .json and .csv')
    args = parser.parse_args()
    metrics, rows = evaluate(json.loads(args.recipes.read_text(encoding='utf-8')),
                             json.loads(args.predictions.read_text(encoding='utf-8'))['results'],
                             json.loads(args.gold.read_text(encoding='utf-8')))
    args.output.with_suffix('.json').write_text(json.dumps(metrics, ensure_ascii=False, indent=1), encoding='utf-8')
    with args.output.with_suffix('.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader(); writer.writerows(rows)
    print(json.dumps({k: v for k, v in metrics.items() if k not in {'confusion'}}, ensure_ascii=False))


if __name__ == '__main__':
    main()

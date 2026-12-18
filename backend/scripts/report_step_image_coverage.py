"""Step picture coverage of saved plans (no API call): matched / unmatched per task, and the most frequent missing
(ingredient, action) pairs, to decide which pictures are worth making before any generation.

  python scripts/report_step_image_coverage.py plans.json [--json out.json]
plans.json: {recipe_id: DetailedPlanningOutput or plan}. Recipes are read as they are; nothing is changed.
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent.step_images.match import image_report  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('plans'); ap.add_argument('--json')
    args = ap.parse_args(argv)
    plans = json.loads(Path(args.plans).read_text(encoding='utf-8'))
    rows, missing = {}, Counter()
    for rid, value in plans.items():
        plan = value.get('plan', value)
        report = image_report(plan)
        rows[rid] = report
        target = [r for r in report if r['action']]
        matched = [r for r in target if r['asset_id']]
        print(f"{rid}: 그림 대상 {len(target)}, 매칭 {len(matched)}, 미매칭 {len(target) - len(matched)}")
        for r in target:
            if not r['asset_id']:
                missing[(r['action'], '+'.join(r['targets']) or '(대상 재료 없음)')] += 1
    print('\n자주 빠지는 조합 (행위, 대상 재료): 횟수')
    for (action, names), n in missing.most_common(30):
        print(f'  {action:12s} {names}: {n}')
    if args.json:
        Path(args.json).write_text(json.dumps({'tasks': rows, 'missing': [[a, n, c] for (a, n), c in missing.most_common()]},
                                              ensure_ascii=False, indent=1), encoding='utf-8')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

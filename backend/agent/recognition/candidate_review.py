"""Read-only representative-menu candidate export. Never approves a candidate."""
import argparse
import json
from pathlib import Path

from agent.planning.repository import read_planning_catalog
from .quality import compact, title_targets


def propose(rows):
    families = ['카레', '볶음밥', '김치찌개', '된장찌개', '계란말이', '두부조림', '감자수프']
    result = []
    for family in families:
        targets = {compact(family), *(compact(x) for x in title_targets(family))}
        matches = [r for r in rows if compact(family) in compact(r['title']) or compact(r['title']) in targets]
        matches.sort(key=lambda r: (compact(r['title']) not in targets, len(compact(r['title'])), r['title'], r['recipe_id']))
        for row in matches[:3]:
            result.append({'query_family': family, 'recipe_id': row['recipe_id'], 'recipe_version': row['version'],
                           'title': row['title'], 'review_status': 'CANDIDATE',
                           'reason': 'DB 제목의 검색어/명시적 탐색 대상 일치, 짧은 제목 우선; 인기 통계 아님',
                           'ranking_bonus_applied': False})
    return {'schema_version': 'menu-representative-candidates/v1', 'candidates': result,
            'review_required': True, 'popularity_data_available': False, 'database_writes': 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    backend = Path(__file__).resolve().parents[2]
    target = args.output.resolve()
    if not target.is_relative_to(backend / '.local') or target.exists():
        parser.error('output must be a NEW file under backend/.local')
    from dotenv import load_dotenv
    load_dotenv(backend / '.env', override=False)
    with read_planning_catalog() as conn:
        rows = conn.execute("SELECT recipe_id,version,title FROM oneshot.recipes WHERE verification IN ('imported','verified') ORDER BY recipe_id").fetchall()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(propose(rows), ensure_ascii=False, indent=2), encoding='utf-8')
    print('candidate_count:', len(propose(rows)['candidates']))


if __name__ == '__main__':
    main()

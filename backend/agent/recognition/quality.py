"""Deterministic comparison and ranking. No inferred ingredient identity/popularity."""
import json
import re
import unicodedata
from pathlib import Path

POLICY = json.loads(Path(__file__).with_name('search_policy.json').read_text(encoding='utf-8'))


def compact(value):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', value)).casefold()


def ingredient_key(value):
    key = compact(value)
    return compact(POLICY['ingredient_aliases'].get(key, key))


def ingredient_facts(original, ingredients):
    have = {ingredient_key(x) for x in ingredients}
    names, main, optional = {}, set(), set()
    for item in original.get('ingredients', []):
        if not isinstance(item, dict) or not isinstance(item.get('name'), str) or not item['name'].strip():
            continue
        key = ingredient_key(item['name'])
        names.setdefault(key, item['name'].strip())
        group = compact(str(item.get('group', '')))
        if group in {'주재료', '필수재료'}:
            main.add(key)
        if group == '선택재료' or '선택' in str(item.get('amount_text', '')):
            optional.add(key)
    staples = {ingredient_key(x) for x in POLICY['basic_seasonings']}
    listed = set(names) - staples - optional
    core = main - staples - optional
    matched = set(names) & have
    return {'have': have, 'names': names, 'listed': listed, 'core': core, 'matched': matched,
            'missing': set(names) - have, 'staples': staples}


def ingredient_score(original, ingredients):
    facts = ingredient_facts(original, ingredients)
    have, listed, core = facts['have'], facts['listed'], facts['core']
    utilization = len(facts['matched']) / len(have) if have else 0
    coverage = len(listed & have) / len(listed) if listed else 0
    core_coverage = len(core & have) / len(core) if core else None
    distance = original.get('cosine_distance')
    similarity = max(0, 1 - float(distance)) if distance is not None else 0
    representative = int(original['recipe_id'] in POLICY['reviewed_representative_recipe_ids'])
    w = POLICY['weights']
    score = w['utilization'] * utilization + w['listed_coverage'] * coverage
    # Unknown core labels are not guessed. Redistribute their weight equally.
    score += w['explicit_core_coverage'] * (core_coverage if core else (utilization + coverage) / 2)
    score += w['reviewed_representative'] * representative + w['vector'] * similarity
    matched = [v for k, v in facts['names'].items() if k in have]
    missing = [v for k, v in facts['names'].items() if k not in have]
    basic = [v for k, v in facts['names'].items() if k not in have and k in facts['staples']]
    primary_missing = [v for k, v in facts['names'].items() if k in core - have]
    detail = {'score': round(score, 6), 'matched_count': len(facts['matched']),
              'matched_basic_seasonings': [v for k, v in facts['names'].items() if k in have & facts['staples']],
              'utilization': round(utilization, 4), 'listed_coverage': round(coverage, 4),
              'explicit_core_coverage': round(core_coverage, 4) if core else None,
              'missing_basic_seasonings': basic, 'missing_explicit_core': primary_missing,
              'reviewed_representative': bool(representative),
              'reason': f'보유 재료 {len(facts["matched"])}종 활용 · 기본 조미료 제외 등록 재료 충족 {len(listed & have)}/{len(listed)}종'
                        + (' · 핵심 재료 추가 필요' if primary_missing else '')
                        + (' · 주재료 분류 미확인' if not core else ''),
              'ready_to_cook_claimed': False}
    return score, matched, missing, detail


def ingredient_order(row, ingredients):
    score, matched, _, _ = ingredient_score(row, ingredients)
    # Multiple ingredients first; never require every available item to be used.
    tier = 0 if len(matched) >= min(2, len({ingredient_key(x) for x in ingredients})) else 1
    return tier, -score, -len(matched), len(compact(row.get('title', ''))), row['recipe_id']


def title_targets(query):
    key = compact(query)
    return POLICY['menu_aliases'].get(key, []) + POLICY['query_defaults'].get(key, [])


def title_order(row, query):
    title, key = compact(row['title']), compact(query)
    targets = {compact(x) for x in title_targets(query)}
    relation = 0 if title == key else 1 if title in targets else 2 if title.startswith(key) else 3
    representative = row['recipe_id'] in POLICY['reviewed_representative_recipe_ids']
    return relation, not representative, len(title), row.get('cosine_distance', 2), row['recipe_id']

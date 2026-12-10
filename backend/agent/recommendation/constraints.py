"""Explicit exclusion / allergy / no-spicy checks (evaluation-policy-v1 D3, D4). Pure functions.

CONFIRMED -> the recipe is rejected. UNKNOWN -> CHECK_REQUIRED: ranked after clean candidates, and for an
allergy kept out of the auto-selectable list. Nothing downstream (popularity, LLM review) may clear a result.
"""
import json
from pathlib import Path
import re

from .normalization import compact, ingredient_key

SAFETY = json.loads(Path(__file__).with_name('safety_policy.json').read_text(encoding='utf-8'))


def _key(name):
    name = re.sub(r'\[[^\]]*\]|\([^)]*\)', ' ', str(name))
    return ingredient_key(name)


def _contains(text, term):
    # A one-character term (게, 굴, 콩) only matches a whole name: "게" must not hit every word containing it.
    return text == term if len(term) <= 1 else term in text


def classify(name, rule, *, generic_term=None):
    """'CONFIRMED' | 'UNKNOWN' | None for one ingredient name (or title) against one rule."""
    key = _key(name)
    if not key:
        return None
    confirmed = [compact(t) for t in rule.get('confirmed', [])]
    if key in confirmed or key in [compact(t) for t in rule.get('confirmed_exact', [])]:
        return 'CONFIRMED'
    stripped = key
    for safe in sorted((compact(s) for s in rule.get('safe', [])), key=len, reverse=True):
        stripped = stripped.replace(safe, ' ')
    if any(len(c) > 1 and c in stripped for c in confirmed):
        return 'CONFIRMED'
    unknown = [compact(t) for t in rule.get('unknown', [])] + ([generic_term] if generic_term else [])
    if any(_contains(stripped, u) for u in unknown):
        return 'UNKNOWN'
    return None


def term_rule(term):
    key = compact(term)
    family = SAFETY['families'].get(SAFETY['family_aliases'].get(key, key))
    if family is None:
        alias = ingredient_key(term)
        family = next((v for k, v in SAFETY['families'].items() if ingredient_key(k) == alias), None)
    if family:
        return family, None
    # Unknown term: an exact (alias-normalized) name is confirmed, a longer name containing it needs checking.
    return {'confirmed_exact': [ingredient_key(term)]}, ingredient_key(term)


def spicy_restricted(request):
    hard = request.get('hard_constraints') or {}
    prefs = request.get('preferences') or {}
    values = {compact(v) for v in SAFETY['spicy']['preference_values']}
    if str(hard.get('spicy', '')).strip() and compact(str(hard.get('spicy'))) in values:
        return True
    if compact(str(prefs.get('spicy', ''))) in values and str(prefs.get('spicy', '')).strip():
        return True
    text = compact(' '.join([str(request.get('semantic_query') or '')] + [str(v) for v in prefs.values()]))
    return any(compact(t) in text for t in SAFETY['spicy']['explicit_triggers'])


def check_recipe(recipe, request):
    """{'confirmed': [...], 'unknown': [...], 'allergy_unknown': [...]} with readable evidence strings."""
    hard = request.get('hard_constraints') or {}
    names = [i.get('name', '') for i in recipe.get('ingredients') or [] if isinstance(i, dict)]
    title = str(recipe.get('title') or '')
    out = {'confirmed': [], 'unknown': [], 'allergy_unknown': []}
    checks = [('EXCLUDED', t) for t in hard.get('excluded_ingredients', [])] + [('ALLERGY', t) for t in hard.get('allergens', [])]
    for kind, term in checks:
        rule, generic = term_rule(term)
        for name in names:
            found = classify(name, rule, generic_term=generic)
            if found == 'CONFIRMED':
                out['confirmed'].append(f'{kind}:{term}:{name}')
            elif found:
                out['allergy_unknown' if kind == 'ALLERGY' else 'unknown'].append(f'{kind}:{term}:{name}')
        # Titles only for known families (돼지김치찌개); a free-text term inside a title is too ambiguous.
        title_rule = {'confirmed': rule.get('confirmed', []), 'safe': rule.get('safe', [])}
        if (generic is None and classify(title, title_rule) == 'CONFIRMED'
                and not any(e.startswith(f'{kind}:{term}:') for e in out['confirmed'])):
            out['confirmed'].append(f'{kind}:{term}:요리명 {title}')
    if spicy_restricted(request):
        rule = SAFETY['spicy']
        for name in names:
            found = classify(name, rule)
            if found:
                out['confirmed' if found == 'CONFIRMED' else 'unknown'].append(f'SPICY:{name}')
        if any(compact(t) in compact(title) for t in rule['title_confirmed']):
            out['confirmed'].append(f'SPICY:요리명 {title}')
    return out

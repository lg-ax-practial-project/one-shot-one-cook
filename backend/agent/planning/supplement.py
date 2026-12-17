"""F03/F04/F05/F26: what the source lacks, asked once inside the existing structuring call, then checked by code.

Order of values (final integration brief, TASK 3.1):
  1. source     - the recipe's own servings and amounts (never overwritten)
  2. reference  - a reviewed catalog value (amount_verified, a verified base) is already a source value here
  3. estimated  - the model's estimate from the same planning call, recorded with its reason

Code decides whether an estimate may be used: integer base servings in range, a parseable amount in a known
unit and within a sane size for that unit, a key that really lacks an amount, and a Korean name that is
Hangul. Times, temperatures, heat, oil temperature, doneness and safety are never asked or accepted here.
Changing the target servings later reuses the cached proposal (servings.ANALYSIS_CACHE): no new model call,
and every amount is recomputed from the preserved base, never from a previous result.
"""
import re
from decimal import Decimal

from .quantity import parse_quantity, resolve_catalog_quantity

# Upper bounds of one estimated amount for the whole batch (base <= 12 servings). Beyond them the estimate is
# rejected as implausible and the ingredient keeps "no amount in the source".
MAX_BY_UNIT = {'g': Decimal(3000), 'kg': Decimal(3), 'mL': Decimal(3000), 'L': Decimal(3), '큰술': Decimal(20),
               '작은술': Decimal(20), '컵': Decimal(8), '개': Decimal(24), '쪽': Decimal(30), '장': Decimal(30),
               '줌': Decimal(6), '꼬집': Decimal(6), '모': Decimal(3), '마리': Decimal(4), '대': Decimal(6),
               '알': Decimal(30), '송이': Decimal(10), '뿌리': Decimal(10), '봉지': Decimal(4), '캔': Decimal(4),
               '공기': Decimal(8), '포기': Decimal(2), '숟가락': Decimal(20), '스푼': Decimal(20),
               # F04: Korean recipe count units the live run returned (1/2통, 1팩, 2줄기, 2조각) and their kin.
               '통': Decimal(4), '팩': Decimal(4), '줄기': Decimal(20), '조각': Decimal(30), '단': Decimal(3),
               '줄': Decimal(10), '덩이': Decimal(10), '덩어리': Decimal(10), '잎': Decimal(30), '톨': Decimal(30),
               '토막': Decimal(20), '봉': Decimal(4), '병': Decimal(2)}
FORBIDDEN_WORDS = re.compile(r'℃|°|도\s*에서|분\s*간|초\s*간|시간|불|중심|온도|압력|익을|알레르기')
LATIN = re.compile(r'[A-Za-z]{2,}')
UNIT_TOKEN = re.compile(r'\d+(?:[./]\d+)?\s*(?:kg|g|ml|mL|L|l|cm|mm|cc|oz|lb|T|t|tsp|tbsp)\b|\b(?:kg|g|ml|mL|cm|mm|cc|oz|lb|tsp|tbsp)\b')


def foreign_name(name):
    """True when the ingredient name is written in Latin letters (not only a unit such as "180g")."""
    return bool(LATIN.search(UNIT_TOKEN.sub(' ', name or '')))
HANGUL = re.compile(r'[가-힣]')
BASE_RANGE = (1, 12)


def _amount_missing(row):
    parsed = resolve_catalog_quantity(row)
    return parsed['kind'] not in {'numeric', 'qualitative'} and not (row.get('amount_text') or '').strip()


def request_for(original, base_verified):
    """The supplement asked for one recipe, or None when the source already has everything.
    base_verified: True when the recorded base servings is confirmed by the source (servings.resolve)."""
    rows = original.get('ingredients') or []
    missing = [r['key'] for r in rows if r.get('key') and _amount_missing(r)]
    foreign = [r['key'] for r in rows if r.get('key') and foreign_name(r.get('name'))]
    if base_verified and not missing and not foreign:
        return None
    return {'recipe_id': original['recipe_id'], 'base_servings_missing': not base_verified,
            'amount_missing_keys': missing, 'needs_korean_name_keys': foreign}


def _amount_ok(text):
    """(parsed, None) for an acceptable estimated amount, else (None, reason)."""
    if FORBIDDEN_WORDS.search(text):
        return None, 'NOT_AN_AMOUNT'
    parsed = parse_quantity(text)
    if parsed['kind'] == 'qualitative':
        return parsed, None
    if parsed['kind'] != 'numeric' or parsed['quantity'] is None:
        return None, 'NOT_NUMERIC'
    limit = MAX_BY_UNIT.get(parsed['unit'])
    if limit is None:
        return None, 'UNKNOWN_UNIT'
    if parsed['quantity'] <= 0 or parsed['quantity'] > limit:
        return None, 'OUT_OF_RANGE'
    return parsed, None


def check(supplement, original, extras=(), base_verified=False, user_base=False):
    """Validated estimates for one recipe.
    extras: (key, amount_text) of extra ingredients the same call added from the source steps.
    Returns {'base': {...}|None, 'amounts': {key: {...}}, 'names': {key: name}, 'rejected': [...]}."""
    out = {'base': None, 'amounts': {}, 'names': {}, 'rejected': []}
    if supplement is None:
        return out
    rows = {r['key']: r for r in original.get('ingredients') or [] if r.get('key')}
    missing = {k for k, r in rows.items() if _amount_missing(r)}
    missing |= {k for k, amount in extras if not (amount or '').strip()}
    names = {k: r.get('name') or '' for k, r in rows.items()}
    if supplement.base_servings is not None:
        if base_verified or user_base:
            out['rejected'].append({'field': 'base_servings', 'reason': 'SOURCE_OR_USER_VALUE_EXISTS'})
        elif BASE_RANGE[0] <= supplement.base_servings <= BASE_RANGE[1]:
            out['base'] = {'value': Decimal(supplement.base_servings), 'origin': 'estimated',
                           'reason': (supplement.base_servings_reason or '').strip()[:160] or None}
        else:
            out['rejected'].append({'field': 'base_servings', 'reason': 'OUT_OF_RANGE'})
    for item in supplement.amounts:
        if item.key not in missing:
            out['rejected'].append({'field': 'amount', 'key': item.key, 'reason': 'SOURCE_AMOUNT_EXISTS_OR_UNKNOWN_KEY'})
            continue
        if item.key in out['amounts']:
            continue
        parsed, why = _amount_ok(item.amount_text.strip())
        if why:
            out['rejected'].append({'field': 'amount', 'key': item.key, 'reason': why, 'value': item.amount_text[:40]})
            continue
        out['amounts'][item.key] = {'amount_text': ' '.join(item.amount_text.split()), 'kind': parsed['kind'],
                                    'origin': 'estimated', 'reason': item.reason.strip()[:160]}
    for item in supplement.korean_names:
        name = ' '.join(item.name_ko.split())
        original_name = names.get(item.key)
        if original_name is None or not foreign_name(original_name):
            out['rejected'].append({'field': 'korean_name', 'key': item.key, 'reason': 'NOT_REQUESTED'})
            continue
        if not HANGUL.search(name) or re.search(r'\d', name) or len(name) > 20:
            out['rejected'].append({'field': 'korean_name', 'key': item.key, 'reason': 'NOT_A_KOREAN_NAME'})
            continue
        out['names'][item.key] = name
    return out

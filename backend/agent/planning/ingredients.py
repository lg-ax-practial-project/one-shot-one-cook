"""STEP 5-B B07: load-time normalization of catalog ingredient rows. The DB is never changed.

Rows imported from public recipe exports keep artefacts of the original single-line ingredient text:
- a group header glued into a name: "빵가루 4g[크루퉁]파슬리다진것" with amount "2g"
- a qualitative amount glued into the name with no amount: "소금 적당량", "소금적당량"
- the amount in the name and a parenthetical in the amount: name "밥 180g", amount "1컵"
- a description in the amount column: "파프리카" / "빨강, 노랑, 청색", "레몬즙" / "또는 식초"

Every rule here is general (no recipe ids). The original row text is kept in source_name / source_amount_text,
and a split row records split_from, so a task that references the original key can be re-linked by name.
"""
import re
from copy import deepcopy

from .dependencies import clean_name
from .quantity import parse_quantity

QUALITATIVE = r'적당량|약간|조금|소량|한\s*꼬집|두\s*꼬집|취향껏|기호에\s*따라|취향에\s*따라|적당히'
GLUED_QUALITATIVE = re.compile(rf'^(?P<name>.+?)\s*(?P<amount>{QUALITATIVE})$')
NAME_AMOUNT = re.compile(r'^(?P<name>.*?[가-힣A-Za-z)])\s*(?P<amount>\d[\d./½⅓⅔¼¾]*\s*(?:g|kg|ml|mL|L|l|cc|개|큰술|작은술|컵|T|t|장|쪽|뿌리|대|줌|마리|모)?)$')
MISSING_MARK = re.compile(r'없음|미기재|미상|명시')  # the source already says the amount is missing: keep the row
HEADER = re.compile(r'^(?P<before>.*?)\[(?P<group>[^\]]{1,20})\](?P<after>.*)$')


def _amount_like(text):
    text = (text or '').strip()
    return bool(text) and parse_quantity(text)['kind'] != 'unknown'


def _clean(row, name, amount):
    row['name'] = name.strip()
    row['amount_text'] = amount.strip()
    return row


def normalize_ingredients(rows):
    """(new rows, changes). Keys of existing rows are kept; a split adds '<key>-a' for the part before the header."""
    out, changes, group_override = [], [], {}
    for raw in rows:
        row = deepcopy(raw)
        name, amount = (row.get('name') or '').strip(), (row.get('amount_text') or '').strip()
        base_group = row.get('group')
        if base_group in group_override:
            row['group'] = group_override[base_group]
        header = HEADER.match(name)
        if header and header['after'].strip():
            before = header['before'].strip()
            found = NAME_AMOUNT.match(before)
            if before:
                first = {'key': row['key'] + '-a', 'name': found['name'] if found else before,
                         'amount_text': found['amount'] if found else '', 'group': row.get('group'),
                         'split_from': row['key'], 'source_name': name, 'source_amount_text': amount}
                out.append({k: v for k, v in first.items() if v is not None})
            group_override[base_group] = header['group'].strip()
            row['group'] = header['group'].strip()
            row['source_name'], row['source_amount_text'] = name, amount
            name = header['after'].strip()
            changes.append({'key': row['key'], 'rule': 'GROUP_HEADER_SPLIT', 'from': raw.get('name'), 'group': row['group']})
        glued = GLUED_QUALITATIVE.match(name)
        if glued and not amount:
            row.setdefault('source_name', raw.get('name'))
            name, amount = glued['name'], glued['amount']
            changes.append({'key': row['key'], 'rule': 'QUALITATIVE_IN_NAME', 'from': raw.get('name')})
        in_name = NAME_AMOUNT.match(name)
        if in_name and _amount_like(in_name['amount']):
            row.setdefault('source_name', raw.get('name'))
            if amount:
                row['amount_note'] = amount
                row.setdefault('source_amount_text', raw.get('amount_text'))
            name, amount = in_name['name'], in_name['amount']
            changes.append({'key': row['key'], 'rule': 'AMOUNT_IN_NAME', 'from': raw.get('name')})
        elif (amount and not _amount_like(amount) and not re.search(r'\d', amount) and not re.search(QUALITATIVE, amount)
              and not MISSING_MARK.search(amount)):
            # "빨강, 노랑, 청색", "또는 식초": a description, not an amount. The amount is missing in the source.
            row['amount_note'] = amount
            row.setdefault('source_amount_text', raw.get('amount_text'))
            amount = ''
            changes.append({'key': row['key'], 'rule': 'DESCRIPTION_IN_AMOUNT', 'from': raw.get('amount_text')})
        out.append(_clean(row, name, amount))
    return out, changes


def normalize_recipe(original):
    """A copy of the recipe with normalized ingredients, and the list of changes (empty when nothing changed)."""
    rows, changes = normalize_ingredients(original.get('ingredients') or [])
    if not changes:
        return original, []
    recipe = deepcopy(original)
    recipe['ingredients'] = rows
    return recipe, changes


def relink_split_keys(keys, text, rows, fallback_text=''):
    """A task that references a split row's original key: add the split-off part when the task text names it,
    and drop the original part when only the split-off part is named."""
    parts = {}
    for row in rows:
        if row.get('split_from'):
            parts.setdefault(row['split_from'], []).append(row)
    by_key = {row['key']: row for row in rows}
    out = []
    for key in keys:
        if key not in parts:
            out.append(key)
            continue
        own = clean_name(by_key.get(key, {}).get('name') or '')
        for words in (text, fallback_text):  # the task's own text first, then its source step
            named = [p['key'] for p in parts[key] if (clean_name(p['name']) or p['name']) in words]
            own_named = bool(own) and own in words
            if named or own_named:
                break
        out += named + ([key] if own_named or not named else [])
    return list(dict.fromkeys(out))

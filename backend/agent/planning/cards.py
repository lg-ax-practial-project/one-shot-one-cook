"""G2 step card fields (planning-step-card/v1): title and per-step ingredients. Code only.

The LLM only proposes a short title inside the existing structuring call; code validates it against the
task text and the source step and drops it (None) on any doubt. Amounts never come from the LLM: they are
the source step amount (split use) or the ingredient list amount on first use, scaled and formatted by
quantity.py. Reused ingredients and amounts without a source basis stay None. Display fields never change
plan readiness.
"""
import re

from .quantity import parse_quantity, scale_ingredient, TEMPLATE
from .schemas import Ingredient, StepIngredient

TITLE_MAX = 30
# Numbers, temperatures and safety verdicts belong to the instruction and the safety gate, never to a title.
TITLE_BANNED = re.compile(r'\d|℃|°|안전|익었|익음|완전히|속까지|살균|멸균')
SUFFIXES = sorted(['하기', '하며', '하고', '해서', '기', '를', '을', '은', '는', '과', '와', '에', '에서', '로', '으로', '의', '도',
                   '하게', '히', '게'], key=len, reverse=True)
NO_AMOUNT = re.compile(r'없음|미기재|명시\s*없|분량\s*없|미상|모름')
QUALITATIVE = r'약간|적당량|적당히|조금|한\s*꼬집|두\s*꼬집|한\s*줌|취향껏|기호에\s*맞게'
UNIT = (r'큰술|작은술|숟가락|스푼|티스푼|컵|kg|g|mL|ml|L|l|cc|개|쪽|장|줌|모|마리|대|알|봉지|봉|캔|공기|포기|뿌리|송이|'
        r'T|t|Ts|ts|tsp|tbsp|cup')
AMOUNT = re.compile(r'\s*(?:은|는|을|를|과|와|도|만)?\s*(?:(?P<num>(?:약\s*)?\d+(?:\.\d+)?(?:\s*/\s*\d+)?\s*(?:' + UNIT + r'))'
                    r'|(?P<qual>' + QUALITATIVE + r'))')

FIXED_TITLES = {  # code-added tasks get code-owned titles
    'prepare-tools': '조리 도구 준비',
    'hygiene-initial': '손 씻고 칼·도마 소독',
    'safety-core-temperature': '속까지 익었는지 확인',
}


def _stem(token):
    for suffix in SUFFIXES:
        if token.endswith(suffix) and len(token) > len(suffix):
            return token[:-len(suffix)]
    return token


def valid_title(title, *texts):
    """The proposed title if every word is grounded in the task texts; otherwise None."""
    if not isinstance(title, str):
        return None
    clean = ' '.join(title.split())
    if not clean or len(clean) > TITLE_MAX or TITLE_BANNED.search(clean):
        return None
    hay = re.sub(r'\s+', '', ''.join(t for t in texts if t))
    tokens = re.findall(r'[가-힣A-Za-z]+', clean)
    if not tokens:
        return None
    for token in tokens:
        stem = _stem(token)
        if stem in hay or (len(stem) >= 2 and stem[:-1] in hay):
            continue
        return None  # an action or ingredient the task does not mention
    return clean


def fixed_title(local_id):
    if local_id in FIXED_TITLES:
        return FIXED_TITLES[local_id]
    if local_id.startswith('wash-'):
        return '칼·도마 세척'
    if local_id.endswith('-rest'):
        return '그대로 두기'
    return None


def amount_text(row, rendered=False):
    """Display text of a scaled/kept ingredient row, or None when the source gives no amount.
    rendered=True uses the exact value a reviewed instruction template renders (row['display'])."""
    text = ((row.get('display') if rendered else row.get('display_text') or row.get('display')) or '').strip()
    if not text or NO_AMOUNT.search(text):
        return None
    return text[:40]


def source_amount(name, source):
    """The amount quoted right after the ingredient name in the source step (split use), or None."""
    if not name or not source:
        return None
    for match in re.finditer(re.escape(name), source):
        found = AMOUNT.match(source, match.end())
        if found:
            return ' '.join((found['num'] or found['qual']).split())
    return None


def scaled_text(name, quoted, base, target):
    """Scale a quoted step amount with the same code as the ingredient list (quantity.py)."""
    parsed = parse_quantity(quoted)
    if parsed['kind'] != 'numeric':
        return quoted[:40]
    item = Ingredient(key='step', name=name, amount_text=quoted, quantity=parsed['quantity'], unit=parsed['unit'],
                      scale='linear')
    row, _ = scale_ingredient(item, base, target)
    return amount_text(row)


def generated_card(keys, rows, source, measured, base, target, split=frozenset()):
    """Per-step ingredients of a generated task. measured: keys whose full amount was already shown.
    split: keys the source divides with a step amount somewhere; a step without its own quote then shows no
    amount, because the list total would overlap the later split amounts."""
    items, basis = [], []
    for key in dict.fromkeys(keys):
        row = rows.get(key)
        if row is None:
            continue
        quoted = source_amount(row['name'], source)
        if quoted is not None:
            text, why = scaled_text(row['name'], quoted, base, target), 'SOURCE_STEP'
        elif key in split:
            text, why = None, 'SPLIT_IN_SOURCE'
        elif key not in measured:
            text, why = amount_text(row), 'INGREDIENT_LIST'
            why = why if text is not None else 'NO_SOURCE_AMOUNT'
        else:
            text, why = None, 'REUSED'
        items.append(StepIngredient(name=row['name'][:80], amount_text=text))
        basis.append({'key': key, 'basis': why})
    return items[:30], basis


def curated_card(instruction, ingredients, rows):
    """Per-step ingredients of a reviewed task: the ingredient templates its instruction references."""
    names = {i.key: i.name for i in ingredients}
    items = []
    for key in dict.fromkeys(TEMPLATE.findall(instruction)):
        if key in names:
            items.append(StepIngredient(name=names[key][:80], amount_text=amount_text(rows.get(key) or {}, rendered=True)))
    return items[:30]

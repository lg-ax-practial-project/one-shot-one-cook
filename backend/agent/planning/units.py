"""F04/F05 residual (12/18): English recipe units and doubled amounts in Korean display.

Display/parsing help only. Nothing here converts between volume and mass or guesses a density:
- tsp/tbsp/cup (any case, singular/plural, T/t) are the same spoons/cups in Korean words (작은술/큰술/컵);
- an amount written twice in two units ("6 OZ (170 g)", "1 cup (240 ml)") is one amount, never added up.
  For oz/lb the metric value the source itself wrote is used; otherwise the first (spoon/cup) value is kept;
- an amount glued to an English ingredient name ("APPLE 6 OZ (170 g)") is split off the name.
The source text is always kept by the caller (amount_text / source_name).
"""
import re
from decimal import Decimal

SPOON_UNITS = [
    (re.compile(r'^(?:tablespoons?|tbsps?|tbs|tbl)\.?$', re.I), '큰술'),
    (re.compile(r'^(?:teaspoons?|tsps?)\.?$', re.I), '작은술'),
    (re.compile(r'^cups?$', re.I), '컵'),
]
CASE_UNITS = {'T': '큰술', 'Ts': '큰술', 'TB': '큰술', 't': '작은술', 'ts': '작은술', 'C': '컵'}
METRIC = {'g': 'g', 'gram': 'g', 'grams': 'g', 'kg': 'kg', 'ml': 'mL', 'mL': 'mL', 'l': 'L', 'L': 'L', 'cc': 'mL'}
IMPERIAL = re.compile(r'^(?:oz|ounces?|lbs?|pounds?)\.?$', re.I)
NUMBER = r'(?:\d+(?:\.\d+)?(?:\s*/\s*\d+)?(?:\s+\d+\s*/\s*\d+)?(?:\s*[¼½¾⅓⅔⅛])?|[¼½¾⅓⅔⅛])'
QUANTITY = re.compile(rf'^\s*(약\s*)?({NUMBER})\s*([A-Za-z가-힣]+\.?)\s*$')
DOUBLED = re.compile(rf'^\s*(약\s*)?({NUMBER})\s*([A-Za-z가-힣]+\.?)\s*[(\[]\s*(?:약\s*)?({NUMBER})\s*([A-Za-z가-힣]+\.?)\s*[)\]]\s*$')
TRAILING_AMOUNT = re.compile(rf'^(?P<name>.*?[A-Za-z가-힣)])\s+(?P<amount>{NUMBER}\s*[A-Za-z]+\.?(?:\s*[(\[][^()\[\]]*[)\]])?)\s*$')


def korean_unit(unit):
    """작은술/큰술/컵/g/kg/mL/L for an English spoon, cup or metric unit; the unit itself otherwise."""
    if unit is None:
        return None
    unit = unit.strip()
    if unit in CASE_UNITS:
        return CASE_UNITS[unit]
    for pattern, name in SPOON_UNITS:
        if pattern.match(unit):
            return name
    return METRIC.get(unit, METRIC.get(unit.lower(), unit))


def _one(number, unit, approx=''):
    number = re.sub(r'\s+', ' ', number.strip())
    unit = korean_unit(unit.rstrip('.'))
    return f"{'약 ' if approx else ''}{number}{unit}"


def normalize_amount(text):
    """The amount in Korean units, one value only. Unchanged when no rule applies (never guessed)."""
    if not text or not text.strip():
        return text
    doubled = DOUBLED.match(text)
    if doubled:
        approx, first, first_unit, second, second_unit = doubled.groups()
        if IMPERIAL.match(first_unit.rstrip('.')) and korean_unit(second_unit.rstrip('.')) in {'g', 'kg', 'mL', 'L'}:
            return _one(second, second_unit, approx)
        if korean_unit(first_unit.rstrip('.')) != first_unit.rstrip('.') or first_unit in {'g', 'kg', 'ml', 'mL', 'L'}:
            return _one(first, first_unit, approx)
        return text
    single = QUANTITY.match(text)
    if single:
        approx, number, unit = single.groups()
        if korean_unit(unit.rstrip('.')) != unit.rstrip('.'):
            return _one(number, unit, approx)
        if re.match(r'^(?:lbs?|pounds?)\.?$', unit, re.I):
            grams = _value(number) * Decimal('453.59237')  # 1 lb is defined as 453.59237 g (mass to mass, no density)
            return f'약 {grams.quantize(Decimal(1))}g'
        if re.match(r'^(?:oz|ounces?)\.?$', unit, re.I):
            return f"{'약 ' if approx else ''}{re.sub(r'\s+', ' ', number.strip())}온스"  # weight or fluid: not converted
    return text


def _value(number):
    glyphs = {'¼': '1/4', '½': '1/2', '¾': '3/4', '⅓': '1/3', '⅔': '2/3', '⅛': '1/8'}
    total = Decimal(0)
    for part in re.findall(r'\d+(?:\.\d+)?\s*/\s*\d+|\d+(?:\.\d+)?|[¼½¾⅓⅔⅛]', number):
        part = glyphs.get(part, part)
        if '/' in part:
            top, bottom = part.split('/')
            total += Decimal(top.strip()) / Decimal(bottom.strip())
        else:
            total += Decimal(part)
    return total


def split_name_amount(name, amount_text):
    """(name, amount_text): an amount written inside an English name moves to the amount when none is given."""
    if (amount_text or '').strip() or not name:
        return name, amount_text
    found = TRAILING_AMOUNT.match(name.strip())
    if not found or not re.search(r'[A-Za-z]{2,}', found['name']):
        return name, amount_text
    amount = found['amount'].strip()
    unit = re.search(r'[A-Za-z]+', amount)
    if not unit or not (IMPERIAL.match(unit[0]) or korean_unit(unit[0]) != unit[0]):
        return name, amount_text
    return found['name'].strip(), amount


def clean_ingredient(name, amount_text):
    """Split + normalize for a recipe snapshot row. Returns (name, amount_text, changed)."""
    new_name, amount = split_name_amount(name, amount_text)
    normalized = normalize_amount(amount) if amount else amount
    return new_name, normalized or '', (new_name, normalized or '') != (name, amount_text or '')

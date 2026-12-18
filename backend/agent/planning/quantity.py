"""Pure, decimal quantity calculations; no density or ingredient-size guesses."""
import re
from fractions import Fraction
from decimal import Decimal, InvalidOperation, localcontext

from .schemas import Ingredient

UNITS = {"g": "g", "kg": "kg", "ml": "mL", "l": "L", "큰술": "큰술", "작은술": "작은술", "개": "개", "컵": "컵"}
FRACTION_CHARS = {"¼": (1, 4), "½": (1, 2), "¾": (3, 4), "⅓": (1, 3), "⅔": (2, 3)}
PATTERN = re.compile(
    r"^\s*(?:약\s*)?(?:(?:(\d+)\s*[과와]\s*)?(\d+(?:\.\d+)?)(?:\s*/\s*(\d+))?"
    r"|(?:(\d+)\s*[과와]?\s*)?([¼½¾⅓⅔]))\s*([^\d\s/¼½¾⅓⅔]+)?\s*$"
)
TEMPLATE = re.compile(r"\{([^{}]+)\}")
# Native Korean counts written as words ("한 꼬집", "두 개"). Only a fixed number word followed by a
# known counting unit is read as a number; any other wording stays unparsed and is never guessed.
NATIVE_NUMBERS = {"한": 1, "두": 2, "세": 3, "석": 3, "네": 4, "넉": 4, "다섯": 5}
NATIVE_UNITS = {"꼬집", "줌", "개", "컵", "큰술", "작은술", "숟가락", "스푼", "공기", "장", "쪽", "톨", "알", "모", "마리", "대", "봉", "봉지", "캔", "토막",
                "통", "팩", "줄기", "조각", "단", "줄", "덩이", "덩어리", "잎", "송이", "뿌리", "포기", "병"}
NATIVE = re.compile(r"^\s*(다섯|한|두|세|석|네|넉)\s*([가-힣]+)\s*$")


# STEP 5-B B08: normal qualitative amounts of the source ("한 꼬집", "기호에 따라") are not missing quantities.
QUALITATIVE_TEXT = re.compile(r"소량|적당히|약간씩|조금씩|(?:기호|취향)에\s*따라(?:\s*적당량)?")


def parse_quantity(text: str) -> dict:
    result = {"amount_text": text, "quantity": None, "unit": None, "kind": "unknown"}
    if text.strip() in {"적당량", "약간", "조금", "취향껏"} or QUALITATIVE_TEXT.fullmatch(text.strip()):
        return {**result, "kind": "qualitative"}
    if text.strip().startswith("각"):
        return {**result, "kind": "ambiguous"}
    from .units import normalize_amount
    text = normalize_amount(text) or text  # 12/18: "1/2 TSP" -> "1/2작은술", "6 OZ (170 g)" -> "170g" (one amount)
    native = NATIVE.fullmatch(text)
    if native and native[2] in NATIVE_UNITS:
        return {**result, "quantity": Decimal(NATIVE_NUMBERS[native[1]]), "unit": UNITS.get(native[2], native[2]), "kind": "numeric"}
    match = PATTERN.fullmatch(text)
    if not match:
        return result
    try:
        whole, numerator, denominator, glyph_whole, glyph, unit = match.groups()
        with localcontext() as ctx:
            ctx.prec = 28
            if glyph:
                numerator, denominator = FRACTION_CHARS[glyph]
                whole = glyph_whole
            if whole and not denominator:
                return result
            value = Decimal(numerator)
            if denominator:
                value /= Decimal(denominator)
            if whole:
                value += Decimal(whole)
    except (InvalidOperation, ZeroDivisionError):
        return result
    return {**result, "quantity": value, "unit": UNITS.get((unit or "").lower(), unit), "kind": "numeric"}


def resolve_catalog_quantity(raw: dict) -> dict:
    """Use a reviewed catalog quantity pair, falling back to the preserved text."""
    amount_text = raw.get("amount_text") or ""
    amount, unit = raw.get("amount"), raw.get("unit")
    if raw.get("amount_verified") is True and type(amount) in (int, float) and isinstance(unit, str):
        value = Decimal(str(amount))
        unit = unit.strip()
        if value.is_finite() and value > 0 and re.fullmatch(r"[^\d\s/]+", unit):
            return {"amount_text": amount_text, "quantity": value,
                    "unit": UNITS.get(unit.lower(), unit), "kind": "numeric"}
    return parse_quantity(amount_text)


def convert_unit(value: Decimal, source: str, target: str) -> Decimal:
    units = {"g": ("mass", Decimal(1)), "kg": ("mass", Decimal(1000)),
             "mL": ("volume", Decimal(1)), "L": ("volume", Decimal(1000))}
    if source == target:
        return value
    if source not in units or target not in units or units[source][0] != units[target][0]:
        raise ValueError("unsupported unit conversion")
    return value * units[source][1] / units[target][1]


def display(value: Decimal | None, unit: str | None, fallback: str = "") -> str:
    if value is None:
        return fallback
    return format(value.normalize(), "f") + (unit or "")


FRACTIONS = {Decimal("0.25"): "¼", Decimal("0.5"): "½", Decimal("0.75"): "¾",
             Decimal("0.125"): "⅛", Decimal("0.375"): "⅜", Decimal("0.625"): "⅝", Decimal("0.875"): "⅞"}
THIRDS = {Decimal(1) / Decimal(3): "⅓", Decimal(2) / Decimal(3): "⅔"}
COUNT_UNITS = {"꼬집", "톨", "토막", "스푼", "개", "큰술", "작은술", "컵", "공기", "장", "쪽", "줌", "모", "마리", "대", "알", "봉", "봉지", "캔", "숟가락", "T", "t", "Ts", "ts", "tsp", "tbsp", "cup", "Tbsp",
               "통", "팩", "줄기", "조각", "단", "줄", "덩이", "덩어리", "잎", "송이", "뿌리", "포기", "병"}


def display_text(value: Decimal | None, unit: str | None, fallback: str = "") -> str:
    """Human display only. The exact Decimal stays in adjusted_quantity."""
    if value is None:
        return fallback
    whole = int(value)
    rest = value - whole
    glyph = FRACTIONS.get(rest.normalize()) if rest else ""
    if rest and glyph is None:
        glyph = next((g for f, g in THIRDS.items() if abs(rest - f) < Decimal("0.0000001")), None)
    if (unit in COUNT_UNITS or unit is None) and rest and glyph:
        return (str(whole) if whole else "") + glyph + (unit or "")
    if (unit in COUNT_UNITS or unit is None) and rest:
        # F26: an exact small fraction of a counted item (¼개 for 4 servings -> 1/16개 for 1) stays exact;
        # rounding it to "약 0.1개" changed the amount without any basis.
        exact = Fraction(rest).limit_denominator(16)
        if exact.denominator <= 16 and abs(Decimal(exact.numerator) / Decimal(exact.denominator) - rest) < Decimal("0.0000001"):
            fraction = f"{exact.numerator}/{exact.denominator}"
            return (f"{whole}과 {fraction}" if whole else fraction) + (unit or "")
    if rest and len(format(value.normalize(), "f").split(".")[-1]) > 3:
        rounded = value.quantize(Decimal("0.1"))
        if value > 0 and rounded == 0:
            # 12/18: a positive amount never reads as 0 ("소금 약 0작은술"): a counted spoon/cup below ⅛ says so,
            # anything else keeps two significant digits.
            if unit in COUNT_UNITS and value < Decimal("0.125"):
                return "⅛" + (unit or "") + " 미만"
            return "약 " + format(value.quantize(Decimal("0.01")) or value.quantize(Decimal("0.001")), "f").rstrip("0") + (unit or "")
        return "약 " + format(rounded.normalize(), "f") + (unit or "")
    return format(value.normalize(), "f") + (unit or "")


def approx_prefix(amount_text: str, shown: str) -> str:
    """An approximate source amount ("약 500g") stays visibly approximate after scaling."""
    return "약 " + shown if amount_text.strip().startswith("약") and shown and not shown.startswith("약") else shown


def scale_ingredient(ingredient: Ingredient, base: Decimal | None, target: int) -> tuple[dict, dict]:
    if target <= 0 or (base is not None and base <= 0):
        raise ValueError("servings must be positive")
    parsed = parse_quantity(ingredient.amount_text)
    original = ingredient.quantity if ingredient.quantity is not None else parsed["quantity"]
    unit = ingredient.unit or parsed["unit"]
    factor = Decimal(target) / base if base else None
    adjusted = original
    calculable = ingredient.scale is not None and (ingredient.scale != "linear" or (factor is not None and original is not None))
    if ingredient.scale == "linear" and calculable:
        adjusted = original * factor
    if ingredient.scale == "qualitative":
        adjusted = None
    row = {**ingredient.model_dump(), "original_quantity": original, "adjusted_quantity": adjusted,
           "unit": unit, "display": display(adjusted, unit, ingredient.amount_text),
           "display_text": approx_prefix(ingredient.amount_text, display_text(adjusted, unit, ingredient.amount_text)),
           "calculable": calculable}
    trace = {"ingredient_key": ingredient.key, "base_servings": base, "target_servings": target,
             "scale": ingredient.scale, "scale_factor": factor, "original_quantity": original,
             "adjusted_quantity": adjusted, "amount_text": ingredient.amount_text}
    return row, trace


def render_instruction(instruction: str, ingredients: dict[str, dict]) -> str:
    def replace(match):
        key = match[1]
        row = ingredients.get(key)
        if row is None or not row["display"] or not row["calculable"]:
            raise ValueError("invalid or unresolved ingredient reference")
        return row["display"]
    rendered = TEMPLATE.sub(replace, instruction)
    if "{" in rendered or "}" in rendered:
        raise ValueError("malformed quantity template")
    return rendered

from copy import deepcopy
from decimal import Decimal

import pytest

from agent.planning.quantity import convert_unit, parse_quantity, render_instruction, scale_ingredient
from agent.planning.schemas import Ingredient


@pytest.mark.parametrize("text,value,unit,kind", [
    ("200g", "200", "g", "numeric"), ("0.5kg", "0.5", "kg", "numeric"),
    ("1/2큰술", "0.5", "큰술", "numeric"), ("2 개", "2", "개", "numeric"),
    ("3 ML", "3", "mL", "numeric"), ("0g", "0", "g", "numeric"),
    ("적당량", None, None, "qualitative"), ("각 2g", None, None, "ambiguous"),
    ("", None, None, "unknown"), ("1/0g", None, None, "unknown"),
    ("약 20g", "20", "g", "numeric"), ("-2g", None, None, "unknown"),
    ("1과1/2컵", "1.5", "컵", "numeric"), ("2와 1/2큰술", "2.5", "큰술", "numeric"),
    ("½개", "0.5", "개", "numeric"), ("1과½큰술", "1.5", "큰술", "numeric"),
    ("1½큰술", "1.5", "큰술", "numeric"), ("1과1/0컵", None, None, "unknown"),
])
def test_parse(text, value, unit, kind):
    parsed = parse_quantity(text)
    assert parsed == {"amount_text": text, "quantity": Decimal(value) if value is not None else None,
                      "unit": unit, "kind": kind}


@pytest.mark.parametrize("source,target,value", [("kg", "g", "500"), ("L", "mL", "500"), ("g", "kg", "0.0005")])
def test_convert(source, target, value):
    assert convert_unit(Decimal("0.5"), source, target) == Decimal(value)


@pytest.mark.parametrize("source,target", [("g", "큰술"), ("g", "개"), ("g", "mL")])
def test_no_guess_conversion(source, target):
    with pytest.raises(ValueError):
        convert_unit(Decimal(1), source, target)


@pytest.mark.parametrize("scale,expected", [("linear", Decimal(200)), ("fixed", Decimal(100)), ("qualitative", None), (None, Decimal(100))])
def test_scale_and_preservation(scale, expected):
    ingredient = Ingredient(key="i", name="재료", amount_text="100g", scale=scale)
    before = deepcopy(ingredient)
    row, trace = scale_ingredient(ingredient, Decimal(2), 4)
    assert row["adjusted_quantity"] == expected
    assert trace["scale_factor"] == 2
    assert ingredient == before and row["amount_text"] == "100g"


def test_missing_base():
    row, trace = scale_ingredient(Ingredient(key="i", name="재료", amount_text="100g", scale="linear"), None, 2)
    assert not row["calculable"] and trace["scale_factor"] is None


@pytest.mark.parametrize("base,target", [(Decimal(0), 2), (Decimal(-1), 2), (Decimal(2), 0)])
def test_bad_servings(base, target):
    with pytest.raises(ValueError):
        scale_ingredient(Ingredient(key="i", name="재료"), base, target)


def test_template():
    row, _ = scale_ingredient(Ingredient(key="ing-1", name="감자", amount_text="100g", scale="linear"), Decimal(2), 4)
    assert render_instruction("감자 {ing-1}을 준비해주세요.", {"ing-1": row}) == "감자 200g을 준비해주세요."
    with pytest.raises(ValueError):
        render_instruction("{missing}", {"ing-1": row})
    with pytest.raises(ValueError):
        render_instruction("{ing-1}", {"ing-1": {**row, "display": ""}})

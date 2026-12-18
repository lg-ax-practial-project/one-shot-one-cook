"""TASK 7 (12/18): English units and doubled amounts in Korean display; no positive amount shown as 0."""
from decimal import Decimal

import pytest

from agent.planning.quantity import display_text, parse_quantity, scale_ingredient
from agent.planning.schemas import Ingredient
from agent.planning.units import clean_ingredient, normalize_amount
from agent.recognition.external_recipe import ingredient_row


@pytest.mark.parametrize('name,amount,expected', [
    ('APPLE 6 OZ (170 g)', '', ('APPLE', '170g')),
    ('CHICKEN THIGHS 1 ½ LB (680 g)', '', ('CHICKEN THIGHS', '680g')),
    ('소금', '1/2 TSP', ('소금', '1/2작은술')),
    ('식용유', '0.25TBSP', ('식용유', '0.25큰술')),
    ('물', '1 cup (240 ml)', ('물', '1컵')),
    ('butter', '3 tablespoons', ('butter', '3큰술')),
    ('salt', '1 t', ('salt', '1작은술')),
    ('flour', '2 T', ('flour', '2큰술')),
    ('beef', '1 lb', ('beef', '약 454g')),
    ('밀가루', '100g', ('밀가루', '100g')),
    ('양파', '1개', ('양파', '1개')),
])
def test_names_and_units_are_split_and_written_in_korean(name, amount, expected):
    assert clean_ingredient(name, amount)[:2] == expected


def test_doubled_amount_is_one_amount_never_added():
    parsed = parse_quantity('6 OZ (170 g)')
    assert parsed['quantity'] == Decimal(170) and parsed['unit'] == 'g'
    assert parsed['amount_text'] == '6 OZ (170 g)'  # the source text is kept
    assert normalize_amount('1 cup (240 ml)') == '1컵'


def test_positive_amount_never_reads_zero_and_fractions_are_readable():
    assert display_text(Decimal('0.25'), '큰술') == '¼큰술'
    assert display_text(Decimal(1) / Decimal(32), '작은술') == '⅛작은술 미만'
    assert display_text(Decimal('0.0123'), 'g') == '약 0.01g'
    assert display_text(Decimal('1.5'), '컵') == '1½컵'


@pytest.mark.parametrize('target,text', [(4, '1작은술'), (1, '¼작은술'), (2, '½작은술')])
def test_scaled_english_spoon_amounts_stay_consistent(target, text):
    item = Ingredient(key='salt', name='소금', amount_text='1/2 TSP', scale='linear',
                      quantity=parse_quantity('1/2 TSP')['quantity'], unit=parse_quantity('1/2 TSP')['unit'])
    row, _ = scale_ingredient(item, Decimal(2), target)
    assert row['display_text'] == text and 'TSP' not in row['display_text'] and row['amount_text'] == '1/2 TSP'


def test_external_snapshot_row_keeps_the_page_text():
    row = ingredient_row(1, 'APPLE 6 OZ (170 g)', '', '외부 원문 재료')
    assert row == {'key': 'ing-1', 'name': 'APPLE', 'amount_text': '170g', 'group': '외부 원문 재료',
                   'source_name': 'APPLE 6 OZ (170 g)', 'source_amount_text': ''}
    assert ingredient_row(2, '양파', '1개', 'x') == {'key': 'ing-2', 'name': '양파', 'amount_text': '1개', 'group': 'x'}

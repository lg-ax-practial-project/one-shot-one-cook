"""STEP 5 TASK 2: exact servings scaling for the representative recipes and readable amounts.
Replay only (no paid call). Bases are the user-confirmed ones; unconfirmed DB numbers are never used."""
from decimal import Decimal
import json
from pathlib import Path

import pytest

from agent.planning.quantity import display_text, parse_quantity
from agent.planning.servings import ANALYSIS_CACHE
from agent.tests.test_planning_phase2_servings import RECORDINGS, analysis, replay_plan  # noqa: F401

RECIPES = Path(__file__).resolve().parents[1] / 'planning' / 'evaluation' / 'data' / 'recipes'


@pytest.fixture(autouse=True)
def fresh_cache():
    ANALYSIS_CACHE.clear()
    yield
    ANALYSIS_CACHE.clear()


@pytest.mark.parametrize('text,quantity,unit', [
    ('한 꼬집', 1, '꼬집'), ('두 개', 2, '개'), ('한꼬집', 1, '꼬집'), ('넉 줌', 4, '줌'), ('다섯 쪽', 5, '쪽')])
def test_native_korean_counts_are_numbers(text, quantity, unit):
    parsed = parse_quantity(text)
    assert parsed['kind'] == 'numeric' and parsed['quantity'] == Decimal(quantity) and parsed['unit'] == unit


@pytest.mark.parametrize('text', ['세 가지', '한 번', '한 마음', '두어 개', '약간', '적당량', ''])
def test_other_words_are_never_guessed_as_numbers(text):
    assert parse_quantity(text)['quantity'] is None


@pytest.mark.parametrize('value,unit,shown', [
    ('0.125', '개', '⅛개'), ('0.125', '컵', '⅛컵'), ('1.375', '컵', '1⅜컵'), ('0.25', '꼬집', '¼꼬집'),
    ('2', '꼬집', '2꼬집'), ('17.5', 'g', '17.5g'), ('0.5', '개', '½개')])
def test_small_fractions_read_as_fractions(value, unit, shown):
    assert display_text(Decimal(value), unit) == shown


def snapshot(rid):
    return json.loads((RECIPES / f'{rid}.json').read_text(encoding='utf-8'))['recipe']


@pytest.mark.parametrize('rid,base', [('MF-8-v1', 4), ('maff-chicken-karaage-v1', 1)])
@pytest.mark.parametrize('servings', [1, 2, 4])
def test_confirmed_base_scales_every_numeric_amount_exactly(rid, base, servings):
    plan = replay_plan(rid, servings, base)
    rows = {x['key']: x for x in plan.ingredients}
    factor = Decimal(servings) / Decimal(base)
    numeric = 0
    for raw in snapshot(rid)['ingredients']:
        row = rows[raw['key']]
        parsed = parse_quantity(raw['amount_text'])
        if parsed['quantity'] is None:
            # Unparsed or qualitative source text is shown as written and never presented as scaled.
            assert row['adjusted_quantity'] is None and row['display_text'] == raw['amount_text']
            continue
        numeric += 1
        assert Decimal(str(row['adjusted_quantity'])) == parsed['quantity'] * factor
        assert row['display_text'] == display_text(parsed['quantity'] * factor, parsed['unit'])
    assert numeric >= 8
    summary = analysis(plan)['base_servings'][rid]
    assert summary['mode'] == 'USER_CONFIRMED' and summary['amounts_scaled'] is True
    assert summary['target_servings'] == servings


def test_pinch_follows_the_servings_once_the_base_is_confirmed():
    rows = {x['name']: x for x in replay_plan('maff-chicken-karaage-v1', 2, 1).ingredients}
    assert rows['소금']['display_text'] == '2꼬집' and rows['후추']['display_text'] == '2꼬집'


def test_unconfirmed_base_keeps_source_amounts_and_asks_once():
    from agent.planning.evaluation.recorder import ReplayProvider
    from agent.planning.evaluation.snapshot import SnapshotRepository
    from agent.planning.graph import run_planning
    from agent.planning.runtime import BudgetLimits, RequestRuntime
    rid = 'maff-chicken-karaage-v1'
    provider = ReplayProvider([RECORDINGS / 'final-20261211.jsonl'], 'gpt-6.1-terra', allow_loose=True)
    rt = RequestRuntime(llm=provider, limits=BudgetLimits(llm_calls=2, recipe_calls=2, evidence_calls=0, retries=0,
                                                          search_calls=0, extract_calls=0, documents=0))
    req = {'recipe_ids': [rid], 'servings': 2, 'preferences': {}, 'appliance_ids': [], 'guide_mode': 'detailed',
           'auto_generate': True, 'base_servings': {}}
    plan, _ = run_planning(req, repository=SnapshotRepository(), runtime=rt)
    rows = {x['name']: x for x in plan.ingredients}
    assert rows['닭다리살']['display_text'] == '150g' and rows['소금']['display_text'] == '1꼬집'
    summary = analysis(plan)['base_servings'][rid]
    assert summary['mode'] == 'KEEP_ORIGINAL' and summary['amounts_scaled'] is False
    assert summary['recorded_candidate'] == '1'
    questions = [n for n in analysis(plan)['notices'] if n['code'] == 'SERVINGS_KEPT_ORIGINAL']
    assert len(questions) == 1 and '1인분' in questions[0]['message']

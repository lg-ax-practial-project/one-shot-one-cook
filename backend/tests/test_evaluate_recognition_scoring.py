"""v3 TASK 11.3: the 0/22 vs 16/22 discrepancy was exact-ID scoring of v1 answers against v2/v3 candidates.
The expected answers are unchanged; IDs are compared by recipe family."""
import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'evaluate_recognition_cases.py'
spec = importlib.util.spec_from_file_location('evaluate_recognition_cases', SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def row(case, ids):
    return {'case_id': case, 'actual_action': 'CANDIDATES', 'expected_action': 'CANDIDATES', 'input_kind': 'INGREDIENTS',
            'latency_sec': 1.0, 'top': [{'recipe_id': i, 'matched': [], 'missing_core_count': 0} for i in ids]}


CASES = [
    {'case_id': 'independent-01', 'acceptable_recipe_ids': ['MF-233-v1'], 'forbidden_recipe_ids': ['MF-45-v1'],
     'confirmed_ingredients': ['닭다리살']},
    {'case_id': 'independent-03', 'acceptable_recipe_ids': ['maff-chicken-karaage-v1'], 'forbidden_recipe_ids': ['FS-2959-v1'],
     'confirmed_ingredients': ['닭']},
    {'case_id': 'independent-04', 'acceptable_recipe_ids': ['MF-8-v1'], 'forbidden_recipe_ids': [],
     'confirmed_ingredients': ['감자']},
]


def test_family_scoring_counts_newer_versions_and_forbidden_families():
    results = [row('independent-01', ['MF-233-v2']), row('independent-03', ['maff-chicken-karaage-v2']),
               row('independent-04', ['MF-1-v2', 'MF-8-v3'])]
    m = module.metrics(results, CASES)
    assert m['top1_accuracy']['num'] == 2 and m['top3_any_hit']['num'] == 3
    assert m['scoring_basis'].startswith('RECIPE_FAMILY')
    m = module.metrics([row('independent-01', ['MF-45-v2'])], CASES[:1])
    assert m['hard_violation_cases']['num'] == 1  # a newer version of a forbidden recipe is still forbidden


def test_family_never_merges_different_recipes():
    assert module.family('MF-8-v3') == 'MF-8' != module.family('MF-80-v1')
    assert module.family('maff-chicken-karaage-v2') == 'maff-chicken-karaage'

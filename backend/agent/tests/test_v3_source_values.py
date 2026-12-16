"""v3 TASK 7: a source temperature keeps its sign, unit and range in the final instruction check."""
import pytest

from agent.planning.autogen import grounded_free_text


def leftover(instruction, source):
    return grounded_free_text(instruction, [{'instruction': source}], 1)


@pytest.mark.parametrize('source,instruction,ok', [
    ('냉동실(-18℃)에서 하루 얼린다.', '냉동실 18℃에서 하루 얼리세요.', False),
    ('냉동실(-18℃)에서 하루 얼린다.', '냉동실 -18℃에서 하루 얼리세요.', True),
    ('냉동실(−18℃)에서 하루 얼린다.', '냉동실 -18℃에서 하루 얼리세요.', True),   # Unicode minus
    ('-20℃~-18℃에 보관한다.', '-20℃~-18℃에 보관하세요.', True),
    ('-20℃~-18℃에 보관한다.', '20℃~18℃에 보관하세요.', False),
    ('-20～-18℃에 보관한다.', '-20~-18℃에 보관하세요.', True),               # full-width tilde
    ('170℃ 기름에 튀긴다.', '170℃ 기름에 튀기세요.', True),
    ('170℃ 기름에 튀긴다.', '-170℃ 기름에 튀기세요.', False),
    ('170-180℃ 기름에 튀긴다.', '170-180℃ 기름에 튀기세요.', True),
    ('170℃ 기름에 튀긴다.', '17.0℃ 기름에 튀기세요.', False),
    ('3~4분 끓인다.', '3~4분 끓이세요.', True),
])
def test_temperature_sign_unit_range(source, instruction, ok):
    assert (not any(c.isdigit() for c in leftover(instruction, source))) is ok


def test_recipe_parser_scalar_keeps_the_sign():
    from agent.planning.llm.recipe_parser import scalar_in_quote
    assert scalar_in_quote(-18, '냉동실 −18℃에 둔다', 'degC')
    assert not scalar_in_quote(18, '냉동실 −18℃에 둔다', 'degC')
    assert not scalar_in_quote(18, '냉동실 -18℃에 둔다', 'degC')
    assert scalar_in_quote(170, '170℃ 기름', 'degC')


def test_negative_temperature_is_not_an_oven_setting():
    from agent.planning.appliance.guidance import TEMPERATURE
    assert [m[1] for m in TEMPERATURE.finditer('냉동실(-18℃)에 얼린 뒤 200℃ 오븐에 굽는다')] == ['200']
    assert [m[1] for m in TEMPERATURE.finditer('−18℃ 냉동')] == []


def _proposal_with(extra, step_text):
    from agent.planning.autogen_models import RecipeProposal
    from agent.planning.evaluation.snapshot import SnapshotRepository
    from agent.tests.test_planning_phase2_refinement import RID, recorded_proposal
    original = SnapshotRepository().get_original(RID)
    original = {**original, 'steps': [dict(s) for s in original['steps']]}
    original['steps'][0]['instruction'] = step_text
    data = recorded_proposal()
    data['extra_ingredients'] = [extra]
    return RecipeProposal.model_validate(data), original


@pytest.mark.parametrize('cited,expected', [('1큰술', '2컵'), ('2컵', '2컵'), ('3컵', '2컵')])
def test_extra_amount_follows_the_source_quote(cited, expected):
    from agent.planning.autogen import bind_source_supplements
    text = '냄비에 물 2컵과 간장 1큰술을 넣고 끓인다.'
    proposal, original = _proposal_with({'name': '물', 'step': 1, 'quote': text, 'amount_text': cited}, text)
    bound = bind_source_supplements(proposal, original)
    assert next(x for x in bound.extra_ingredients if x.name == '물').amount_text == expected


def test_qualitative_extra_keeps_no_amount():
    from agent.planning.autogen import bind_source_supplements
    text = '소금 약간과 물 2컵을 넣는다.'
    proposal, original = _proposal_with({'name': '소금', 'step': 1, 'quote': text, 'amount_text': '2컵'}, text)
    bound = bind_source_supplements(proposal, original)
    assert next(x for x in bound.extra_ingredients if x.name == '소금').amount_text is None


def test_stated_compound_amount_is_not_called_missing():
    from agent.planning.autogen import compose_recipe
    from agent.planning.autogen_models import RecipeProposal
    from agent.tests.test_autogen import original, proposal, request
    raw = original()
    raw['ingredients'][1]['amount_text'] = '1컵 120ml'
    raw['ingredients'][2]['amount_text'] = ''
    notes = compose_recipe(raw, RecipeProposal.model_validate(proposal()), request())[4]
    by_code = {n['code']: n['message'] for n in notes}
    assert '당근' in by_code['QUANTITY_NOT_NUMERIC'] and '감자' not in by_code['QUANTITY_NOT_NUMERIC']
    assert '감자(1컵 120ml)' in by_code['QUANTITY_KEPT_TEXT']

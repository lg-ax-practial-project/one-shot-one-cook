"""Hotfix v4 T2/T3: source quantities stay on the right ingredient, split steps read as different steps, source
temperatures are not masked, and the user view shows no internal "원문 미기재" notes."""
from agent.planning.autogen import bind_source_supplements, grounded_free_text
from agent.planning.autogen_models import RecipeProposal
from agent.tests.test_autogen import original, proposal
from playground.plan_view import ingredient_row, time_text


def curry_like():
    raw = original()
    raw['steps'] = [{'instruction': '쇠고기와 감자, 당근을 썰어 팬에 볶는다.'},
                    {'instruction': '카레는 찬물 2컵에 물을 조금씩 넣어가며 풀어놓는다.'},
                    {'instruction': '냄비에 물을 자작하게 붓고 끓이다가 그릇에 담는다.'}]
    data = proposal()
    data['tasks'][2]['source_step'] = 3
    data['tasks'].insert(2, {**data['tasks'][0], 'local_id': 'mix', 'source_step': 2, 'action': 'OTHER',
                             'instruction': '카레를 찬물에 풀어 두세요.', 'ingredient_keys': ['extra-1'],
                             'tools': ['그릇'], 'depends_on': ['cook']})
    data['tasks'][3]['depends_on'] = ['mix']
    data['extra_ingredients'] = [{'name': '찬물', 'step': 2, 'quote': '찬물 2컵', 'amount_text': '2컵'},
                                 {'name': '물', 'step': 3, 'quote': '물을 자작하게 붓고', 'amount_text': None}]
    return raw, data


def test_water_keeps_its_own_source_step_and_no_borrowed_amount():
    raw, data = curry_like()
    bound = bind_source_supplements(RecipeProposal.model_validate(data), raw)
    water = next(x for x in bound.extra_ingredients if x.name == '물')
    assert water.step == 3 and water.amount_text is None  # not "2컵" from 찬물 in step 2
    assert [x.name for x in bound.extra_ingredients].count('물') == 1


def test_water_found_only_by_code_skips_a_compound_the_model_listed():
    raw, data = curry_like()
    data['extra_ingredients'] = data['extra_ingredients'][:1]  # the model listed 찬물 only
    bound = bind_source_supplements(RecipeProposal.model_validate(data), raw)
    water = next(x for x in bound.extra_ingredients if x.name == '물')
    assert water.amount_text is None and '찬물' not in water.quote[:3]


def test_split_cut_tasks_get_their_own_titles():
    bound = bind_source_supplements(RecipeProposal.model_validate(proposal()), original())
    titles = {t.local_id: t.title for t in bound.tasks}
    assert titles['prep-veg'] == '감자·당근 손질하기' and titles['prep'] == '쇠고기 손질하기'


def test_source_temperature_is_a_grounded_span():
    steps = [{'instruction': '빵가루를 묻혀 170℃ 정도의 기름에서 튀긴다.'}]
    assert not any(c.isdigit() for c in grounded_free_text('170℃ 기름에서 튀기세요.', steps, 1))
    assert '180℃' in grounded_free_text('180℃ 기름에서 튀기세요.', steps, 1)  # not in the source: still flagged


def test_cut_and_heat_fallback_prep_is_not_a_copy_of_the_heating_task():
    from agent.planning.recovery import fallback, source_only_proposal
    raw = {'recipe_id': 'x', 'version': 1, 'ingredients': [{'key': 'i1', 'name': '도미살', 'amount_text': '30g'}],
           'steps': [{'instruction': '도미살을 썰어 소금으로 간을 하고 170℃ 기름에서 튀긴다.'}]}
    p, _, _ = fallback(source_only_proposal(raw), raw)
    prep = [t for t in p.tasks if t.action == 'PREP']
    cook = [t for t in p.tasks if t.action == 'COOK']
    assert prep and cook
    assert prep[0].instruction != cook[0].instruction and prep[0].title == '가열 전 손질하기'
    assert '170℃' in cook[0].instruction and '원문 수치 참고' not in cook[0].instruction


def test_user_ingredient_rows_have_no_internal_notes():
    rows = [ingredient_row(x) for x in [
        {'key': 'ing-1', 'name': '쇠고기', 'display_text': '200g', 'scale': 'linear', 'calculable': False},
        {'key': 'ing-9', 'name': '소금', 'display_text': '약간', 'scale': 'qualitative', 'calculable': True},
        {'key': 'extra-1', 'name': '버터', 'display_text': '', 'scale': 'qualitative', 'calculable': True},
        {'key': 'ing-11', 'name': '튀김용 기름', 'display_text': '원문에 분량 명시 없음', 'scale': 'qualitative'},
        {'key': 'ing-2', 'name': '카레', 'display_text': '', 'scale': 'qualitative'}]]
    assert rows[0]['분량'] == '200g' and rows[1] == {'재료': '소금', '분량': '약간', '인분 환산': '원문 표현'}
    # R03: never blank, never a number: a step-only ingredient and a name that says its use get their own words.
    assert rows[2]['분량'] == '조리 단계에서 안내' and rows[3]['분량'] == '튀김에 쓸 만큼'
    assert rows[4]['분량'] == '분량 확인 필요'  # a listed ingredient with no amount is not hidden
    assert not any('미기재' in r['분량'] or '명시' in r['분량'] for r in rows)
    assert time_text(None, {}) == '상태를 보고 진행'

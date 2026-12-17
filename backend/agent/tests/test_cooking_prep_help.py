"""Cooking knowledge questions and preparation help (K01~K29, Agent side). No paid API: fake providers only."""
from copy import deepcopy
from datetime import datetime, timezone

import pytest

from agent.cooking import prep_terms
from agent.cooking.dialogue import answer_question, classify, help_lookup
from agent.tests.fixtures.ready_plans.factory import build_test_case
from agent.tests.test_cooking_engine import start_task
from playground.cooking_adapter import CookingTestAdapter, TestClock


@pytest.fixture(autouse=True)
def graph_environment(monkeypatch):
    monkeypatch.setenv('APP_ENV', 'test');monkeypatch.setenv('COOKING_ENGINE', 'graph')


class FakeProvider:
    def __init__(self, answer='일반 답변이에요.', error=None):
        self.answer, self.error, self.calls = answer, error, []

    def ask(self, question, context):
        self.calls.append((question, context))
        if self.error:
            raise self.error
        return {'answer': self.answer, 'needs_photo': False, 'safety_concern': False}


class NoProvider:
    def ask(self, *a):
        raise AssertionError('LLM must not be called')


def help_row(help_id='dice', status='published', title='깍둑썰기', **extra):
    return {'help_id': help_id, 'version': 1, 'category': 'technique', 'title': title, 'aliases': [title],
            'description': f'{title}는 재료를 주사위 모양으로 고르게 써는 방법이에요. 보통 1~2cm 정도예요.',
            'steps': ['재료를 일정한 두께로 썰어요.', '방향을 바꿔 다시 같은 간격으로 썰어요.'],
            'tips': [{'label': '원샷 TIP!', 'text': '크기를 맞추면 고르게 익어요.'}],
            'image_refs': [], 'source': {'rights_status': 'unconfirmed'}, 'status': status, **extra}


def cooking(first_instruction=None, scenario='F3'):
    case = build_test_case(scenario)
    if first_instruction:
        case['plan']['plan']['cooking_tasks'][0]['instruction'] = first_instruction
    a = CookingTestAdapter(case, clock=TestClock(datetime(2026, 12, 5, tzinfo=timezone.utc)))
    a.start()
    key = a.state['tasks'][0]['task_id']
    start_task(a, key);a.clock.advance(30)
    return a, key


def ask(a, question, provider=None, help_rows=(), **extra):
    data = {**deepcopy(a.case), 'plan_version': a.state['plan_version'], 'state': deepcopy(a.state),
            'question': question, 'preparation_help': list(help_rows), **extra}
    before_state = deepcopy(a.state)
    result = answer_question(data, clock=a.clock, allow_test_fixture=True, provider=provider or NoProvider())
    assert a.state == before_state and result['state_changed'] is False
    return result


# --- Shared detection (K15) ---------------------------------------------------------------
BACKEND_CASES = [  # the Backend test table, unchanged
    ("감자를 깍뚝썰어 주세요", ["dice"]), ("감자를 깍둑 모양으로 썬다", ["dice"]),
    ("양파는 채 썰고 대파는 송송 썬다", ["julienne", "round"]), ("마늘을 다져 주세요", ["mince"]),
    ("고추를 어슷하게 썰어요", ["diagonal"]), ("마늘은 편으로 썬다", ["thin_slice"]),
    ("무는 나박하게 썬다", ["flat_square"]), ("호박을 반달 모양으로 썰어요", ["half_moon"]),
    ("오이를 돌려깍아 주세요", ["rotary_peel"]), ("야채 썰어 주세요", ["slice"]), ("고기를 볶아 주세요", []),
    ("다진 마늘을 넣으세요", []), ("채 썰지 말고 깍둑썰어 주세요", ["dice"]), ("양파를 썰지 마세요", []),
]


@pytest.mark.parametrize('text,expected', BACKEND_CASES)
def test_k15_shared_detection_keeps_backend_behaviour(text, expected):
    assert [hit['help_id'] for hit in prep_terms.detect(text)] == expected


@pytest.mark.parametrize('text,ids', [
    ('깍둑썰기가 뭐야?', ['dice']), ('깍뚝 썰기 알려줘', ['dice']), ('깎둑썰기 방법', ['dice']),
    ('양파 채썰기는 어떻게 해?', ['julienne']), ('채를 썰 때 요령', ['julienne']), ('돌려 깎기가 뭐야', ['rotary_peel']),
    ('칼질할 때 손은 어떻게 잡아?', ['hand_safety']), ('채칼 없이 얇게 써는 팁 알려줘', ['thin_cut_tips']),
    ('칼 쓸 때 주의할 점 알려줘', ['knife_cautions']), ('다진 마늘을 넣는 단계', []), ('다져 둔 마늘 넣어?', []),
    ('채소를 볶아', []), ('편의점 카레', []),
])
def test_help_ids_aliases_typos_and_done_states(text, ids):
    assert prep_terms.help_ids(text) == ids


# --- Intent order (K01~K07, K09, K13, K16, K17, K23) -------------------------------------
@pytest.mark.parametrize('question,intent', [
    ('깍둑썰기가 뭐야?', 'PREP_HELP'), ('깍뚝 썰기 알려줘', 'PREP_HELP'), ('양파 채썰기는 어떻게 해?', 'PREP_HELP'),
    ('칼질할 때 손은 어떻게 잡아?', 'PREP_HELP'), ('카라멜라이징이 뭐야?', 'FREE_QUESTION'),
    ('감자가 너무 크게 썰렸는데 어떻게 해?', 'FREE_QUESTION'), ('지금 어떻게 해?', 'CURRENT_STEP'),
    ('다음 단계가 뭐야?', 'NEXT_STEP'), ('다음 단계로 넘어가 줘', 'DONE'), ('불났어', 'SAFETY'), ('손 베였어', 'SAFETY'),
    ('칼질하다 손 베였어', 'SAFETY'), ('감자를 깍둑썰기했는데 너무 커', 'FREE_QUESTION'),
    ('깍둑썰기 대신 채썰기를 해도 돼?', 'FREE_QUESTION'), ('왜 지금 깍둑썰기를 해야 해?', 'FREE_QUESTION'),
    ('깍둑썰기와 채썰기의 차이가 뭐야?', 'FREE_QUESTION'), ('감자를 너무 작게 썰었는데 괜찮아?', 'FREE_QUESTION'),
    ('채썰기 다 했어', 'DONE'),
])
def test_intent_order_safety_prep_rules_free(question, intent):
    assert classify(question)[0] == intent


def test_k01_k03_k04_definition_answered_from_published_help_without_llm():
    a, _ = cooking()
    for question, help_id, title in [('깍둑썰기가 뭐야?', 'dice', '깍둑썰기'), ('양파 채썰기는 어떻게 해?', 'julienne', '채썰기'),
                                     ('칼질할 때 손은 어떻게 잡아?', 'hand_safety', '손 안전')]:
        result = ask(a, question, help_rows=[help_row(help_id, title=title)])
        assert (result['intent'], result['source'], result['help_id']) == ('PREP_HELP', 'dictionary', help_id)
        assert result['external_api_calls'] == 0 and result['suggested_event'] is None
        assert result['help']['steps'] and '1)' in result['answer']
        assert result['image_url'] is None  # no rights-confirmed image


def test_k02_alias_and_typo_reach_the_same_help():
    a, _ = cooking()
    for question in ['깍뚝 썰기 알려줘', '깎둑썰기 방법 알려줘']:
        assert ask(a, question, help_rows=[help_row()])['help_id'] == 'dice'


def test_k05_general_knowledge_is_one_llm_call_with_menu_and_step_context():
    a, key = cooking();provider = FakeProvider('갈색이 나도록 천천히 볶는 거예요.')
    assert help_lookup('카라멜라이징이 뭐야?') == []  # no help DB read
    result = ask(a, '카라멜라이징이 뭐야?', provider)
    assert (result['intent'], result['source'], result['external_api_calls']) == ('FREE_QUESTION', 'llm', 1)
    _, context = provider.calls[0]
    assert context['current_steps'] and 'reference_help' not in context


def test_k06_k16_situational_cutting_question_gets_reference_help_and_one_call():
    a, _ = cooking();provider = FakeProvider()
    assert help_lookup('감자를 깍둑썰기했는데 너무 커') == ['dice']
    result = ask(a, '감자를 깍둑썰기했는데 너무 커', provider, help_rows=[help_row()])
    assert (result['intent'], result['source'], len(provider.calls)) == ('FREE_QUESTION', 'llm', 1)
    assert provider.calls[0][1]['reference_help'][0]['title'] == '깍둑썰기'
    assert result['help'] is None


def test_k07_minced_ingredient_is_not_a_mince_question():
    assert help_lookup('다진 마늘을 넣는 단계') == [] and classify('다진 마늘 넣는 단계가 언제야?')[0] != 'PREP_HELP'


def test_k08_recipe_size_comes_before_the_general_help():
    a, _ = cooking('감자를 2cm 크기로 깍둑썰어 주세요.')
    result = ask(a, '깍둑썰기가 뭐야?', help_rows=[help_row()])
    assert result['answer'].startswith("지금 레시피는 '감자를 2cm 크기로 깍둑썰어 주세요.'") and result['source'] == 'dictionary'
    plain = ask(cooking()[0], '깍둑썰기가 뭐야?', help_rows=[help_row()])
    assert '지금 레시피' not in plain['answer']  # the help's example size is never stated as this recipe's


def test_k09_next_step_explains_and_move_request_only_suggests():
    a, key = cooking()
    explain = ask(a, '다음 단계가 뭐야?')
    assert explain['intent'] == 'NEXT_STEP' and explain['suggested_event'] is None
    move = ask(a, '다음 단계로 넘어가 줘')
    assert move['suggested_event'] == {'type': 'task_completed', 'task_id': key,
        'task_revision': a.progress(key)['task_revision'], 'requires_user_confirmation': True}
    assert a.progress(key)['state'] == 'active'


def test_k10_k22_questions_during_parallel_tasks_keep_state_and_timers():
    a, key = cooking()
    for task in list(a.state['tasks']):
        if task['state'] == 'pending' and any(r['task_id'] == task['task_id'] and r['can_start'] for r in a.last_response['upcoming_steps']):
            start_task(a, task['task_id'])
    before = deepcopy(a.state)
    for question, provider in [('깍둑썰기가 뭐야?', None), ('카라멜라이징이 뭐야?', FakeProvider()),
                               ('깍둑썰기가 뭐야?', FakeProvider(error=__import__('agent.recognition.errors', fromlist=['x']).RecognitionTemporaryError('PROVIDER_TIMEOUT')))]:
        ask(a, question, provider, help_rows=[help_row()] if provider is None else [])
    assert a.state == before


@pytest.mark.parametrize('rows', [[], [help_row(status='draft')]])
def test_k11_k12_missing_or_draft_help_falls_back_to_llm_and_never_leaks(rows):
    a, _ = cooking();provider = FakeProvider('깍둑썰기는 주사위 모양으로 써는 거예요.')
    result = ask(a, '깍둑썰기가 뭐야?', provider, help_rows=rows)
    assert (result['intent'], result['source'], result['help'], len(provider.calls)) == ('FREE_QUESTION', 'llm', None, 1)
    assert 'reference_help' not in provider.calls[0][1]  # a draft is never given to the model either


def test_k13_safety_needs_no_help_read_and_no_llm():
    for question in ['불났어', '손 베였어', '칼질하다 손 베였어']:
        assert help_lookup(question) == []
    a, _ = cooking()
    result = ask(a, '손 베였어', help_rows=[help_row('hand_safety', title='손 안전')])
    assert (result['intent'], result['source'], result['external_api_calls']) == ('SAFETY', 'safety', 0)


def test_k14_unrelated_question_goes_to_one_call_and_changes_nothing():
    a, _ = cooking();provider = FakeProvider('조리 중에는 요리 관련 질문만 도울 수 있어요.')
    assert help_lookup('오늘 주식 어때?') == []
    result = ask(a, '오늘 주식 어때?', provider)
    assert result['source'] == 'llm' and result['suggested_event'] is None and len(provider.calls) == 1


def test_k17_k23_substitution_and_comparison_read_both_helps_in_one_lookup():
    a, _ = cooking()
    for question in ['깍둑썰기 대신 채썰기를 해도 돼?', '깍둑썰기와 채썰기의 차이가 뭐야?']:
        assert help_lookup(question) == ['dice', 'julienne']
        provider = FakeProvider()
        result = ask(a, question, provider, help_rows=[help_row(), help_row('julienne', title='채썰기')])
        assert len(provider.calls) == 1 and result['source'] == 'llm'
        assert [h['title'] for h in provider.calls[0][1]['reference_help']] == ['깍둑썰기', '채썰기']


def test_k18_k19_publish_state_is_read_per_request():
    a, _ = cooking()
    assert ask(a, '깍둑썰기가 뭐야?', FakeProvider(), help_rows=[])['source'] == 'llm'  # nothing published
    assert ask(a, '깍둑썰기가 뭐야?', help_rows=[help_row()])['source'] == 'dictionary'  # published later
    assert ask(a, '깍둑썰기가 뭐야?', FakeProvider(), help_rows=[help_row(status='draft')])['source'] == 'llm'  # unpublished


def test_k20_repeated_definition_question_never_calls_llm():
    a, _ = cooking()
    for _ in range(3):
        assert ask(a, '깍둑썰기가 뭐야?', help_rows=[help_row()])['external_api_calls'] == 0


def test_k21_only_rights_confirmed_images_are_returned():
    a, _ = cooking()
    blog = help_row(image_refs=[{'url': 'https://blog.example/x.png', 'rights_status': 'unconfirmed'}])
    assert ask(a, '깍둑썰기가 뭐야?', help_rows=[blog])['image_url'] is None
    owned = help_row(image_refs=[{'url': 'https://cdn.example/dice.jpg', 'rights_status': 'owned'}])
    assert ask(a, '깍둑썰기가 뭐야?', help_rows=[owned])['image_url'] == 'https://cdn.example/dice.jpg'


def test_k25_timeout_is_a_safe_failure_without_retry():
    from agent.recognition.errors import RecognitionTemporaryError
    a, _ = cooking();provider = FakeProvider(error=RecognitionTemporaryError('PROVIDER_TIMEOUT'))
    result = ask(a, '카라멜라이징이 뭐야?', provider)
    assert result['code'] == 'DIALOGUE_TEMPORARY_ERROR' and result['retryable'] and len(provider.calls) == 1


def test_k26_answer_names_the_task_it_was_about_and_suggests_with_its_revision():
    a, key = cooking()
    answer = ask(a, '다음 단계로 넘어가 줘', task_id=key)
    assert answer['task_ids'] == [key] and answer['suggested_event']['task_revision'] == a.progress(key)['task_revision']


def test_k29_rules_safety_and_general_questions_read_no_help():
    for question in ['지금 뭐 해야 해?', '얼마나 지났어?', '다음 단계로 넘어가 줘', '불났어', '너무 짠 것 같아', '사진 찍어 줘']:
        assert help_lookup(question) == []


# --- Streamlit reads only published help, once, and survives a DB failure (K11, K12, K29) -----------------
def test_playground_fetch_reads_published_once_and_survives_failure(monkeypatch):
    from app.repositories import preparation_help as repository
    from playground.prep_help_view import fetch_help
    calls = []

    def find(ids, include_draft=False):
        calls.append((list(ids), include_draft))
        return {'dice': help_row(), 'julienne': help_row('julienne', status='draft')}

    monkeypatch.setattr(repository, 'find', find)
    assert fetch_help([]) == ([], None) and calls == []
    items, problem = fetch_help(['dice', 'julienne', 'dice'])
    assert [i['help_id'] for i in items] == ['dice'] and problem is None
    assert calls == [(['dice', 'julienne'], False)]

    def broken(ids, include_draft=False):
        raise RuntimeError('db down')

    monkeypatch.setattr(repository, 'find', broken)
    items, problem = fetch_help(['dice'])
    assert items == [] and '조리는 그대로' in problem and 'db down' not in problem

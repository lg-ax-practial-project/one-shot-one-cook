"""G01 (final user test): a text that is not about cooking never reaches the recipe search or Planning.

Before: a bare text of up to 40 letters was looked up by title substring first, so "사랑", "엄마", "오늘", "게임" or one
letter matched a longer title ("사랑의 초코쿠키", "엄마표 김치찌개") and became menu candidates without the intent
step; when the intent step failed, any unknown word went on as a menu (web recipe search when allowed).
Now an identical title/dish name, a reviewed alias or catalog ingredient words keep the fast path (no model call);
everything else is decided by the existing intent step, and its failure is not taken as a cooking request.
Fakes only: no model, DB or web call.
"""
import pytest

from agent.recognition.menu_flow import run_menu_request
from agent.recognition.nodes import identified_menus
from agent.recognition.runtime import recognition_runtime
from agent.recognition.video_link import db_lookup
from agent.planning.runtime import ExternalFailure
from agent.tests.test_recognition_step5c_text_routing import ROWS, Repo, recipe

EXTRA = [recipe('R-MOM', '엄마표 김치찌개', ['김치', '돼지고기']),
         recipe('R-LOVE', '사랑의 초코쿠키', ['밀가루', '초콜릿']),
         recipe('R-TODAY', '오늘의 샐러드', ['양상추', '토마토']),
         recipe('R-GAME', '게임 안주 감자튀김', ['감자']),
         recipe('R-KIMCHI', '김치찌개', ['김치', '돼지고기', '두부'])]


class IntentLLM:
    model = 'fake'

    def __init__(self, intent='UNRELATED', menu_name=None, fail=False):
        self.intent, self.menu_name, self.fail, self.calls = intent, menu_name, fail, 0

    def ready(self):
        if self.fail:
            raise ExternalFailure('LLM_UNAVAILABLE')

    def structured(self, system, data, schema, timeout):
        self.calls += 1
        return {'intent': self.intent, 'menu_name': self.menu_name, 'ingredients': [], 'excluded_ingredients': [],
                'allergens': [], 'required_ingredients': [], 'no_spicy': False}, {}


class Web:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        self.calls.append(name)
        raise AssertionError('web search must not run: ' + name)


class CountingRepo(Repo):
    def __init__(self, rows):
        super().__init__(rows)
        self.vector_calls = 0

    def vector_search(self, query, runtime, limit=3):
        self.vector_calls += 1
        return []


def ask(text, llm, allow_external=True):
    repo = CountingRepo(ROWS + EXTRA)
    out = run_menu_request({'kind': 'TEXT', 'text': text}, repository=repo, allow_external=allow_external,
                           recognition_runtime=recognition_runtime(llm=llm), external_runtime=Web(), check_spelling=False)
    return out, repo


@pytest.mark.parametrize('text,expected', [('카레', ['R-CURRY']), ('카레라이스', ['R-CURRY']), ('김치찌개', ['R-KIMCHI'])])
def test_menu_names_and_aliases_keep_the_fast_path_without_a_model_call(text, expected):
    llm = IntentLLM()
    out, _ = ask(text, llm)
    assert set(expected) <= {c['recipe_id'] for c in out['recognition']['candidates']}
    assert out['decision'] == 'DB_MATCH' and llm.calls == 0


@pytest.mark.parametrize('text', ['감자 양파 당근', '감자, 양파', '마늘'])
def test_ingredient_words_keep_the_fast_path_without_a_model_call(text):
    llm = IntentLLM()
    out, _ = ask(text, llm)
    assert out['menu'] is None and out['web_search']['triggered'] is False and llm.calls == 0
    assert out['recognition']['status'] in {'CANDIDATES', 'LIMITED'}
    assert 'UNRELATED_INPUT' not in out['recognition']['issues']


@pytest.mark.parametrize('text', ['바보', '사랑', '엄마', '오늘', '자동차', '게임'])
def test_partial_titles_and_unknown_words_are_decided_by_the_intent_step(text):
    llm = IntentLLM('UNRELATED')
    out, repo = ask(text, llm)
    assert llm.calls == 1
    assert out['recognition']['status'] == 'LIMITED' and out['recognition']['candidates'] == []
    assert 'UNRELATED_INPUT' in out['recognition']['issues']
    assert out['menu'] is None and out['menu_source'] is None and repo.vector_calls == 0


@pytest.mark.parametrize('text', ['주식 추천해 줘', '카레라는 회사의 주식 추천'])
def test_non_food_sentences_are_blocked_before_any_call(text):
    llm = IntentLLM('MENU', menu_name='카레')
    out, repo = ask(text, llm)
    assert out['recognition']['issues'] == ['UNRELATED_INPUT'] and llm.calls == 0
    assert out['menu_source'] is None and repo.title_calls == [] and repo.vector_calls == 0


@pytest.mark.parametrize('text', ['가', 'a'])
def test_one_letter_that_is_no_menu_or_ingredient_asks_again_without_a_call(text):
    llm = IntentLLM('MENU', menu_name=text)
    out, _ = ask(text, llm)
    assert out['recognition']['issues'] == ['UNRELATED_OR_UNCLEAR_INPUT'] and llm.calls == 0
    assert out['recognition']['candidates'] == [] and out['menu'] is None


def test_empty_text_is_invalid_input():
    from agent.recognition.errors import RecognitionPermanentError
    with pytest.raises(RecognitionPermanentError):
        ask('', IntentLLM())


@pytest.mark.parametrize('text', ['바보', '사랑', '게임', '김치볶음'])
def test_intent_step_failure_is_not_a_cooking_request(text):
    llm = IntentLLM(fail=True)
    out, repo = ask(text, llm)
    assert out['recognition']['issues'][0] == 'TEXT_INTENT_UNAVAILABLE'
    assert out['recognition']['candidates'] == [] and out['menu'] is None and out['menu_source'] is None
    assert out['web_search']['triggered'] is False and repo.vector_calls == 0


def test_intent_step_failure_keeps_exact_menus_and_ingredients():
    for text in ('카레', '김치찌개', '감자 양파 당근'):
        out, _ = ask(text, IntentLLM(fail=True))
        assert out['recognition']['candidates'], text


def test_a_partial_title_that_is_a_menu_is_found_after_the_intent_step():
    llm = IntentLLM('MENU', menu_name='김치찌')
    out, repo = ask('김치찌', llm, allow_external=False)
    assert llm.calls == 1 and {c['recipe_id'] for c in out['recognition']['candidates']} == {'R-KIMCHI', 'R-MOM'}
    assert repo.title_calls == ['김치찌']  # the bare text's lookup is reused, no second DB query


def test_food_sentences_keep_the_intent_path():
    for text, intent in (('축구 보면서 먹을 안주', 'RECOMMEND'), ('매운 거 먹고 싶어', 'RECOMMEND')):
        llm = IntentLLM(intent)
        out, _ = ask(text, llm)
        assert llm.calls == 1 and 'UNRELATED_INPUT' not in out['recognition']['issues'], text


def test_a_dish_named_by_the_video_needs_no_intent_call():
    llm = IntentLLM(fail=True)
    repo = CountingRepo(ROWS + EXTRA)

    def recognize(data):
        return run_menu_request(data, repository=repo, recognition_runtime=recognition_runtime(llm=llm),
                                check_spelling=False)['recognition']
    found = db_lookup({'menu_name': '김치찌', 'uncertain': False}, recognize)
    assert found['status'] == 'CANDIDATES' and llm.calls == 0
    with identified_menus('사랑'):
        pass
    out, _ = ask('사랑', IntentLLM(fail=True))  # the mark ends with its block
    assert out['recognition']['candidates'] == []

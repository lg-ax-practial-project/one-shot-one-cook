"""Handover v2 U-07 (REVIEW-R11): a non-food topic word blocks a sentence only when it says nothing about food.

"주식으로 먹을 요리", "축구 보면서 먹을 안주", "코딩하면서 먹기 좋은 간식" continue to the menu steps; "주식 투자 방법",
"오늘 축구 경기 결과" stay blocked before any model call; "바보" stays blocked by the intent step. Fakes only.
"""
import pytest

from agent.recognition.nodes import off_topic
from agent.tests.test_recognition_text_conditions import Catalog, LLM, recipe
from agent.entrypoints import run_menu_recognition_detailed
from agent.recognition.runtime import recognition_runtime

MENU = [recipe('S', '닭가슴살 샐러드', '닭가슴살', '양상추'), recipe('K', '김치찌개', '김치', '돼지고기', '고춧가루'),
        recipe('P', '감자튀김', '감자', '식용유')]


class Counted(LLM):
    def __init__(self, **intent):
        super().__init__(**intent)
        self.calls = 0

    def structured(self, *a):
        self.calls += 1
        return super().structured(*a)


def run(text, **intent):
    llm = Counted(**intent)
    out = run_menu_recognition_detailed({'kind': 'TEXT', 'text': text}, repository=Catalog(*MENU),
                                        runtime=recognition_runtime(llm=llm))
    return out, llm


@pytest.mark.parametrize('text', ['주식으로 먹을 요리', '축구 보면서 먹을 안주', '코딩하면서 먹기 좋은 간식',
                                  '비 오는 날씨에 끓여 먹을 국물 요리'])
def test_food_sentences_with_a_topic_word_are_not_blocked_by_the_keyword(text):
    assert not off_topic(text)
    out, llm = run(text, intent='RECOMMEND')
    assert 'UNRELATED_INPUT' not in out['issues']
    assert llm.calls == 1  # the existing intent step decides, as for any other sentence


@pytest.mark.parametrize('text', ['주식 투자 방법', '오늘 축구 경기 결과', '비트코인 시세', '내일 날씨 알려줘'])
def test_non_food_sentences_stay_blocked_without_a_model_call(text):
    assert off_topic(text)
    out, llm = run(text, intent='RECOMMEND')
    assert 'UNRELATED_INPUT' in out['issues'] and llm.calls == 0 and not out.get('candidates')


def test_a_non_food_word_without_a_topic_keyword_is_still_classified_unrelated():
    out, llm = run('바보', intent='UNRELATED')
    assert 'UNRELATED_INPUT' in out['issues'] and llm.calls == 1


def test_a_food_sentence_classified_unrelated_by_the_model_is_not_recommended():
    # The keyword no longer blocks it; the model still can (no forced recommendation).
    out, _ = run('축구 보면서 먹을 안주', intent='UNRELATED')
    assert 'UNRELATED_INPUT' in out['issues']

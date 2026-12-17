"""Voice intent rules on the fixed utterance set (no model call, no network)."""
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from app.core import config
from app.services import cooking_voice

DATA = json.loads((Path(__file__).parent / "data" / "voice_intents.json").read_text())
SESSION = {"state": "cooking", "hold": "none",
           "tasks": [{"task_id": "t1", "state": "active", "title": "닭고기를 튀긴다"}]}
OPPOSITE = {("next_step", "previous_step"), ("previous_step", "next_step"),
            ("open_video", "close_video"), ("close_video", "open_video")}


@pytest.fixture
def model(monkeypatch):
    monkeypatch.setattr(config, "OPENAI_API_KEY", "test-only")
    stub = Mock(return_value='{"intent":"no_action"}')
    monkeypatch.setattr(cooking_voice, "generate_structured", stub)
    return stub


@pytest.mark.parametrize("case", DATA["dev"], ids=lambda case: case["text"])
def test_dev_utterances_are_decided_by_rules_or_left_to_the_model(model, case):
    got = cooking_voice.classify(SESSION, case["text"])
    if model.called:
        assert got in {"no_action", *case.get("model_ok", [])}
    else:
        assert got == case["expected"]


def test_holdout_has_no_opposite_or_unwanted_move(model):
    for case in DATA["holdout"]:
        got = cooking_voice.classify(SESSION, case["text"])
        assert (case["expected"], got) not in OPPOSITE, case
        if got != case["expected"]:
            assert got in {"no_action", "cooking_question", "confirm_next_step"}, case


def test_next_never_reaches_the_model_and_a_wrong_previous_guess_is_dropped(model):
    """The reported bug: "다음으로" went to the model, which could only pick previous_step."""
    model.return_value = '{"intent":"previous_step"}'
    assert cooking_voice.classify(SESSION, "다음으로") == "next_step"
    assert not model.called
    assert cooking_voice.classify(SESSION, "그거 좀 해 줘") == "no_action"
    assert model.called


def test_a_model_next_guess_only_asks_first(model):
    model.return_value = '{"intent":"next_step"}'
    assert cooking_voice.classify(SESSION, "이제 슬슬 진행해볼까") == "confirm_next_step"
    assert cooking_voice.classify(SESSION, "음 그거") == "no_action"


def test_questions_need_no_model_call(model):
    for text in ["다음 단계가 뭐야?", "그다음 뭐 할까?", "이제 뭐 하면 돼?"]:
        assert cooking_voice.classify(SESSION, text) == "cooking_question"
    assert not model.called

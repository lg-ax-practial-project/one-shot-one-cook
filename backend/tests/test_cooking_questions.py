"""POST /v1/sessions/{id}/questions → Cooking Agent answer (K24~K30, Backend side). Fake model, no shared DB."""
import copy
from unittest.mock import Mock
from uuid import uuid4

import pytest

from agent.cooking import dialogue
from agent.recognition.errors import RecognitionTemporaryError
from app.api import main
from app.repositories import preparation_help as repository
from app.repositories.db import Failure
from tests.test_agent_cooking import generated, planned_session  # noqa: F401  (fixture reuse)
from tests.test_contract import api, post  # noqa: F401  (fixture reuse)


class FakeProvider:
    calls = []
    error = None

    def __init__(self, *a, **k):
        pass

    def ask(self, question, context):
        FakeProvider.calls.append((question, context))
        if FakeProvider.error:
            raise FakeProvider.error
        return {"answer": "레시피 기준으로 천천히 볶아 주세요.", "needs_photo": False, "safety_concern": False}


@pytest.fixture(autouse=True)
def fake_model(monkeypatch):
    FakeProvider.calls, FakeProvider.error = [], None
    monkeypatch.setattr(dialogue, "OpenAIDialogueProvider", FakeProvider)


def published(help_id="dice", title="깍둑썰기", status="published"):
    return {"help_id": help_id, "version": 1, "category": "technique", "title": title, "aliases": [],
            "description": f"{title}는 주사위 모양으로 써는 방법이에요.", "steps": ["일정하게 썰어요."],
            "tips": [{"label": "원샷 TIP!", "text": "크기를 맞춰요."}], "image_refs": [], "source": {}, "status": status}


@pytest.fixture()
def cooking_path(api, monkeypatch, generated):
    path = planned_session(api, monkeypatch, generated)
    session = api.get(path).json()
    post(api, path + "/start", {"plan_version": session["plan_version"]})
    return path


def ask(api, path, question, **extra):
    return api.post(path + "/questions", json={"question": question, **extra})


def test_k27_agent_session_gets_the_agent_answer_and_state_is_unchanged(api, cooking_path, monkeypatch):
    find = Mock(return_value={"dice": published()})
    monkeypatch.setattr(repository, "find", find)
    before = api.get(cooking_path).json()
    prep = ask(api, cooking_path, "깍둑썰기가 뭐야?").json()
    assert (prep["intent"], prep["source"], prep["help_id"]) == ("PREP_HELP", "dictionary", "dice")
    assert prep["help"]["steps"] == ["일정하게 썰어요."] and prep["state_changed"] is False
    assert FakeProvider.calls == [] and find.call_count == 1
    assert find.call_args.kwargs == {"include_draft": False}
    general = ask(api, cooking_path, "카라멜라이징이 뭐야?").json()
    assert (general["intent"], general["source"]) == ("FREE_QUESTION", "llm") and len(FakeProvider.calls) == 1
    assert find.call_count == 1  # K29: no help read for a question without a preparation term
    current = ask(api, cooking_path, "지금 뭐 해야 해?").json()
    assert current["intent"] == "CURRENT_STEP" and current["source"] == "recipe"
    assert api.get(cooking_path).json() == before  # K10/K22: nothing a question does changes the session


def test_k13_k29_safety_reads_no_help_and_calls_no_model(api, cooking_path, monkeypatch):
    find = Mock(side_effect=AssertionError("no help read"))
    monkeypatch.setattr(repository, "find", find)
    result = ask(api, cooking_path, "칼질하다 손 베였어").json()
    assert (result["intent"], result["source"]) == ("SAFETY", "safety") and FakeProvider.calls == []


def test_k11_k12_draft_or_failed_help_falls_back_to_model(api, cooking_path, monkeypatch):
    monkeypatch.setattr(repository, "find", Mock(return_value={}))  # draft rows are never returned by the query
    assert ask(api, cooking_path, "깍둑썰기가 뭐야?").json()["source"] == "llm"
    monkeypatch.setattr(repository, "find", Mock(side_effect=Failure(503, "CATALOG_UNAVAILABLE", "x")))
    result = ask(api, cooking_path, "깍둑썰기가 뭐야?")
    assert result.status_code == 200 and result.json()["source"] == "llm"
    assert "CATALOG" not in result.json()["answer"]


def test_k25_timeout_is_answered_safely_once(api, cooking_path):
    FakeProvider.error = RecognitionTemporaryError("PROVIDER_TIMEOUT")
    before = api.get(cooking_path).json()
    result = ask(api, cooking_path, "카라멜라이징이 뭐야?").json()
    assert result["retryable"] is True and len(FakeProvider.calls) == 1
    assert api.get(cooking_path).json() == before


def test_k24_same_tap_resent_with_its_key_does_not_call_the_model_again(api, cooking_path):
    key = str(uuid4())
    first = api.post(cooking_path + "/questions", json={"question": "카라멜라이징이 뭐야?"},
                     headers={"Idempotency-Key": key})
    again = api.post(cooking_path + "/questions", json={"question": "카라멜라이징이 뭐야?"},
                     headers={"Idempotency-Key": key})
    assert first.json() == again.json() and len(FakeProvider.calls) == 1
    other = api.post(cooking_path + "/questions", json={"question": "카라멜라이징이 뭐야?"},
                     headers={"Idempotency-Key": str(uuid4())})
    assert other.status_code == 200 and len(FakeProvider.calls) == 2  # a deliberate new ask is answered
    conflict = api.post(cooking_path + "/questions", json={"question": "다른 질문"}, headers={"Idempotency-Key": key})
    assert conflict.status_code == 409


def test_k26_move_request_is_only_a_suggestion_with_the_current_revision(api, cooking_path):
    session = api.get(cooking_path).json()
    task = session["cooking"]["current_actions"][0]["task_id"]
    result = ask(api, cooking_path, "다음 단계로 넘어가 줘", task_id=task).json()
    assert result["intent"] == "DONE" and result["task_ids"] == [task]
    event = result.get("suggested_event")
    if event:  # Agent steps with a pending confirmation answer with guidance instead of a suggestion.
        assert event["type"] == "task_completed" and event["requires_user_confirmation"] is True
        assert event["task_revision"] == next(t["task_revision"] for t in session["tasks"] if t["task_id"] == task)
    assert api.get(cooking_path).json() == session


def test_task_must_belong_to_the_session(api, cooking_path):
    assert ask(api, cooking_path, "지금 뭐 해?", task_id="other:task").status_code in {404, 422}
    assert FakeProvider.calls == []


def test_k30_another_users_session_is_refused_before_any_model_call(api, cooking_path):
    main.app.dependency_overrides[main.owner] = lambda: "user_demo_02"
    result = ask(api, cooking_path, "카라멜라이징이 뭐야?")
    assert result.status_code == 404 and FakeProvider.calls == []


def test_reference_session_keeps_step_rules_and_adds_help(api, monkeypatch):
    from app.workers.jobs import process

    monkeypatch.setattr(main.catalog, "recipe_by_id", lambda _: {
        "title": "카레라이스", "steps": [{"seq": 1, "instruction": "감자를 깍둑썬다"}, {"seq": 2, "instruction": "끓인다"}]})
    accepted = post(api, "/v1/sessions", {"guide_mode": "reference", "recipe_ids": ["recipe-demo"], "servings": 1,
                                          "appliance_ids": []}).json()
    process.run("user_demo_01", accepted["job_id"], 0)
    path = f"/v1/sessions/{accepted['session_id']}"
    state = post(api, path + "/start", {"plan_version": api.get(path).json()["plan_version"]}).json()
    assert ask(api, path, "다음엔 뭐 해야 해?").json() == {"answer": "끓인다", "state_changed": False}
    monkeypatch.setattr(repository, "find", Mock(return_value={"dice": published()}))
    prep = ask(api, path, "깍둑썰기가 뭐야?").json()
    assert prep["source"] == "dictionary" and FakeProvider.calls == []
    free = ask(api, path, "감자를 깍둑썰기했는데 너무 커").json()
    assert free["source"] == "llm" and FakeProvider.calls[0][1]["reference_help"][0]["title"] == "깍둑썰기"
    assert api.get(path).json() == state

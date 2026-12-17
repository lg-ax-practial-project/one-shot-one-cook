"""Cooking-time questions for a session: the Cooking Agent's read-only answer, never a state change.

Order (agent.cooking.dialogue.classify, the same rule everywhere):
  SAFETY (fixed answer; no help read, no model) -> PREP_HELP (a plain what-is / how-to on a reviewed,
  published help; no model) -> fixed cooking rules -> one model call grounded on the current step.

Help is read only when the question names a preparation term: one query, published rows only
(app.repositories.preparation_help.find). A failed read falls back to the model answer (source 'llm').
Agent sessions are answered by agent.cooking.dialogue.answer_question on the stored Agent snapshot;
other sessions (fixture or reference guides) keep their step-label rules and add the same safety,
help and model answers. Nothing here writes the session; a suggested event still needs the user's tap.
"""
import logging

from agent.cooking import dialogue
from agent.cooking.validator import CookingContractError
from agent.recognition.errors import RecognitionPermanentError, RecognitionTemporaryError
from app.repositories import preparation_help as repository
from app.repositories.db import Failure, task_for
from app.services import agent_cooking

log = logging.getLogger(__name__)
KEYS = ("answer", "intent", "source", "help_id", "help", "image_url", "suggested_event", "retryable", "task_ids")


def read_help(question):
    """(published rows the question needs, number of DB reads 0 or 1). Never raises."""
    ids = dialogue.help_lookup(question)
    if not ids:
        return [], 0
    try:
        rows = repository.find(ids, include_draft=False)
    except Failure:
        log.warning("preparation help unavailable; answering without it")
        return [], 1
    return [dict(rows[i]) for i in ids if i in rows], 1


def answer(session, body, *, provider=None):
    if body.task_id:
        task_for(session, body.task_id)  # The selected step must belong to this session.
    question = body.question.strip()
    intent, fixed = dialogue.classify(question)
    if intent == "SAFETY":
        return {"answer": fixed, "intent": "SAFETY", "source": "safety"}
    if session["state"] != "cooking":
        return {"answer": "조리를 시작한 뒤 현재 단계나 다음 단계를 물어봐 주세요."}
    cooking = session.get("_cooking") or {}
    if session.get("cooking_engine") == agent_cooking.ENGINE and cooking.get("state"):
        return agent_answer(session, cooking, question, body.task_id, provider)
    return step_answer(session, body.task_id, question, intent, provider)


def agent_answer(session, cooking, question, task_id, provider):
    items, _ = read_help(question)
    data = {**agent_cooking.case_for(session, cooking), "state": cooking["state"], "question": question,
            "task_id": task_id, "preparation_help": items}
    try:
        result = dialogue.answer_question(data, provider=provider)
    except CookingContractError:
        log.warning("cooking question contract error for an agent session")
        return {"answer": "지금은 질문에 답할 수 없어요. 화면의 현재 단계 안내를 확인해 주세요.", "source": None}
    return {key: result.get(key) for key in KEYS}


def step_answer(session, task_id, question, intent, provider):
    """Sessions without an Agent snapshot: the step-label rules they always had, plus help and the model."""
    selected = task_for(session, task_id) if task_id else None
    items, _ = read_help(question) if intent in {"PREP_HELP", "FREE_QUESTION"} else ([], 0)
    if intent == "PREP_HELP":
        found = dialogue.find_help(question, items)
        if found:
            return {"answer": dialogue.dictionary_answer(found), "intent": "PREP_HELP", "source": "dictionary",
                    "help_id": found.help_id, "help": dialogue.help_view(found),
                    "image_url": dialogue.help_image(found)}
        return model_answer(session, selected, question, items, provider)
    if intent != "FREE_QUESTION":
        compact = "".join(question.split())
        if "다음" in compact:
            pending = next((step for step in session["tasks"] if step["state"] == "pending"), None)
            return {"answer": pending["label"] if pending else "남은 단계가 없어요."}
        if any(word in compact for word in ("지금", "현재", "이번단계", "다시말")):
            active = selected or next((step for step in session["tasks"] if step["state"] == "active"), None)
            return {"answer": active["label"] if active else "진행 중인 단계가 없어요."}
        return {"answer": "현재 단계나 다음 단계에 대해 물어봐 주세요."}
    return model_answer(session, selected, question, items, provider)


def model_answer(session, selected, question, items, provider):
    active = [selected] if selected else [step for step in session["tasks"] if step["state"] == "active"][:2]
    context = {"current_steps": [{"label": step.get("title") or step["label"], "instruction": step["label"]}
                                 for step in active],
               "ingredients": [], "menu": [session["recipe_title"]] if session.get("recipe_title") else []}
    related = [dialogue.published_help(items)[i] for i in dialogue.prep_terms.help_ids(question)
               if i in dialogue.published_help(items)][:3]
    if related:
        context["reference_help"] = [{"title": h.title, "description": h.description[:400], "steps": h.steps[:5]}
                                     for h in related]
    try:
        result = (provider or dialogue.OpenAIDialogueProvider()).ask(question, context)
    except RecognitionTemporaryError:
        return {"answer": "지금은 답변을 가져오지 못했어요. 잠시 후 다시 물어봐 주세요.", "intent": "FREE_QUESTION",
                "retryable": True}
    except RecognitionPermanentError:
        return {"answer": "지금은 자유 질문에 답할 수 없어요. 화면의 현재 단계 안내를 확인해 주세요.",
                "intent": "FREE_QUESTION"}
    text = result["answer"]
    if result["safety_concern"]:
        text += " 위험하다고 느끼면 먼저 불을 끄고 안전을 확인해 주세요."
    return {"answer": text, "intent": "FREE_QUESTION", "source": "llm"}

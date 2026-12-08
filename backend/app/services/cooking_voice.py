import re
import unicodedata

from agent.cooking.dialogue import classify as classify_question


NEXT_REQUEST = re.compile(
    r"(?:이제|그럼)?다음(?:단계)?(?:로|으로)?"
    r"(?:넘어가|가|진행해)(?:줘|주세요|자|요|주시겠어요)?"
)
NO_MOVE = re.compile(r"지\s*마|하지\s*말|가지\s*말|넘어가지\s*말|아직|잠깐|기다려|멈춰|않")
QUESTION = re.compile(
    r"뭐|뭘|무엇|어떻게|언제|얼마나|몇(?!번째)|왜|어느|알려\s*주|설명해"
    r"|(?:해|가|어|아)도\s*(?:돼|되나요)"
)


def classify(session, transcript):
    text = unicodedata.normalize("NFKC", transcript).strip()
    if NO_MOVE.search(text) or classify_question(text)[0] == "SAFETY":
        return "no_action"
    normalized = re.sub(r"\s+", "", text).strip(".!?。！？")
    if NEXT_REQUEST.fullmatch(normalized) and not text.endswith(("?", "？")):
        if session["state"] == "cooking" and session["hold"] == "none" and any(
            task["state"] == "active" for task in session["tasks"]
        ):
            return "next_step"
        return "no_action"
    if QUESTION.search(text):
        return "cooking_question"
    return "no_action"

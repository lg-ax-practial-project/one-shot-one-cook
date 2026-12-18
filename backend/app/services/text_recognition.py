"""Natural-language menu input (TASK-3): the sentence goes to the Recognition TEXT route.

Recognition parses the intent and conditions (menu name, owned ingredients, excluded ingredients,
allergens, no-spicy) and ranks catalog candidates. The Backend only maps the result to catalog
recipes the app can show and to a user-facing message. Nothing is selected or planned here.
"""
from app.repositories.db import Failure, demand

MESSAGES = {
    "RECOMMENDATION_DETAILS_REQUIRED": "어떤 재료나 메뉴를 원하는지 함께 적어 주세요. 예: 닭고기로 안 매운 요리",
    "UNRELATED_INPUT": "요리와 관련된 요청을 적어 주세요.",
    "UNRELATED_OR_UNCLEAR_INPUT": "요청을 이해하지 못했어요. 재료나 메뉴 이름을 넣어 다시 적어 주세요.",
    "TEXT_INTENT_UNGROUNDED": "요청을 정확히 이해하지 못했어요. 재료나 메뉴 이름을 다시 적어 주세요.",
    "INVALID_INGREDIENT_LIST": "재료 이름을 쉼표로 나눠 적어 주세요.",
    "TEXT_INTENT_UNAVAILABLE": "문장 분석을 지금 할 수 없어요. 메뉴 이름으로 검색해 주세요.",
}
ALLERGY_NOTICE = "알레르기 성분을 확인할 수 없는 레시피는 추천에서 뺐어요. 조리 전 재료를 꼭 직접 확인해 주세요."


def recognize(text, *, runner=None, originals=None):
    from app.core import config

    demand(config.TEXT_RECOGNITION_ENABLED, "FEATURE_DISABLED", "문장 검색이 꺼져 있어요.", 503)
    demand(text.strip(), "INVALID_INPUT", "찾고 싶은 요리나 재료를 적어 주세요.", 422)
    flow = (runner or _run)(text.strip())
    result = flow["recognition"]
    candidates = result.get("candidates", [])
    source = flow.get("menu_source") or {}
    if not candidates and flow["decision"] == "DB_MATCH" and source.get("recipe_id"):
        candidates = [{"recipe_id": source["recipe_id"], "recipe_version": source["recipe_version"]}]
    rows = (originals or _originals)([c["recipe_id"] for c in candidates]) if candidates else {}
    items = []
    for candidate in candidates:
        row = rows.get(candidate["recipe_id"])
        # A candidate whose recipe changed or left the catalog since ranking is not offered.
        if row is None or row.get("version") != candidate.get("recipe_version"):
            continue
        items.append({
            key: row.get(key)
            for key in ("recipe_id", "title", "dish_name", "verification", "ingredients", "steps", "source")
        } | {"matched_ingredients": candidate.get("matched_ingredients", [])})
    issues = list(result.get("issues", []))
    message = next((MESSAGES[issue] for issue in issues if issue in MESSAGES), None)
    status = "CANDIDATES" if items else "LIMITED" if message else "NO_MATCH"
    return {
        "status": status,
        "decision": flow["decision"],
        "menu": flow["menu"],
        "decision_reason": flow["decision_reason"],
        "items": items,
        "issues": issues,
        "message": message,
        "safety_notice": ALLERGY_NOTICE if "ALLERGY_CHECK_REQUIRED" in issues else None,
        "web_search_available": bool(not items and flow.get("menu")
                                     and flow["decision_reason"] == "EXTERNAL_SEARCH_DISABLED"),
    }


def _run(text):
    from agent.recognition.errors import RecognitionPermanentError, RecognitionTemporaryError

    try:
        return recognize_menu({"kind": "TEXT", "text": text})
    except (RecognitionPermanentError, RecognitionTemporaryError) as exc:
        raise Failure(503, exc.code, "문장 분석을 지금 할 수 없어요. 메뉴 이름으로 검색해 주세요.") from None


def recognize_menu(data, **kwargs):
    from agent.recognition.menu_flow import run_menu_request
    from agent.recognition.retrieval import CatalogRepository
    from app.repositories import catalog

    return run_menu_request(
        data, allow_external=False,
        repository=CatalogRepository(connection_factory=catalog.read_catalog), **kwargs,
    )


def _originals(recipe_ids):
    from app.repositories import catalog

    with catalog.read_catalog() as conn:
        return catalog._recipes_by_id(conn, recipe_ids)

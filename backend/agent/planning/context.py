"""Planning input context (planning-context/v1): provenance and code-only availability checks.

Nothing here calls a model or changes quantities. Recognized ingredients and owned tools only
annotate the plan; an unknown value is reported as UNKNOWN, never as "not owned".
"""
import unicodedata

from .schemas import Issue

# Where each request value comes from when the caller does not say otherwise.
DEFAULT_ORIGINS = {
    "recipe_ids": "menu_selection",
    "servings": "user_setting",
    "preferences": "user_setting",
    "appliance_ids": "backend_auth",
    "base_servings": "user_input",
}


def normalize(name):
    text = unicodedata.normalize("NFKC", str(name or "")).replace(" ", "")
    for suffix in ("다진것", "다진", "약간", "적당량"):
        text = text.replace(suffix, "")
    return text


def context_of(request):
    return request.get("context") or {}


def provenance(request, originals):
    """One row per Planning input: value summary, origin and whether Planning used it."""
    ctx = context_of(request)
    refs = {r["recipe_id"]: r for r in ctx.get("recipe_refs", [])}
    rows = []
    for rid in request.get("recipe_ids", []):
        ref = refs.get(rid)
        rows.append({"field": "recipe", "recipe_id": rid, "origin": ref["origin"] if ref else DEFAULT_ORIGINS["recipe_ids"],
                     "declared_version": ref.get("recipe_version") if ref else None,
                     "source_kind": ref.get("source_kind") if ref else None, "used": True})
    rows.append({"field": "servings", "value": request.get("servings"), "origin": DEFAULT_ORIGINS["servings"], "used": True})
    for rid, value in (request.get("base_servings") or {}).items():
        rows.append({"field": "base_servings", "recipe_id": rid, "value": str(value), "origin": "user_input", "used": True})
    for rid, basis in ctx.get("servings_basis", {}).items():
        rows.append({"field": "servings_basis", "recipe_id": rid, "value": basis, "origin": "user_input", "used": True})
    rows.append({"field": "preferences", "value": bool(request.get("preferences")), "origin": DEFAULT_ORIGINS["preferences"],
                 "used": True})
    rows.append({"field": "appliances", "value": len(request.get("appliance_ids") or []),
                 "origin": DEFAULT_ORIGINS["appliance_ids"], "used": True})
    recognized = ctx.get("recognized_ingredients")
    rows.append({"field": "recognized_ingredients", "value": None if recognized is None else len(recognized),
                 "origin": sorted({x["origin"] for x in recognized}) if recognized else None, "used": recognized is not None})
    tools = ctx.get("owned_tools")
    rows.append({"field": "owned_tools", "value": None if tools is None else len(tools),
                 "origin": sorted({x["origin"] for x in tools}) if tools else None, "used": tools is not None})
    rows.append({"field": "thermometer", "value": ctx.get("thermometer", "UNKNOWN"),
                 "origin": ctx.get("thermometer_origin"), "used": True})
    video = ctx.get("shared_video")
    rows.append({"field": "shared_video", "value": video["video_id"] if video else None,
                 "origin": video["origin"] if video else None, "used": video is not None})
    return rows


def recipe_ref_issues(request, originals):
    """A selection made for another recipe version must not silently plan the current DB version."""
    issues = []
    by_id = {r["recipe_id"]: r for r in originals}
    for ref in context_of(request).get("recipe_refs", []):
        raw = by_id.get(ref["recipe_id"])
        if raw is None or ref.get("recipe_version") is None:
            continue
        if raw.get("version") != ref["recipe_version"]:
            issues.append(Issue(code="RECIPE_REF_VERSION_MISMATCH", location=ref["recipe_id"], severity="error",
                                reason="선택한 레시피 버전과 현재 조회된 버전이 다릅니다. 메뉴를 다시 선택하세요."))
        source = raw.get("source") if isinstance(raw.get("source"), dict) else {}
        # R04: a shared-video recipe is an unregistered external snapshot like a web recipe.
        actual = "external_web" if source.get("kind") in {"external_web", "video_description", "shared_video"} else "db"
        if ref.get("source_kind") in {"db", "external_web"} and ref["source_kind"] != actual:
            issues.append(Issue(code="RECIPE_REF_SOURCE_MISMATCH", location=ref["recipe_id"], severity="error",
                                reason="선택한 레시피 출처와 조회된 레시피 출처가 다릅니다."))
    return issues


def ingredient_availability(request, ingredients):
    """Match recipe ingredient rows to recognized ingredients (exact normalized name or containment)."""
    recognized = context_of(request).get("recognized_ingredients")
    if recognized is None:
        return {"status": "UNKNOWN", "items": [], "reason": "인식된 식재료 정보가 전달되지 않았습니다."}
    names = [(normalize(x["name"]), x) for x in recognized if normalize(x["name"])]
    items = []
    for row in ingredients:
        target = normalize(row.get("name"))
        match = next((x for n, x in names if n and target and (n == target or n in target or target in n)), None)
        items.append({"recipe_id": row.get("recipe_id"), "key": row.get("key"), "name": row.get("name"),
                      "status": "RECOGNIZED" if match else "NOT_RECOGNIZED",
                      "matched_name": match["name"] if match else None,
                      "match_origin": match["origin"] if match else None,
                      "user_confirmed": bool(match and match.get("confirmed_by_user"))})
    missing = [x["name"] for x in items if x["status"] == "NOT_RECOGNIZED"]
    return {"status": "CHECKED", "items": items, "not_recognized": missing,
            "note": "인식되지 않은 재료는 없다는 뜻이 아니라 사진·입력에서 확인되지 않았다는 뜻입니다."}


def tool_availability(request, tools):
    """Required tools vs tools the user said they own. Unknown ownership stays UNKNOWN."""
    from .autogen import tool_identity
    owned = context_of(request).get("owned_tools")
    if owned is None:
        return {"status": "UNKNOWN", "items": [{"tool_id": t.tool_id, "name": t.name, "status": "UNKNOWN"} for t in tools]}
    owned_ids = {tool_identity(x["name"])[0] for x in owned}
    items = [{"tool_id": t.tool_id, "name": t.name, "status": "OWNED" if t.tool_id in owned_ids else "NOT_DECLARED"}
             for t in tools]
    return {"status": "CHECKED", "items": items,
            "not_declared": [x["name"] for x in items if x["status"] == "NOT_DECLARED"]}

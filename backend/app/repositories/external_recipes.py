"""Unregistered (web/video) recipe snapshots kept per user, outside the catalog.

STEP 6 handover REVIEW-R03: an external recipe must never be inserted into ``oneshot.recipes``.
It is stored as the user's own runtime record (``records`` kind ``external_recipe``, same owner
isolation as sessions and jobs) so a later session can plan and cook exactly the snapshot the
user saw. The stored value is the Agent ``planning_source`` unchanged, plus a digest of it:
a snapshot is never edited, and the same id with other content is refused.
"""

import hashlib
import json

from app.repositories.db import Failure, find, now, put

KIND = "external_recipe"
# Agent source kinds → stored origin. Web: external_recipe.planning_source_from_external. Shared video (R04,
# agent/reference_video/video_recipe.py): the description recipe or the recipe Gemini extracted from the video.
ORIGINS = {"external_web": "web", "external_video": "video", "video_description": "video", "shared_video": "video"}


def snapshot_digest(source):
    canonical = json.dumps(source, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def _invalid(reason):
    return Failure(422, "EXTERNAL_RECIPE_INVALID", f"웹·영상 레시피 형식을 확인해 주세요. ({reason})")


def validate(source):
    """Only an Agent external snapshot is accepted: never a DB recipe, never a partial one."""
    if not isinstance(source, dict):
        raise _invalid("snapshot")
    recipe_id = source.get("recipe_id")
    meta = source.get("source")
    if not isinstance(recipe_id, str) or not recipe_id.startswith("ext-") or len(recipe_id) > 80:
        raise _invalid("recipe_id")
    if type(source.get("version")) is not int or source["version"] < 1:
        raise _invalid("version")
    if source.get("verification") != "external_unreviewed":
        raise _invalid("verification")
    if not isinstance(meta, dict) or meta.get("kind") not in ORIGINS:
        raise _invalid("source.kind")
    if meta.get("db_registered") is not False or meta.get("human_reviewed") is not False:
        raise _invalid("source.review")
    for key in ("url", "content_sha256", "retrieved_at"):
        if not isinstance(meta.get(key), str) or not meta[key].strip():
            raise _invalid("source." + key)
    if not isinstance(source.get("title"), str) or not source["title"].strip():
        raise _invalid("title")
    ingredients, steps = source.get("ingredients"), source.get("steps")
    if not isinstance(ingredients, list) or not ingredients or any(
            not isinstance(i, dict) or not i.get("key") or not i.get("name") for i in ingredients):
        raise _invalid("ingredients")
    if not isinstance(steps, list) or not steps or any(
            not isinstance(s, dict) or not isinstance(s.get("instruction"), str) or not s["instruction"].strip()
            for s in steps):
        raise _invalid("steps")
    return recipe_id


def save(db, owner, source):
    """Store the snapshot once. Saving the same snapshot again returns the stored record."""
    recipe_id = validate(source)
    digest = snapshot_digest(source)
    stored = find(db, KIND, owner, recipe_id)
    if stored is not None:
        if stored["snapshot_sha256"] != digest:
            raise Failure(409, "EXTERNAL_RECIPE_CONFLICT", "같은 웹·영상 레시피가 다른 내용으로 저장돼 있어요.")
        return stored
    meta = source["source"]
    record = {
        "recipe_id": recipe_id,
        "recipe_version": source["version"],
        "origin": ORIGINS[meta["kind"]],
        "title": source["title"],
        "source_url": meta["url"],
        "source_title": meta.get("page_title"),
        "retrieved_at": meta["retrieved_at"],
        "content_sha256": meta["content_sha256"],
        "snapshot_sha256": digest,
        "human_reviewed": False,
        "saved_at": now(),
        "planning_source": source,
    }
    put(db, KIND, owner, recipe_id, record)
    return record


def get(db, owner, recipe_id):
    """The owner's snapshot, checked against its digest. Another user's id is simply not found."""
    stored = find(db, KIND, owner, recipe_id) if isinstance(recipe_id, str) and recipe_id.startswith("ext-") else None
    if stored is None:
        raise Failure(404, "NOT_FOUND", "저장된 웹·영상 레시피를 찾을 수 없어요.")
    if snapshot_digest(stored["planning_source"]) != stored["snapshot_sha256"]:
        raise Failure(409, "EXTERNAL_RECIPE_CORRUPTED", "저장된 웹·영상 레시피가 바뀌었어요. 다시 찾아 주세요.")
    return stored


def is_external(recipe_id):
    return isinstance(recipe_id, str) and recipe_id.startswith("ext-")


SUMMARY = ("recipe_id", "origin", "title", "source_url", "source_title", "retrieved_at", "saved_at", "human_reviewed")
ACTIVE = ("planning", "ready", "cooking", "plan_failed")


def summary(record):
    return {key: record.get(key) for key in SUMMARY}


def detail(record):
    source = record["planning_source"]
    return {**summary(record), "base_servings": source.get("base_servings"),
            "ingredients": [{"name": i["name"], "amount_text": i.get("amount_text") or None} for i in source["ingredients"]],
            "steps": [s["instruction"] for s in source["steps"]]}


def listing(db, owner):
    """The user's saved web/video recipes, newest first."""
    from app.repositories.db import decode, query

    rows = query(db, "SELECT data FROM records WHERE kind=? AND owner=?", (KIND, owner)).fetchall()
    records = [decode(row["data"]) for row in rows]
    return sorted(records, key=lambda r: (r.get("saved_at") or "", r["recipe_id"]), reverse=True)


def delete(db, owner, recipe_id):
    """The user removes a saved web/video recipe. Finished sessions keep only the source facts they recorded
    (URL, title, retrieved time); a session still planning or cooking from it keeps it until it ends."""
    from app.repositories.db import decode, query

    get(db, owner, recipe_id)
    rows = query(db, "SELECT data FROM records WHERE kind='session' AND owner=?", (owner,)).fetchall()
    in_use = any(s.get("state") in ACTIVE and recipe_id in s.get("recipe_ids", []) for s in map(decode, (r["data"] for r in rows)))
    if in_use:
        raise Failure(409, "EXTERNAL_RECIPE_IN_USE", "이 레시피로 진행 중인 조리가 있어요. 조리를 끝내거나 취소한 뒤 지워 주세요.")
    query(db, "DELETE FROM records WHERE kind=? AND owner=? AND id=?", (KIND, owner, recipe_id))
    return {"recipe_id": recipe_id, "deleted": True}

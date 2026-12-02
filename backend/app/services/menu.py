from urllib.parse import urlsplit

from app.repositories.db import Failure, demand
from app.schemas.contracts import MenuLink
from app.services.jobs import enqueue
from app.services.photos import clean_image, save_photo
from app.services.sessions import RECIPES
from pydantic import ValidationError
from starlette.datastructures import UploadFile

# Integration seed only. Replace with the team's verified recipe repository.
REQUIRED = {
    "rcp_curry_v1": ["감자", "양파", "카레가루"],
    "rcp_karaage_v1": ["닭다리살", "전분", "간장"],
}


def recipes(q):
    all_items = [
        {"recipe_id": key, "label": label, "verified": False}
        for key, label in RECIPES.items()
    ]
    found = [r for r in all_items if q.strip() in r["label"]]
    return {"items": found, "suggestions": [] if found else all_items}


def recommendations(body):
    have = {x.strip() for x in body.ingredients}
    items = []
    for recipe_id, required in REQUIRED.items():
        used = [x for x in required if x in have]
        if used:
            items.append(
                {
                    "recipe_id": recipe_id,
                    "label": RECIPES[recipe_id],
                    "verified": False,
                    "match_ratio": len(used) / len(required),
                    "used": used,
                    "missing": [x for x in required if x not in have],
                }
            )
    return {
        "items": sorted(
            items, key=lambda x: (-len(x["used"]), len(x["missing"]), x["recipe_id"])
        )
    }


async def unpack(request):
    media = request.headers.get("content-type", "").split(";")[0]
    if media == "application/json":
        try:
            link = MenuLink.model_validate(await request.json())
            url = urlsplit(link.url)
        except (ValueError, ValidationError):
            raise Failure(
                422, "INVALID_INPUT", "지원하는 영상 링크를 입력해 주세요."
            ) from None
        allowed = {
            "youtube.com",
            "www.youtube.com",
            "m.youtube.com",
            "youtu.be",
            "instagram.com",
            "www.instagram.com",
        }
        demand(
            url.scheme == "https"
            and url.hostname in allowed
            and not url.username
            and not url.password,
            "INVALID_INPUT",
            "지원하는 영상 링크를 입력해 주세요.",
            422,
        )
        return link.model_dump(), None
    demand(
        media == "multipart/form-data",
        "UNSUPPORTED_MEDIA_TYPE",
        "링크 또는 사진을 보내 주세요.",
        415,
    )
    async with request.form(max_files=1, max_fields=2) as form:
        kind = form.get("kind")
        photo = form.get("photo")
        demand(
            set(form) == {"kind", "photo"}
            and len(form.multi_items()) == 2
            and kind in ("ingredients_photo", "dish_photo")
            and isinstance(photo, UploadFile),
            "INVALID_INPUT",
            "사진 유형과 파일을 확인해 주세요.",
            422,
        )
        from starlette.concurrency import run_in_threadpool

        data, digest = await run_in_threadpool(clean_image, photo)
        return {"kind": kind, "sha256": digest}, data


def submit(db, owner, payload, data):
    values = {"kind": payload["kind"]}
    if data:
        values["image_ref"] = save_photo(data)
    else:
        values["url"] = payload["url"]
    job = enqueue(db, owner, None, "menu_recognition", values)
    return {"job_id": job["job_id"], "session_id": None, "plan_version": None}

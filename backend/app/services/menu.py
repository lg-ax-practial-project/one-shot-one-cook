from urllib.parse import urlsplit

from app.repositories.db import Failure, demand
from app.schemas.contracts import MenuLink
from app.services.jobs import enqueue
from app.services.photos import clean_image, save_photo
from app.services.sessions import RECIPES
from pydantic import ValidationError
from starlette.datastructures import UploadFile



def recipes(q):
    all_items = [
        {"recipe_id": key, "label": label, "verified": False}
        for key, label in RECIPES.items()
    ]
    found = [r for r in all_items if q.strip() in r["label"]]
    return {"items": found, "suggestions": [] if found else all_items}


def recommendations(body):
    from app.services.recommendations import legacy_matches
    return legacy_matches(body.ingredients)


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


def submit_plan_preview(db, owner, body):
    from app.core import config

    demand(config.AGENT_MENU_PLANNING, "FEATURE_DISABLED", "메뉴 조리 계획 미리보기가 꺼져 있어요.", 503)
    job = enqueue(db, owner, None, "menu_plan", body.model_dump())
    return {"job_id": job["job_id"], "session_id": None, "plan_version": None}


def submit(db, owner, payload, data):
    from app.core import config

    # Outside local/test the fixture would answer every link with the sample curry, which looks like
    # a real analysis. Say the feature is off instead (PR #130 backend review).
    demand(data or config.VIDEO_LINK_RECOGNITION_ENABLED or config.ENV in {"local", "test"},
           "FEATURE_DISABLED", "영상 링크 분석이 아직 열리지 않았어요. 메뉴 이름으로 찾아 주세요.", 503)
    values = {"kind": payload["kind"]}
    if data:
        values["image_ref"] = save_photo(data)
    else:
        values["url"] = payload["url"]
    job = enqueue(db, owner, None, "menu_recognition", values)
    return {"job_id": job["job_id"], "session_id": None, "plan_version": None}

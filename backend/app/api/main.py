import asyncio
import hashlib
import json
import logging
import secrets
import time
from contextlib import asynccontextmanager, suppress
from typing import Annotated, Literal

import psycopg

from app.core import config
from app.repositories import catalog, external_recipes, user_appliances
from app.repositories.db import (
    STORAGE_ERRORS, Failure, check_storage, decode, demand, ensure_owner, initialize, query, read, transaction,
)
from app.schemas.contracts import (
    StepImageFocus,
    VideoLinkRequest,
    Accepted,
    ApplianceModels,
    Cancel,
    Cancelled,
    ConsentAccepted,
    ConsentInput,
    CookingAnswer,
    CookingQuestion,
    CookingSpeech,
    CookingVoiceInput,
    CookingVoiceIntent,
    Created,
    SessionCreateRequest,
    ErrorResponse,
    ExternalRecipeDeleted,
    ExternalRecipeDetail,
    ExternalRecipes,
    Event,
    History,
    SessionDeleted,
    Ingredients,
    Job,
    Matches,
    Me,
    MenuAccepted,
    MenuLink,
    MenuPlanRequest,
    RecipeSearch,
    TextRecognitionRequest,
    TextRecognitionResult,
    ReferenceVideos,
    RegisterAppliance,
    Replan,
    Saved,
    Session,
    UserAppliance,
    UserAppliances,
    Version,
)
from app.services import catalog_embedding, consents, cooking_speech, cooking_voice, guests, menu, reference_video, sessions
from app.services.maintenance import dispatch, sweep
from app.services.photos import clean_image
from app.services import recommendations as recommendation_service
from app.services import preparation_help, text_recognition
from app.schemas.preparation_help import HelpResolution, PreparationHelp
from app.repositories.db import find
from app.schemas.recommendations import RecommendationInput, RecommendationPage
from fastapi import APIRouter, Depends, FastAPI, File, Form, Header, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response, HTMLResponse, RedirectResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import UUID4
from pydantic import BaseModel, Field
from app.services import app_login, google_login, kakao_login, google_code_login
from redis import Redis
from redis.exceptions import RedisError
from starlette.exceptions import HTTPException


async def maintain(storage_ready: bool):
    next_cleanup = 0
    while True:
        try:
            if not storage_ready:
                await asyncio.to_thread(initialize)
                storage_ready = True
            if time.monotonic() >= next_cleanup:
                await asyncio.to_thread(sweep)
                next_cleanup = time.monotonic() + 15
            await asyncio.to_thread(dispatch)
        except Exception as exc:
            logging.getLogger(__name__).warning(
                "Background delivery/cleanup delayed: %s", type(exc).__name__
            )
        await asyncio.sleep(0.5)


@asynccontextmanager
async def lifespan(app):
    try:
        initialize()
        storage_ready = True
    except STORAGE_ERRORS:
        logging.getLogger(__name__).warning("Storage unavailable at startup. Initialization will retry.")
        storage_ready = False
    task = asyncio.create_task(maintain(storage_ready))
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


errors = {n: {"model": ErrorResponse} for n in (401, 404, 409, 413, 415, 422, 429, 503)}
app = FastAPI(title="원샷원쿡 API 서버", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
api = APIRouter(responses=errors)
auth = HTTPBearer(auto_error=False)
redis = Redis.from_url(config.BROKER, socket_connect_timeout=2, socket_timeout=3)


def error(status, code, message):
    return JSONResponse(
        {"error": {"code": code, "message": message, "details": {}}}, status_code=status
    )


@app.exception_handler(Failure)
async def failure(request, exc):
    return error(exc.status, exc.code, exc.message)


@app.exception_handler(psycopg.Error)
async def postgres_error(request, exc):
    return error(503, "STORAGE_UNAVAILABLE", "데이터 저장소 연결을 확인해 주세요.")


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    return error(422, "INVALID_INPUT", "입력값을 확인해 주세요.")


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    return error(
        exc.status_code,
        "NOT_FOUND" if exc.status_code == 404 else "HTTP_ERROR",
        "요청을 확인해 주세요.",
    )


def owner(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(auth)],
):
    user = None
    if credentials:
        token = credentials.credentials
        user = config.TOKENS.get(token) or guests.resolve(token) or google_login.resolve(token)
    demand(user, "AUTH_REQUIRED", "인증 토큰을 확인해 주세요.", 401)
    photo = request.method == "POST" and (
        request.url.path.endswith("/photos")
        or (
            request.url.path.endswith("/menu-recognitions")
            and request.headers.get("content-type", "").startswith("multipart/")
        )
    )
    limits = [("all", 120)] + ([("photos", 10)] if photo else [])
    if request.url.path == "/v1/cooking-speech":
        limits.append(("speech", 20))
    try:
        bucket = int(time.time()) // 60
        with redis.pipeline() as pipe:
            for kind, _ in limits:
                key = f"rate:{user}:{kind}:{bucket}"
                pipe.incr(key).expire(key, 65)
            counts = pipe.execute()[::2]
    except RedisError:
        raise Failure(503, "QUEUE_UNAVAILABLE", "Redis에 연결할 수 없어요.") from None
    demand(
        all(c <= limit for c, (_, limit) in zip(counts, limits)),
        "RATE_LIMITED",
        "잠시 후 다시 시도해 주세요.",
        429,
    )
    return user


Owner = Annotated[str, Depends(owner)]
Key = Annotated[UUID4, Header(alias="Idempotency-Key")]


def public(model, data):
    return model.model_validate(
        {k: data[k] for k in model.model_fields if k in data}
    ).model_dump(mode="json")


def mutate(request, user, key, payload, model, action, status=200, event_id=None):
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()
    path = request.url.path
    scopes = [(request.method + " " + path, str(key))]
    if event_id:
        scopes.append(("event:" + path, str(event_id)))
    with transaction(owner=user) as db:
        response = None
        missing = []
        for scope, identifier in scopes:
            row = query(
                db,
                "SELECT * FROM receipts WHERE owner=? AND scope=? AND key=?",
                (user, scope, identifier),
            ).fetchone()
            if row and (
                scope.startswith("event:") or row["created"] > time.time() - 86400
            ):
                demand(
                    row["digest"] == digest,
                    "KEY_CONFLICT",
                    "같은 키로 다른 요청을 보냈어요.",
                )
                response = json.loads(row["body"])
                status = row["code"]
            else:
                missing.append((scope, identifier))
        if response is None:
            value = action(db)
            if isinstance(value, tuple):
                status, value = value
            response = public(model, value)
        if missing:
            ensure_owner(db, user)
        for scope, identifier in missing:
            query(
                db,
                """INSERT INTO receipts VALUES (?,?,?,?,?,?,?)
                   ON CONFLICT(owner, scope, key) DO UPDATE SET digest=excluded.digest,
                   code=excluded.code, body=excluded.body, created=excluded.created""",
                (
                    user,
                    scope,
                    identifier,
                    digest,
                    status,
                    json.dumps(response),
                    time.time(),
                ),
            )
    return JSONResponse(response, status_code=status)


@app.get("/health")
def health():
    return {"status": "ok", "broker": "redis", "agent_module": config.AGENT}


@app.get("/ready", responses={503: {"model": ErrorResponse}})
def ready():
    try:
        redis.ping()
    except RedisError:
        raise Failure(503, "QUEUE_UNAVAILABLE", "Redis 연결을 확인해 주세요.") from None
    try:
        with transaction(write=False) as db:
            check_storage(db)
    except STORAGE_ERRORS:
        raise Failure(503, "STORAGE_UNAVAILABLE", "데이터 저장소 연결을 확인해 주세요.") from None
    return {"status": "ready"}


@api.post("/v1/sessions", response_model=Created, status_code=202)
def create(request: Request, user: Owner, key: Key, body: SessionCreateRequest):
    return mutate(
        request,
        user,
        key,
        body.model_dump(exclude_none=True),
        Created,
        lambda db: sessions.create(db, user, body),
        202,
    )


@api.get("/v1/jobs/{job_id}", response_model=Job)
def job(user: Owner, job_id: str):
    with transaction(False) as db:
        record = read(db, "job", user, job_id)
        if record["type"] == "video_link":
            # Report the related session without registering a blocking session job.
            record = {**record, "session_id": record["input"]["session_id"]}
        return public(Job, record)


@api.get("/v1/sessions/{session_id}", response_model=Session)
def session(user: Owner, session_id: str):
    with transaction(False) as db:
        return public(Session, read(db, "session", user, session_id))


@api.post("/v1/sessions/{session_id}/questions", response_model=CookingAnswer,
          response_model_exclude_none=True)
def cooking_question(
    request: Request, user: Owner, session_id: str, body: CookingQuestion,
    key: Annotated[UUID4 | None, Header(alias="Idempotency-Key")] = None,
):
    """Read-only answer. A sync route runs in the worker thread pool, so a model call never blocks the loop.

    The optional Idempotency-Key reuses the receipts store: the same tap sent again returns the stored answer
    without another model call. The session is read once and never written.
    """
    scope = ("question " + request.url.path, str(key)) if key else None
    digest = hashlib.sha256(json.dumps(body.model_dump(mode="json"), sort_keys=True,
                                       ensure_ascii=False).encode()).hexdigest()
    with transaction(False) as db:
        current = read(db, "session", user, session_id)  # Owner check first: no answer for another user's session.
        if scope:
            row = query(db, "SELECT * FROM receipts WHERE owner=? AND scope=? AND key=?",
                        (user, *scope)).fetchone()
            if row and row["created"] > time.time() - 86400:
                demand(row["digest"] == digest, "KEY_CONFLICT", "같은 키로 다른 요청을 보냈어요.")
                return JSONResponse(json.loads(row["body"]), status_code=row["code"])
    response = public(CookingAnswer, sessions.answer_step_question(current, body))
    response = {k: v for k, v in response.items() if v is not None}
    if scope:
        with transaction(owner=user) as db:
            ensure_owner(db, user)
            query(db, """INSERT INTO receipts VALUES (?,?,?,?,?,?,?)
                         ON CONFLICT(owner, scope, key) DO UPDATE SET digest=excluded.digest,
                         code=excluded.code, body=excluded.body, created=excluded.created""",
                  (user, *scope, digest, 200, json.dumps(response, ensure_ascii=False), time.time()))
    return response


@api.post("/v1/sessions/{session_id}/voice-intent", response_model=CookingVoiceIntent)
def cooking_voice_intent(user: Owner, session_id: str, body: CookingVoiceInput):
    with transaction(False) as db:
        current = read(db, "session", user, session_id)
    return {"intent": cooking_voice.classify(current, body.text)}


def change(request, user, key, session_id, body, model, fn, event_id=None):
    def action(db):
        s = read(db, "session", user, session_id)
        return fn(db, user, s, body)

    return mutate(
        request,
        user,
        key,
        body.model_dump(mode="json"),
        model,
        action,
        event_id=event_id,
    )


@api.post("/v1/sessions/{session_id}/start", response_model=Session)
def start(request: Request, user: Owner, key: Key, session_id: str, body: Version):
    return change(request, user, key, session_id, body, Session, sessions.start)


@api.post("/v1/sessions/{session_id}/events", response_model=Session)
def events(request: Request, user: Owner, key: Key, session_id: str, body: Event):
    return change(
        request, user, key, session_id, body, Session, sessions.event, body.event_id
    )


@api.post(
    "/v1/sessions/{session_id}/photos", response_model=Accepted, status_code=202,
    responses={403: {"model": ErrorResponse}},
)
def photo(
    request: Request,
    user: Owner,
    key: Key,
    session_id: str,
    photo: Annotated[UploadFile, File()],
    task_id: Annotated[str, Form()],
    plan_version: Annotated[int, Form(ge=0)],
    retake_of_job_id: Annotated[str | None, Form()] = None,
):
    data, digest = clean_image(photo)
    scenario = "retake"
    if config.AGENT == "app.services.fixture_agent":
        for prefix in ("ask", "normal"):
            if (photo.filename or "").startswith(prefix + "_"):
                scenario = prefix
    payload = dict(
        task_id=task_id,
        plan_version=plan_version,
        retake_of_job_id=retake_of_job_id,
        sha256=digest,
        scenario=scenario,
    )

    def action(db):
        s = read(db, "session", user, session_id)
        consents.require(db, user)
        return sessions.photo(
            db, user, s, plan_version, task_id, retake_of_job_id, data, scenario
        )

    return mutate(request, user, key, payload, Accepted, action, 202)


@api.post("/v1/sessions/{session_id}/finish", response_model=Session)
def finish(request: Request, user: Owner, key: Key, session_id: str, body: Version):
    return change(request, user, key, session_id, body, Session, sessions.finish)


@api.post("/v1/sessions/{session_id}/cancel", response_model=Cancelled)
def cancel(request: Request, user: Owner, key: Key, session_id: str, body: Cancel):
    return change(request, user, key, session_id, body, Cancelled, sessions.cancel)


@api.post(
    "/v1/sessions/{session_id}/save",
    response_model=Saved,
    responses={201: {"model": Saved}, 403: {"model": ErrorResponse}},
)
def save(request: Request, user: Owner, key: Key, session_id: str, body: Version):
    def save_once(db, user, s, body):
        if s["state"] != "saved":
            consents.require(db, user, "history_storage")
        status = 200 if s["state"] == "saved" else 201
        return status, sessions.save(db, user, s, body)

    return change(request, user, key, session_id, body, Saved, save_once)


@api.get("/v1/sessions", response_model=History)
def history(
    user: Owner,
    state: Annotated[str, Query(pattern="^saved$")] = "saved",
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    with transaction(False) as db:
        predicate = "FROM records WHERE kind='session' AND owner=? AND (data ->> 'state')=?"
        total = query(db, "SELECT COUNT(*) AS total " + predicate, (user, state)).fetchone()["total"]
        rows = query(
            db,
            "SELECT data "
            + predicate
            + " ORDER BY (data ->> 'saved_at') DESC,id LIMIT ? OFFSET ?",
            (user, state, limit, offset),
        )
        return {
            "items": [public(Saved, decode(r["data"])) for r in rows],
            "limit": limit,
            "offset": offset,
            "total": total,
        }


@api.delete("/v1/sessions/{session_id}", response_model=SessionDeleted,
            responses={404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}})
def delete_saved_session(request: Request, user: Owner, key: Key, session_id: str):
    """Erase one saved dish from the user's cooking history (the record is removed from the DB)."""
    return mutate(request, user, key, {"session_id": session_id}, SessionDeleted,
                  lambda db: sessions.delete_saved(db, user, session_id))


@api.post("/v1/sessions/{session_id}/replan", response_model=Created, status_code=202)
def replan(request: Request, user: Owner, key: Key, session_id: str, body: Replan):
    return mutate(
        request,
        user,
        key,
        body.model_dump(),
        Created,
        lambda db: sessions.replan(
            db, user, read(db, "session", user, session_id), body
        ),
        202,
    )


@api.post("/v1/sessions/{session_id}/video-links", response_model=Accepted, status_code=202,
          responses={503: {"model": ErrorResponse}})
def video_links_submit(request: Request, user: Owner, key: Key, session_id: str, body: VideoLinkRequest):
    """Find step scenes in a chosen video, or automatically select one for the recipe."""
    from app.services import video_links

    return mutate(request, user, key, {"session_id": session_id, **body.model_dump()}, Accepted,
                  lambda db: video_links.submit(db, user, read(db, "session", user, session_id), body), 202)


@api.post("/v1/sessions/{session_id}/step-images/focus", status_code=200)
def step_image_focus(user: Owner, session_id: str, body: StepImageFocus):
    """P0 TASK 3: the step the user is looking at (parallel cooking) gets its picture next. No plan version change;
    the picture worker is woken when pictures are still being made."""
    from app.services import step_image_jobs

    with transaction(owner=user) as db:
        result = step_image_jobs.focus(db, user, read(db, "session", user, session_id), body.task_id)
    if result["pending"]:
        step_image_jobs.kick(user, session_id)
    return result


@app.post("/v1/guest-tokens", status_code=201, responses={403: {"model": ErrorResponse}, 429: {"model": ErrorResponse}})
def guest_token():
    return JSONResponse(guests.issue(), status_code=201, headers={"Cache-Control": "no-store"})


class GoogleLoginInput(BaseModel):
    credential: str = Field(min_length=1, max_length=16384)
    nonce: str = Field(min_length=32, max_length=128)


@app.post("/v1/auth/logout", status_code=204)
def logout(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(auth)]):
    demand(
        credentials is not None and google_login.revoke(credentials.credentials),
        "AUTH_REQUIRED", "회원 인증 토큰을 확인해 주세요.", 401,
    )
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@app.post("/v1/auth/google/challenge")
def google_challenge(request: Request):
    google_auth_limit(request)
    settings = google_login.challenge()
    response = JSONResponse(settings, headers={"Cache-Control": "no-store"})
    response.set_cookie("google_login_nonce", settings["nonce"], max_age=300,
                        httponly=True, secure=config.ENV not in {"local", "test"} or request.url.scheme == "https",
                        samesite="strict", path="/v1/auth/google")
    return response


@app.post("/v1/auth/google")
def google_sign_in(body: GoogleLoginInput, request: Request):
    google_auth_limit(request)
    import secrets
    cookie = request.cookies.get("google_login_nonce", "")
    demand(secrets.compare_digest(cookie, body.nonce),
           "GOOGLE_AUTH_FAILED", "구글 인증을 다시 진행해 주세요.", 401)
    response = JSONResponse(google_login.login(body.credential, body.nonce),
                            headers={"Cache-Control": "no-store"})
    response.delete_cookie("google_login_nonce", path="/v1/auth/google")
    return response


def google_auth_limit(request):
    client = request.client.host if request.client else "unknown"
    key = "rate:google:" + hashlib.sha256(client.encode()).hexdigest() + ":" + str(int(time.time()) // 60)
    try:
        with redis.pipeline() as pipe:
            pipe.incr(key).expire(key, 65)
            count, _ = pipe.execute()
    except RedisError:
        raise Failure(503, "QUEUE_UNAVAILABLE", "잠시 후 다시 로그인해 주세요.") from None
    demand(count <= 60, "RATE_LIMITED", "잠시 후 다시 로그인해 주세요.", 429)


@api.get("/v1/me", response_model=Me)
def me(user: Owner):
    with transaction(False) as db:
        consent = consents.get(db, user)
        demo_setup = find(db, "demo_appliance_setup", user, "current")
        row = query(
            db,
            """SELECT id FROM records WHERE kind='session' AND owner=?
            AND (data ->> 'state') IN ('planning','ready','cooking','plan_failed')""",
            (user,),
        ).fetchone()
    appliance_ids = []
    if config.DATABASE_URL:
        try:
            appliance_ids = [item["appliance_id"] for item in user_appliances.list_for(user)]
        except Failure as exc:
            if exc.code != "CATALOG_UNAVAILABLE":
                raise
            logging.getLogger(__name__).warning("Registered appliance lookup unavailable")
    return {
        "user_id": user,
        "active_session_id": row["id"] if row else None,
        "appliance_ids": appliance_ids,
        "consent": consent,
        "demo_appliance_status": demo_setup["status"] if demo_setup else None,
    }


@api.post("/v1/me/consents", response_model=ConsentAccepted, status_code=201)
def save_consent(request: Request, user: Owner, key: Key, body: ConsentInput):
    return mutate(
        request, user, key, body.model_dump(), ConsentAccepted,
        lambda db: consents.record(db, user, body), 201,
    )


@api.get("/v1/catalog/vector-search", tags=["카탈로그 샘플"])
def catalog_vector_search(
    user: Owner,
    q: Annotated[str, Query(min_length=1, max_length=100)],
    kind: Literal["dish", "appliance"] = "dish",
):
    """저장된 임베딩 샘플에서 유사한 후보를 최대 3개 조회해요."""
    query = q.strip()
    if not query:
        raise Failure(422, "INVALID_INPUT", "검색어를 입력해 주세요.")
    vector = catalog_embedding.query_vector(query)
    model = catalog_embedding.MODEL
    return {"model": model, "kind": kind, "items": catalog.similar(kind, model, vector)}


@api.get("/v1/appliance-models", response_model=ApplianceModels)
def appliance_models(user: Owner, category: Literal["induction", "microwave", "hybrid", "oven"] | None = None):
    return {"items": catalog.appliance_models(category)}


@api.get("/v1/user-appliances", response_model=UserAppliances)
def list_user_appliances(user: Owner):
    return {"items": user_appliances.list_for(user)}


@api.post("/v1/user-appliances", response_model=UserAppliance, status_code=201,
          responses={200: {"model": UserAppliance}})
def register_user_appliance(request: Request, user: Owner, key: Key, body: RegisterAppliance):
    model_code = body.model_code.strip().upper()
    demand(bool(model_code), "INVALID_INPUT", "가전 모델명을 입력해 주세요.", 422)
    return mutate(
        request, user, key, {"model_code": model_code, "source": body.source}, UserAppliance,
        lambda db: user_appliances.register(user, model_code, db=db), 201,
    )


@api.get("/v1/catalog/appliances/{model_code}")
def catalog_appliance(user: Owner, model_code: str):
    item = catalog.appliance(model_code)
    if item is None:
        raise Failure(404, "NOT_FOUND", "해당 가전 모델을 찾을 수 없어요.")
    return item


@api.get("/v1/catalog/recipes")
def catalog_recipes(
    user: Owner,
    q: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    ingredient: Annotated[
        list[Annotated[str, Query(min_length=1, max_length=60)]] | None,
        Query(max_length=60),
    ] = None,
):
    if ingredient is not None:
        names = sorted({value.strip().lower() for value in ingredient if value.strip()})
        demand(names, "INVALID_INPUT", "재료 이름을 입력해 주세요.", 422)
        return {"items": catalog.recommend_recipes(names)}
    query = (q or "").strip()
    if not query:
        raise Failure(422, "INVALID_INPUT", "검색어를 입력해 주세요.")
    return {"items": catalog.recipes(query)}


@api.post("/v1/recognitions/text", response_model=TextRecognitionResult)
def recognize_text(user: Owner, body: TextRecognitionRequest):
    return text_recognition.recognize(body.text.strip())


@api.post('/v1/recommendations',response_model=RecommendationPage)
def recommend(user: Owner,key: Key,body: RecommendationInput):
    return recommendation_service.submit(user,key,body)


@api.get('/v1/recommendations/{set_id}',response_model=RecommendationPage)
def more_recommendations(user: Owner,set_id: str,cursor: Annotated[str,Query(min_length=1,max_length=100)]):
    return recommendation_service.page(user,set_id,cursor)


@api.get("/v1/external-recipes", response_model=ExternalRecipes)
def my_external_recipes(user: Owner):
    """Web/video recipes saved to the user's account from a menu plan preview, newest first."""
    with transaction(False) as db:
        return {"items": [external_recipes.summary(r) for r in external_recipes.listing(db, user)]}


@api.get("/v1/external-recipes/{recipe_id}", response_model=ExternalRecipeDetail)
def my_external_recipe(user: Owner, recipe_id: str):
    with transaction(False) as db:
        return external_recipes.detail(external_recipes.get(db, user, recipe_id))


@api.delete("/v1/external-recipes/{recipe_id}", response_model=ExternalRecipeDeleted,
            responses={404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}})
def delete_external_recipe(request: Request, user: Owner, key: Key, recipe_id: str):
    return mutate(request, user, key, {"recipe_id": recipe_id}, ExternalRecipeDeleted,
                  lambda db: external_recipes.delete(db, user, recipe_id))


@api.post(
    "/v1/cooking-speech",
    response_class=Response,
    responses={200: {"content": {"audio/wav": {"schema": {"type": "string", "format": "binary"}}}}},
)
def synthesize_cooking_speech(user: Owner, body: CookingSpeech):
    text = body.text.strip()
    demand(text, "INVALID_INPUT", "읽을 조리 설명을 입력해 주세요.", 422)
    return Response(
        cooking_speech.synthesize(text),
        media_type="audio/wav",
        headers={"Cache-Control": "no-store"},
    )


@api.get("/v1/step-images/{image_path:path}", include_in_schema=True,
         responses={200: {"content": {"image/jpeg": {}}}, 404: {"model": ErrorResponse}})
def step_image(image_path: str):
    """Agent's bundled example picture for a cooking step (step-images/v1). Public: an <img> sends no token,
    and the pictures are generic examples, not user data. Only files inside the Agent asset folder are served."""
    from agent.step_images import local_file

    if image_path.startswith("generated/") and image_path.endswith(".jpg"):
        # P0 TASK 3: a picture generated and checked for a step (shared records + data volume). Name = content key.
        from app.services import step_image_jobs

        data = step_image_jobs.stored_bytes(image_path[len("generated/"):-len(".jpg")])
        if data is None:
            raise Failure(404, "NOT_FOUND", "그림을 찾을 수 없어요.")
        return Response(data, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=604800, immutable"})
    found = local_file("step-images/" + image_path)
    if found is None or found.suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp", ".svg"}:
        raise Failure(404, "NOT_FOUND", "그림을 찾을 수 없어요.")
    media = {".png": "image/png", ".webp": "image/webp", ".svg": "image/svg+xml"}.get(found.suffix.lower(), "image/jpeg")
    headers = {"Cache-Control": "public, max-age=86400"}
    if found.suffix.lower() == ".svg":  # our own guide drawings: no script may run even if opened directly
        headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'"
    return Response(found.read_bytes(), media_type=media, headers=headers)


@api.get("/v1/recipes", response_model=RecipeSearch)
def recipes(user: Owner, q: Annotated[str, Query(max_length=100)] = ""):
    return menu.recipes(q)


@api.get("/v1/preparation-help", response_model=HelpResolution)
def preparation_help_resolve(
    user: Owner,
    q: Annotated[str, Query(min_length=1, max_length=2000)],
    include_draft: bool = False,
):
    return preparation_help.resolve(q, include_draft)


@api.get("/v1/preparation-help/{help_id}", response_model=PreparationHelp)
def preparation_help_detail(
    user: Owner,
    help_id: str,
    include_draft: bool = False,
):
    return preparation_help.detail(help_id, include_draft)


@api.get("/v1/reference-video", response_model=ReferenceVideos, responses={502: {"model": ErrorResponse}})
def reference_videos(user: Owner, q: Annotated[str, Query(min_length=1, max_length=200)]):
    return reference_video.find(q, cache=redis)


@api.post("/v1/recipe-recommendations", response_model=Matches)
def recommendations(request: Request, user: Owner, key: Key, body: Ingredients):
    return mutate(
        request,
        user,
        key,
        body.model_dump(),
        Matches,
        lambda db: menu.recommendations(body),
    )


@api.post(
    "/v1/menu-recognitions",
    response_model=MenuAccepted,
    status_code=202,
    responses={403: {"model": ErrorResponse}},
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {"schema": MenuLink.model_json_schema()},
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["kind", "photo"],
                        "properties": {
                            "kind": {"enum": ["ingredients_photo", "dish_photo"]},
                            "photo": {"type": "string", "format": "binary"},
                        },
                    }
                },
            },
        }
    },
)
async def recognize(request: Request, user: Owner, key: Key):
    payload, data = await menu.unpack(request)

    def action(db):
        consents.require(db, user)
        return menu.submit(db, user, payload, data)

    return await asyncio.to_thread(
        mutate,
        request,
        user,
        key,
        payload,
        MenuAccepted,
        action,
        202,
    )


@api.post("/v1/menu-plans", response_model=MenuAccepted, status_code=202,
          responses={503: {"model": ErrorResponse}})
def menu_plan(request: Request, user: Owner, key: Key, body: MenuPlanRequest):
    """Read-only Agent plan preview for a menu name (DB first, unreviewed web recipe fallback)."""
    return mutate(request, user, key, body.model_dump(), MenuAccepted,
                  lambda db: menu.submit_plan_preview(db, user, body), 202)


app.include_router(api)


@app.get("/v1/auth/kakao/start")
def kakao_start(request: Request, handoff: Annotated[str, Query(alias="app", max_length=128)] = "",
                return_to: Annotated[str, Query(alias="return", pattern="^(app|web)$")] = "app"):
    google_auth_limit(request)
    return remember_app_handoff(kakao_redirect(), "kakao", handoff, return_to)


def remember_app_handoff(response, provider, handoff, return_to="app"):
    """The APK (return=app) or a phone's web page (return=web, no popup) signs in on a full page;
    remember where to hand the result."""
    if not handoff:
        return response
    demand(app_login.valid(handoff), "INVALID_REQUEST", "앱에서 로그인을 다시 시작해 주세요.", 400)
    secure = (kakao_login if provider == "kakao" else google_code_login).origin().startswith("https://")
    # The handoff cookie holds "web:<id>" when the web app waits for the result after its page comes back.
    response.set_cookie(provider + "_app_handoff", ("web:" if return_to == "web" else "") + handoff,
                        max_age=app_login.TTL, httponly=True, secure=secure, samesite="lax", path="/v1/auth/" + provider)
    return response


def app_login_page(request, provider, payload):
    """Return a page for the phone browser when the login started from the APK, else None."""
    handoff = request.cookies.get(provider + "_app_handoff", "")
    web_return = handoff.startswith("web:")
    handoff = handoff.removeprefix("web:")
    if not app_login.valid(handoff):
        return None
    done = isinstance(payload.get("token"), str) and payload["token"]
    if done:
        app_login.save(handoff, provider, payload)
    if web_return:
        # Back to the web app, which collects the token with the handoff it kept (never in the URL).
        origin = (kakao_login if provider == "kakao" else google_code_login).origin()
        response = RedirectResponse(origin + "/", status_code=303, headers={"Cache-Control": "no-store",
                                                                            "Referrer-Policy": "no-referrer"})
        response.delete_cookie(provider + "_app_handoff", path="/v1/auth/" + provider)
        return response
    text = ("로그인됐어요. 이 창을 닫고 원샷원쿡 앱으로 돌아가 주세요." if done
            else "로그인하지 못했어요. 원샷원쿡 앱으로 돌아가 다시 시도해 주세요.")
    response = HTMLResponse('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                            '<p style="font:18px/1.6 sans-serif;margin:48px 24px;text-align:center">' + text + '</p>',
                            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
                                     "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"})
    response.delete_cookie(provider + "_app_handoff", path="/v1/auth/" + provider)
    return response


class AppLoginInput(BaseModel):
    handoff: str = Field(min_length=32, max_length=128)


@app.post("/v1/auth/app-login")
def app_login_result(body: AppLoginInput):
    """The APK asks for its browser login result. 202 means the user is still signing in."""
    result = app_login.take(body.handoff)
    if result is None:
        return JSONResponse({"status": "pending"}, status_code=202, headers={"Cache-Control": "no-store"})
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


def kakao_redirect(*, request_nickname=True):
    state, url = kakao_login.begin(request_nickname=request_nickname)
    response = RedirectResponse(url, status_code=302, headers={"Cache-Control": "no-store"})
    response.set_cookie("kakao_login_state", state, max_age=300, httponly=True,
                        secure=kakao_login.origin().startswith("https://"), samesite="lax", path="/v1/auth/kakao")
    return response


@app.get("/v1/auth/kakao/callback")
def kakao_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    if error == "access_denied" and kakao_login.decline_nickname(state, request.cookies.get("kakao_login_state", "")):
        return kakao_redirect(request_nickname=False)
    payload = {"type": "onecook-kakao", "error": "카카오 로그인을 다시 시도해 주세요."}
    try:
        if not error:
            payload = {"type": "onecook-kakao", **kakao_login.complete(code, state, request.cookies.get("kakao_login_state", ""), include_profile=True)}
    except Failure:
        pass
    page = app_login_page(request, "kakao", payload)
    if page is not None:
        page.delete_cookie("kakao_login_state", path="/v1/auth/kakao")
        return page
    nonce = secrets.token_urlsafe(24)
    script = "if(window.opener){window.opener.postMessage(" + json.dumps(payload).replace("<", "\\u003c") + "," + json.dumps(kakao_login.origin()) + ");window.close();}"
    response = HTMLResponse('<!doctype html><meta charset="utf-8"><p>로그인 창으로 돌아가 주세요.</p><script nonce="' + nonce + '">' + script + '</script>', headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "Content-Security-Policy": "default-src 'none'; script-src 'nonce-" + nonce + "'; frame-ancestors 'none'; base-uri 'none'"})
    response.delete_cookie("kakao_login_state", path="/v1/auth/kakao")
    return response


@app.get("/v1/auth/google/start")
def google_code_start(request: Request, handoff: Annotated[str, Query(alias="app", max_length=128)] = "",
                      return_to: Annotated[str, Query(alias="return", pattern="^(app|web)$")] = "app"):
    google_auth_limit(request)
    state, url = google_code_login.begin()
    response = RedirectResponse(url, status_code=302, headers={"Cache-Control": "no-store"})
    response.set_cookie("google_code_state", state, max_age=300, httponly=True,
                        secure=google_code_login.origin().startswith("https://"), samesite="lax", path="/v1/auth/google")
    return remember_app_handoff(response, "google", handoff, return_to)


@app.get("/v1/auth/google/callback")
def google_code_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    payload = {"type": "onecook-google", "error": "구글 로그인을 다시 시도해 주세요."}
    try:
        if not error:
            payload = {"type": "onecook-google", **google_code_login.complete(code, state, request.cookies.get("google_code_state", ""))}
    except Failure:
        pass
    page = app_login_page(request, "google", payload)
    if page is not None:
        page.delete_cookie("google_code_state", path="/v1/auth/google")
        return page
    nonce = secrets.token_urlsafe(24)
    script = "if(window.opener){window.opener.postMessage(" + json.dumps(payload).replace("<", "\\u003c") + "," + json.dumps(google_code_login.origin()) + ");window.close();}"
    response = HTMLResponse('<!doctype html><meta charset="utf-8"><p>로그인 창으로 돌아가 주세요.</p><script nonce="' + nonce + '">' + script + '</script>', headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "Content-Security-Policy": "default-src 'none'; script-src 'nonce-" + nonce + "'; frame-ancestors 'none'; base-uri 'none'"})
    response.delete_cookie("google_code_state", path="/v1/auth/google")
    return response


@app.post("/v1/user-appliances/demo-sync")
def local_thinq_demo_sync(request: Request, user: Owner):
    from app.services import thinq_demo
    google_auth_limit(request)
    return thinq_demo.sync(user)

import base64
import io
import wave
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import ANY, Mock
from uuid import uuid4

import pytest
import httpx
from redis.exceptions import ConnectionError
from app.api import main
from app.core import config
from app.repositories.db import initialize, put, query, read, transaction
from app.schemas.contracts import PhotoOutput
from app.services import cooking_speech, fixture_agent, maintenance, reference_photo, reference_video
from app.workers.jobs import process
from fastapi.testclient import TestClient
from PIL import Image

from tests.smoke import CONSENT, PLAN


@pytest.fixture()
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA", tmp_path)
    initialize()
    main.app.dependency_overrides[main.owner] = lambda: "user_demo_01"
    # Synchronous admission only. Tests choose when deliveries arrive.
    client = TestClient(main.app)
    assert post(client, "/v1/me/consents", CONSENT).status_code == 201
    yield client
    main.app.dependency_overrides.clear()
    client.close()


def post(api, url, body, key=None):
    return api.post(url, json=body, headers={"Idempotency-Key": key or str(uuid4())})


def test_preparation_help_read_only_contract(api, monkeypatch):
    from app.repositories import preparation_help
    item = {"help_id": "dice", "version": 1, "category": "technique", "title": "깍둑썰기",
            "aliases": [], "description": "예시", "steps": ["일정하게 썰어요"],
            "tips": [{"label": "원샷 TIP!", "text": "크기를 맞춰요"}],
            "image_refs": [], "source": {}, "status": "draft"}
    lookup = Mock(return_value={"dice": item})
    monkeypatch.setattr(preparation_help, "find", lookup)
    response = api.get("/v1/preparation-help", params={"q": "감자를 깍뚝썰어 주세요", "include_draft": True})
    assert response.status_code == 200
    assert [row["help_id"] for row in response.json()["items"]] == ["dice"]
    assert [row["help_id"] for row in response.json()["matches"]] == ["dice"]
    lookup.assert_called_once_with(
        ["dice", "hand_safety", "knife_parts", "thin_cut_tips", "knife_cautions"], include_draft=True)


def test_appliance_registration_contract_and_idempotency(api, monkeypatch):
    model = {"model_code": "BEF3WWQT", "display_name": "LG 인덕션", "appliance_type": "induction"}
    item = {**model, "appliance_id": "app_test", "connection": "not_connected", "is_demo": False}
    models = Mock(return_value=[model])
    register = Mock(return_value=(201, item))
    monkeypatch.setattr(main.catalog, "appliance_models", models)
    monkeypatch.setattr(main.user_appliances, "register", register)
    monkeypatch.setattr(main.user_appliances, "list_for",
                        lambda owner: [item] if owner == "user_demo_01" else [])
    if not config.DATABASE_URL:
        monkeypatch.setattr(config, "DATABASE_URL", "fixture")
    assert api.get("/v1/appliance-models?category=induction").json() == {"items": [model]}
    models.assert_called_once_with("induction")
    key = str(uuid4())
    body = {"model_code": " bef3wwqt ", "source": "catalog"}
    assert post(api, "/v1/user-appliances", body, key).status_code == 201
    assert post(api, "/v1/user-appliances", body, key).json() == item
    assert post(api, "/v1/user-appliances", {"model_code": "OTHER"}, key).status_code == 409
    register.assert_called_once_with("user_demo_01", "BEF3WWQT", db=ANY)
    assert api.get("/v1/user-appliances").json() == {"items": [item]}
    assert api.get("/v1/me").json()["appliance_ids"] == ["app_test"]
    main.app.dependency_overrides[main.owner] = lambda: "other_guest"
    assert api.get("/v1/user-appliances").json() == {"items": []}
    assert api.get("/v1/me").json()["appliance_ids"] == []


def test_reference_recipe_recommendations(api, monkeypatch):
    expected = [{"recipe_id": "db-1", "title": "감자조림", "missing": ["간장"]}]

    def recommend(ingredients):
        assert ingredients == ["감자", "양파"]
        return expected

    monkeypatch.setattr(main.catalog, "recommend_recipes", recommend)
    response = api.get(
        "/v1/catalog/recipes",
        params=[("ingredient", " 양파 "), ("ingredient", "감자"), ("ingredient", "감자")],
    )
    assert response.json() == {"items": expected}
    assert api.get("/v1/catalog/recipes").status_code == 422


def test_catalog_recommendations_use_edited_ingredients(monkeypatch):
    from contextlib import nullcontext

    def recipe(id_, title, names):
        return {"recipe_id": id_, "dish_id":"dish-"+id_,"version":1,"title": title, "verification": "imported",
                "steps":[{"instruction":"원문 단계"}],
                "ingredients": [{"key":str(i),"name": name, "group": "주재료"} for i,name in enumerate(names)]}

    pancakes = recipe("pancakes", "감자당근전", ["감자", "당근"])
    curry = recipe("curry", "카레라이스", ["감자", "당근", "카레가루", "쌀"])
    unrelated = recipe("unrelated", "다른 요리", ["소금", "물", "식용유", "소고기"])
    conn = Mock()
    conn.execute.return_value.fetchall.return_value = [pancakes, curry, unrelated]
    conn.execute.return_value.fetchone.return_value={"roles":None,"popularity":None}
    monkeypatch.setattr(main.catalog, "read_catalog", lambda: nullcontext(conn))
    monkeypatch.setattr(main.catalog, "_recipes_by_id",
                        lambda _, ids: {row["recipe_id"]: row for row in [pancakes, curry]})

    before = main.catalog.recommend_recipes(["감자", "당근", "소금", "물", "식용유"])
    after = main.catalog.recommend_recipes(["감자", "당근", "카레 분말", "소금", "물", "식용유"])
    assert [row["recipe_id"] for row in before] == ["pancakes", "curry"]
    assert [row["recipe_id"] for row in after] == ["curry", "pancakes"]
    assert after[0]["used"] == ["감자", "당근", "카레가루"]
    assert after[0]["missing"] == ["쌀"]


def test_curry_rice_title_is_ranked_above_other_curry_dishes(monkeypatch):
    from contextlib import nullcontext

    conn = Mock()
    conn.execute.return_value.fetchall.return_value = [
        {"recipe_id": "a", "title": "웰빙카레죽"},
        {"recipe_id": "b", "title": "카레라이스"},
    ]
    monkeypatch.setattr(main.catalog, "read_catalog", lambda: nullcontext(conn))
    assert main.catalog.recipes("카레")[0]["recipe_id"] == "b"
    assert main.catalog.recipes("카레 라이스")[0]["recipe_id"] == "b"


@pytest.mark.parametrize("observation", [
    {"status": "identified", "dish_name": "카레라이스", "retake": None},
    {"status": "identified", "dish_name": "치킨 가라아게", "retake": None},
    {"status": "retake", "dish_name": None,
     "retake": {"reason_code": "BLUR", "reason": "사진이 흐려요.",
                "guidance": "접시 전체에 초점을 맞춰 주세요."}},
    {"status": "unclear", "dish_name": None, "retake": None},
])
def test_dish_photo_job_returns_observation_instead_of_fixture(api, monkeypatch, observation):
    import json

    from types import SimpleNamespace

    from agent.recognition import menu_flow, vision

    def catalog_lookup(data, **kwargs):
        name = data["text"]
        return (
            {"status": "CANDIDATES", "issues": [], "candidates": [
                {"recipe_id": "recipe_test", "recipe_version": 2, "menu_name": name},
            ]},
            {"request": SimpleNamespace(kind="TEXT"), "method": "title", "query": name},
        )

    monkeypatch.setattr(menu_flow, "_recognize", catalog_lookup)

    monkeypatch.setattr(config, "INGREDIENT_RECOGNITION_ENABLED", True)
    monkeypatch.setenv("RECOGNITION_VISION_PROVIDER", "openai")
    monkeypatch.setenv("RECOGNITION_VISION_MODEL", "test-model")
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")

    def analyze(model, prompt, schema, *, image, **kwargs):
        assert model == "test-model"
        assert image.mime_type == "image/jpeg"
        return json.dumps(observation)

    monkeypatch.setattr(vision, "generate_structured", analyze)
    photo = io.BytesIO()
    Image.new("RGB", (64, 64), "gray").save(photo, "PNG")
    accepted = api.post(
        "/v1/menu-recognitions", data={"kind": "dish_photo"},
        files={"photo": ("test.png", photo.getvalue(), "image/png")},
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert accepted.status_code == 202
    job_id = accepted.json()["job_id"]
    process.run("user_demo_01", job_id, 0)
    job = api.get(f"/v1/jobs/{job_id}").json()
    assert job["status"] == "completed"
    assert job["result"]["source"] == "openai"
    matched = observation["status"] == "identified"
    assert job["result"]["recipe_ids"] == (["recipe_test"] if matched else [])
    assert job["result"]["decision"] == ("DB_MATCH" if matched else "NO_FALLBACK")
    if matched:
        assert job["result"]["candidates"][0]["recipe_version"] == 2
    assert job["result"]["dish_name"] == observation["dish_name"]
    assert job["result"]["retake"] == observation["retake"]
    assert job["result"]["next_action"] == {
        "identified": "confirm_menu", "retake": "retake", "unclear": "search_by_name",
    }[observation["status"]]


def test_dish_photo_job_uses_mock_without_openai_key(api, monkeypatch):
    from agent.recognition import menu_flow, vision

    monkeypatch.setattr(menu_flow, "_recognize", lambda *a, **kw: ({"candidates": []}, {}))

    monkeypatch.setattr(config, "INGREDIENT_RECOGNITION_ENABLED", True)
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("RECOGNITION_VISION_PROVIDER", "mock")
    monkeypatch.setenv("RECOGNITION_MOCK_SCENARIO", "success")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    openai = Mock(side_effect=AssertionError("Mock must not access OpenAI"))
    monkeypatch.setattr(vision, "generate_structured", openai)
    photo = io.BytesIO()
    Image.new("RGB", (64, 64), "gray").save(photo, "PNG")
    accepted = api.post(
        "/v1/menu-recognitions", data={"kind": "dish_photo"},
        files={"photo": ("test.png", photo.getvalue(), "image/png")},
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert accepted.status_code == 202
    job_id = accepted.json()["job_id"]
    process.run("user_demo_01", job_id, 0)
    job = api.get(f"/v1/jobs/{job_id}").json()
    assert job["status"] == "completed"
    assert job["result"]["source"] == "mock"
    assert job["result"]["dish_name"] == "카레라이스"
    assert job["result"]["next_action"] == "confirm_menu"
    openai.assert_not_called()


def test_reference_recipe_runs_through_completion_and_history(api, monkeypatch):
    monkeypatch.setattr(main.catalog, "recipe_by_id", lambda _: {
        "title": "카레라이스", "steps": [
            {"seq": 2, "instruction": "다음 단계"}, {"seq": 1, "instruction": "첫 단계"},
        ],
    })
    request = {"guide_mode": "reference", "recipe_ids": ["recipe-demo"],
               "servings": 1, "appliance_ids": []}
    accepted = post(api, "/v1/sessions", request)
    assert accepted.status_code == 202
    session_id, job_id = (accepted.json()[field] for field in ("session_id", "job_id"))
    process.run("user_demo_01", job_id, 0)
    assert api.get(f"/v1/jobs/{job_id}").json()["status"] == "completed"
    path = f"/v1/sessions/{session_id}"
    state = api.get(path).json()
    assert state["recipe_title"] == "카레라이스"
    assert state["guide_mode"] == "reference"
    assert [step["label"] for step in state["tasks"]] == ["첫 단계", "다음 단계"]
    state = post(api, path + "/start", {"plan_version": state["plan_version"]}).json()
    before_questions = state
    question = {"question": "다음엔 뭐 해야 해?", "task_id": state["tasks"][0]["task_id"]}
    assert api.post(path + "/questions", json=question).json() == {
        "answer": "다음 단계", "state_changed": False,
    }
    assert api.post(path + "/questions", json={"question": "지금 뭐 해?"}).json() == {
        "answer": "첫 단계", "state_changed": False,
    }
    assert api.get(path).json() == before_questions
    for current in state["tasks"]:
        state = post(api, path + "/events", {
            "type": "task_completed", "event_id": str(uuid4()),
            "task_id": current["task_id"], "plan_version": state["plan_version"],
        }).json()
    state = post(api, path + "/finish", {"plan_version": state["plan_version"]}).json()
    assert post(api, path + "/save", {"plan_version": state["plan_version"]}).status_code == 201
    assert api.get("/v1/sessions").json()["items"][0]["session_id"] == session_id
    main.app.dependency_overrides[main.owner] = lambda: "other_guest"
    assert api.get(path).status_code == 404
    assert api.get("/v1/sessions").json()["items"] == []


@pytest.mark.parametrize("auto_generate", [None, True])
def test_detailed_plan_round_trips_and_cannot_start(api, monkeypatch, auto_generate):
    from app.services import detailed_planning
    from app.schemas.contracts import DetailedPlanResult

    monkeypatch.setattr(config, "DETAILED_PLANNING_ENABLED", True)
    result = DetailedPlanResult.model_validate({
        "contract_version": "planning-3.0",
        "task_drafts": [],
        "plan_status": "LIMITED",
        "execution_trace": [{"node": "validate_plan"}],
        "plan": {
            "data_mode": "live", "execution_ready": False, "plan_status": "LIMITED",
            "cooking_tasks": [{"task_id": "step-1", "appliance_setting_ref": "heat-1"}],
            "appliance_settings": [{
                "setting_id": "heat-1", "task_ids": ["step-1"], "final_setting": None,
                "candidate_setting": {"heat_level": 6},
            }],
            "validation_issues": [{
                "code": "APPLIANCE_UNVERIFIED", "location": "heat-1",
                "reason": "검증 필요", "severity": "limitation",
            }],
        },
    })
    run = Mock(return_value=result)
    monkeypatch.setattr(detailed_planning, "run", run)
    request = {
        "guide_mode": "detailed", "recipe_ids": ["catalog-recipe"],
        "servings": 2, "appliance_ids": ["registered-device"],
    }
    if auto_generate is not None:
        request["auto_generate"] = auto_generate
    response = post(api, "/v1/sessions", request)
    assert response.status_code == 202
    accepted = response.json()
    process.run("user_demo_01", accepted["job_id"], 0)
    process.run("user_demo_01", accepted["job_id"], 0)
    assert run.call_count == 1 and run.call_args.args[0] == "user_demo_01"
    assert run.call_args.args[1].get("auto_generate") is auto_generate
    path = f"/v1/sessions/{accepted['session_id']}"
    job = api.get(f"/v1/jobs/{accepted['job_id']}").json()
    session = api.get(path).json()
    assert job["status"] == "completed"
    assert job["result"] == session["planning_result"] == result.model_dump()
    assert session["state"] == "plan_failed" and not session["tasks"]
    assert post(api, path + "/start", {"plan_version": session["plan_version"]}).status_code == 409
    main.app.dependency_overrides[main.owner] = lambda: "other_guest"
    assert api.get(path).status_code == 404
    assert api.get(f"/v1/jobs/{accepted['job_id']}").status_code == 404


def test_reference_session_photo_uses_current_step_and_supports_retake(api, monkeypatch):
    monkeypatch.setattr(main.catalog, "recipe_by_id", lambda _: {
        "title": "카레라이스", "steps": [
            {"seq": 1, "instruction": "소스를 끓인다"},
            {"seq": 2, "instruction": "밥에 소스를 얹는다"},
        ],
    })
    provider = Mock()
    provider.observe.side_effect = [
        '{"visibility":"blur","cue":null}',
        '{"visibility":"clear","cue":"small_bubbles"}',
        '{"visibility":"clear","cue":"small_bubbles"}',
    ]
    monkeypatch.setattr(reference_photo, "OpenAIVisionProvider", lambda: provider)
    created = post(api, "/v1/sessions", {
        "guide_mode": "reference", "recipe_ids": ["recipe-demo"],
        "servings": 1, "appliance_ids": [],
    }).json()
    path = f"/v1/sessions/{created['session_id']}"
    process.run("user_demo_01", created["job_id"], 0)
    ready = api.get(path).json()
    state = post(api, path + "/start", {"plan_version": ready["plan_version"]}).json()
    task_id = state["tasks"][0]["task_id"]
    assert state["tasks"][1]["photo_allowed"] is True
    photo = io.BytesIO()
    Image.new("RGB", (32, 32)).save(photo, "JPEG")

    def upload(target, plan_version, parent=None):
        form = {"task_id": target, "plan_version": plan_version}
        if parent:
            form["retake_of_job_id"] = parent
        return api.post(
            path + "/photos", data=form,
            files={"photo": ("normal_image.jpg", photo.getvalue(), "image/jpeg")},
            headers={"Idempotency-Key": str(uuid4())},
        )

    def result(response):
        assert response.status_code == 202
        job_id = response.json()["job_id"]
        process.run("user_demo_01", job_id, 0)
        job = api.get(f"/v1/jobs/{job_id}").json()
        assert job["status"] == "completed"
        return job

    assert upload(state["tasks"][1]["task_id"], state["plan_version"]).status_code == 409
    first = result(upload(task_id, state["plan_version"]))
    assert first["result"]["next_action"] == "RETAKE"
    assert first["result"]["unknown_reason"] == "BLUR"
    latest = api.get(path).json()
    assert upload(task_id, state["plan_version"], first["job_id"]).status_code == 409
    second = result(upload(task_id, latest["plan_version"], first["job_id"]))
    assert second["result"]["judgement"] == "UNKNOWN"
    assert second["result"]["next_action"] == "MEASURE"
    assert "작은 기포" in second["result"]["message"]
    assert [task["state"] for task in api.get(path).json()["tasks"]] == ["active", "pending"]
    assert provider.observe.call_count == 2
    for call in provider.observe.call_args_list:
        assert "카레라이스" in call.args[1]
        assert "소스를 끓인다" in call.args[1]
        assert "밥에 소스를 얹는다" not in call.args[1]

    latest = api.get(path).json()
    advanced = post(api, path + "/events", {
        "type": "task_completed", "event_id": str(uuid4()),
        "task_id": task_id, "plan_version": latest["plan_version"],
    })
    assert advanced.status_code == 200
    reviewed = result(upload(task_id, advanced.json()["plan_version"]))
    assert reviewed["result"]["next_action"] == "MEASURE"
    assert "소스를 끓인다" in provider.observe.call_args.args[1]
    latest = api.get(path).json()
    acknowledged = post(api, path + "/events", {
        "type": "photo_result_acknowledged", "event_id": str(uuid4()),
        "task_id": task_id, "job_id": reviewed["job_id"],
        "plan_version": latest["plan_version"],
    })
    assert acknowledged.status_code == 200
    assert [task["state"] for task in acknowledged.json()["tasks"]] == ["done", "active"]


def test_reference_video_ranks_embeddable_candidates_and_caches_results(api, monkeypatch):
    from hashlib import sha256

    from agent.reference_video.search import YouTubeClient

    cache = Mock()
    digest = sha256("감자조림".encode()).hexdigest()
    entries = {f"reference-video:v1:{digest}": '{"videos":[]}'}
    cache.get.side_effect = entries.get
    cache.setex.side_effect = lambda key, ttl, value: entries.update({key: value})
    monkeypatch.setattr(main, "redis", cache)
    calls = []
    rows = [
        ("a", 300, "1", True),
        ("b", 200, "1", True),
        ("c", 200, "20", True),
        ("d", 100, None, True),
        ("e", 900, "90", False),
    ]

    def youtube(request):
        operation = request.url.path.rsplit("/", 1)[1]
        calls.append(operation)
        if operation == "search":
            assert request.url.params["videoEmbeddable"] == "true"
            if request.url.params["q"] == "없는 메뉴 만드는 법":
                return httpx.Response(200, json={"items": []})
            assert request.url.params["q"] == "감자조림 만드는 법"
            return httpx.Response(200, json={"items": [
                {"id": {"videoId": letter * 11}} for letter, *_ in rows
            ]})
        return httpx.Response(200, json={"items": [
            {
                "id": letter * 11,
                "snippet": {"title": f"감자조림 만드는 법 {letter}"},
                "status": {"privacyStatus": "public", "embeddable": embeddable, "uploadStatus": "processed"},
                "contentDetails": {"duration": "PT5M"},
                "statistics": {"viewCount": str(views), **({"likeCount": likes} if likes is not None else {})},
            }
            for letter, views, likes, embeddable in rows
        ]})

    path = "/v1/reference-video"
    with httpx.Client(transport=httpx.MockTransport(youtube)) as client:
        monkeypatch.setattr(reference_video, "YouTubeClient", lambda **kwargs: YouTubeClient(
            client=client, api_key="test-only", **kwargs,
        ))
        response = api.get(path, params={"q": " 감자조림 "})
        assert response.status_code == 200
        assert response.json() == {"videos": [
            {"title": f"감자조림 만드는 법 {letter}", "url": "https://www.youtube.com/watch?v=" + letter * 11}
            for letter in ("a", "c", "b")
        ]}
        assert api.get(path, params={"q": "감자조림"}).json() == response.json()
        assert api.get(path, params={"q": "없는 메뉴"}).json() == {"videos": []}
        assert api.get(path, params={"q": "없는 메뉴"}).json() == {"videos": []}
        assert api.get(path, params={"q": " "}).status_code == 422
        assert calls == ["search", "videos", "search"]
        assert f"reference-video:v3:{digest}" in entries


def test_reference_video_lists_the_verified_video_first_even_when_search_is_down(api, monkeypatch):
    monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
    cache = Mock()
    cache.get.return_value = None
    monkeypatch.setattr(main, "redis", cache)
    response = api.get("/v1/reference-video", params={"q": "치킨 가라아게"})
    assert response.status_code == 200
    assert response.json()["videos"][0]["url"] == "https://www.youtube.com/watch?v=CB65iFGgqhw"
    cache.setex.assert_not_called()


def test_reference_video_title_list_keeps_the_daily_reserve(api, monkeypatch):
    from agent.reference_video.quota import DailyQuota
    from app.services import video_links

    class Store(dict):
        def put(self, key, value):
            self[key] = value

    class NoYouTube:
        counts = {}

        def __init__(self, **kwargs):
            pass

        def get(self, *args, **kwargs):
            raise AssertionError("no YouTube call past the daily reserve")

    quota = DailyQuota(Store(), youtube_units=1000, youtube_reserve=900, gemini_calls=0, day=lambda: "d")
    quota.record("youtube_units", 50)
    monkeypatch.setattr(video_links, "daily_quota", lambda: quota)
    monkeypatch.setattr(reference_video, "YouTubeClient", NoYouTube)
    cache = Mock()
    cache.get.return_value = None
    monkeypatch.setattr(main, "redis", cache)
    response = api.get("/v1/reference-video", params={"q": "감자조림"})
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "YOUTUBE_QUOTA_RESERVED"
    cache.setex.assert_not_called()


def test_reference_video_reports_missing_provider_config(api, monkeypatch):
    monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
    cache = Mock()
    cache.get.return_value = None
    monkeypatch.setattr(main, "redis", cache)
    response = api.get("/v1/reference-video", params={"q": "감자조림"})
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "YOUTUBE_NOT_CONFIGURED"
    cache.setex.assert_not_called()


def test_cooking_speech_returns_gemini_wav(api, monkeypatch):
    audio = io.BytesIO()
    with wave.open(audio, "wb") as wav:
        wav.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
        wav.writeframes(bytes(240))

    def synthesize(url, *, headers, json, timeout):
        assert headers["x-goog-api-key"] == "test-only"
        assert json["model"] == "gemini-3.8-flash-tts"
        assert json["generation_config"]["speech_config"] == [{"voice": "Enya"}]
        assert json["input"][0]["content"][0]["text"] == "감자를 썰어요."
        return httpx.Response(
            200, request=httpx.Request("POST", url),
            json={"steps": [{"content": [{
                "type": "audio", "data": base64.b64encode(audio.getvalue()).decode(),
            }]}]},
        )

    monkeypatch.setenv("GEMINI_API_KEY", "test-only")
    monkeypatch.setattr(cooking_speech.httpx, "post", synthesize)
    response = api.post("/v1/cooking-speech", json={"text": "감자를 썰어요."})
    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/wav"
    assert response.content == audio.getvalue()


def test_consent_is_required_and_separate_by_user(api):
    main.app.dependency_overrides[main.owner] = lambda: "user_demo_02"
    link = {"kind": "link", "url": "https://youtu.be/example"}
    assert api.get("/v1/me").json()["consent"] is None
    assert post(api, "/v1/menu-recognitions", link).status_code == 403
    key = str(uuid4())
    first = post(api, "/v1/me/consents", CONSENT, key)
    assert first.status_code == 201
    assert post(api, "/v1/me/consents", CONSENT, key).json() == first.json()
    assert api.get("/v1/me").json()["consent"]["items"]["test_photo_storage"] is False
    assert post(api, "/v1/menu-recognitions", link).status_code == 202


@pytest.mark.parametrize(
    ("status", "retake_code"),
    [("SUCCESS", None), ("RETAKE_REQUIRED", "BLUR"), ("NOT_INGREDIENT", "NOT_INGREDIENT")],
)
def test_ingredient_recognition_preserves_the_versioned_result(api, monkeypatch, status, retake_code):
    from app.schemas.ingredient_recognition import IngredientRecognitionOutput
    from app.workers import jobs

    monkeypatch.setattr(config, "INGREDIENT_RECOGNITION_ENABLED", True)
    success = status == "SUCCESS"
    expected = {
        "schema_version": "ingredient-recognition/v1",
        "status": status,
        "ingredients": [{"name": "감자"}] if success else [],
        "uncertain_ingredients": [{"name": "대파", "reason": "일부 가려짐"}] if success else [],
        "retake": None if success else {
            "reason_code": retake_code,
            "reason": "재료를 확인하기 어려워요.",
            "guidance": "밝은 곳에서 재료 전체를 찍어 주세요.",
        },
    }

    def recognize(data):
        assert (config.DATA / data["image_ref"]).is_file()
        assert data["session_id"] is None
        assert data["task_id"] is None
        return IngredientRecognitionOutput.model_validate(expected)

    monkeypatch.setattr(jobs, "recognize_ingredients", recognize)
    photo = io.BytesIO()
    Image.new("RGB", (64, 64), "gray").save(photo, "PNG")
    accepted = api.post(
        "/v1/menu-recognitions",
        data={"kind": "ingredients_photo"},
        files={"photo": ("test.png", photo.getvalue(), "image/png")},
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert accepted.status_code == 202
    job_id = accepted.json()["job_id"]
    process.run("user_demo_01", job_id, 0)
    result = api.get(f"/v1/jobs/{job_id}").json()
    assert result["status"] == "completed"
    assert result["result"] == expected
    assert result["error"] is None


def test_history_requires_its_own_consent(api):
    path, state = start(api)
    for current in state["tasks"]:
        state = post(
            api, path + "/events",
            {"type": "task_completed", "event_id": str(uuid4()),
             "task_id": current["task_id"], "plan_version": state["plan_version"]},
        ).json()
    finished = post(api, path + "/finish", {"plan_version": state["plan_version"]}).json()
    payload = {"plan_version": finished["plan_version"]}
    consent = {**CONSENT, "items": {**CONSENT["items"], "history_storage": False}}
    assert post(api, "/v1/me/consents", consent).status_code == 201
    assert post(api, path + "/save", payload).status_code == 403
    assert post(api, "/v1/me/consents", CONSENT).status_code == 201
    assert post(api, path + "/save", payload).status_code == 201


def finish_and_save(api):
    path, state = start(api)
    for current in state["tasks"]:
        state = post(
            api, path + "/events",
            {"type": "task_completed", "event_id": str(uuid4()),
             "task_id": current["task_id"], "plan_version": state["plan_version"]},
        ).json()
    finished = post(api, path + "/finish", {"plan_version": state["plan_version"]}).json()
    assert post(api, path + "/save", {"plan_version": finished["plan_version"]}).status_code == 201
    return path


def test_user_deletes_saved_dish_and_its_records_are_erased(api):
    path = finish_and_save(api)
    session_id = path.rsplit("/", 1)[1]
    with transaction(False) as db:
        job_ids = [r["id"] for r in query(
            db, "SELECT id FROM records WHERE kind='job' AND owner=?", ("user_demo_01",)).fetchall()]
    assert job_ids and api.get("/v1/sessions").json()["total"] == 1
    key = str(uuid4())
    deleted = api.delete(path, headers={"Idempotency-Key": key})
    assert deleted.status_code == 200 and deleted.json() == {"session_id": session_id, "deleted": True}
    again = api.delete(path, headers={"Idempotency-Key": key})
    assert again.status_code == 200 and again.json() == deleted.json()  # same tap, same answer
    assert api.get("/v1/sessions").json() == {"items": [], "limit": 20, "offset": 0, "total": 0}
    assert api.get(path).status_code == 404
    assert all(api.get(f"/v1/jobs/{job_id}").status_code == 404 for job_id in job_ids)
    with transaction(False) as db:
        left = query(db, "SELECT COUNT(*) AS total FROM records WHERE id=?", (session_id,)).fetchone()["total"]
        scopes = [r["scope"] for r in query(
            db, "SELECT scope FROM receipts WHERE owner=?", ("user_demo_01",)).fetchall()]
    assert left == 0
    assert [scope for scope in scopes if session_id in scope] == ["DELETE " + path]
    assert api.delete(path, headers={"Idempotency-Key": str(uuid4())}).status_code == 404
    assert api.get("/v1/me").json()["active_session_id"] is None


def test_only_my_saved_dish_can_be_deleted(api):
    _, path = plan(api)
    unsaved = api.delete(path, headers={"Idempotency-Key": str(uuid4())})
    assert unsaved.status_code == 409 and unsaved.json()["error"]["code"] == "SESSION_NOT_SAVED"
    assert api.get(path).status_code == 200
    post(api, path + "/cancel", {"plan_version": 1, "reason": "user_stop"})
    saved = finish_and_save(api)
    main.app.dependency_overrides[main.owner] = lambda: "other_guest"
    assert api.delete(saved, headers={"Idempotency-Key": str(uuid4())}).status_code == 404
    main.app.dependency_overrides[main.owner] = lambda: "user_demo_01"
    assert api.get("/v1/sessions").json()["total"] == 1


def test_saved_dish_with_running_job_is_kept(api):
    path = finish_and_save(api)
    session_id = path.rsplit("/", 1)[1]
    with transaction(owner="user_demo_01") as db:
        put(db, "job", "user_demo_01", "job_running", {
            "job_id": "job_running", "session_id": None, "type": "video_link", "status": "queued",
            "input": {"session_id": session_id}, "attempt": 0, "deadline": 9e12})
    busy = api.delete(path, headers={"Idempotency-Key": str(uuid4())})
    assert busy.status_code == 409 and busy.json()["error"]["code"] == "SESSION_JOB_ACTIVE"
    assert api.get("/v1/sessions").json()["total"] == 1


def test_browser_preflight_allows_app_request(api):
    response = api.options(
        "/v1/sessions",
        headers={
            "Origin": "https://frontend.example",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Authorization, Idempotency-Key",
        },
    )
    assert response.status_code == 200
    assert response.headers["Access-Control-Allow-Origin"] == "*"
    assert "idempotency-key" in response.headers["Access-Control-Allow-Headers"].lower()


def test_parallel_deliveries_only_call_agent_once(api, monkeypatch):
    owner = "user_demo_01"
    job_id = post(api, "/v1/sessions", PLAN).json()["job_id"]
    started = Event()
    release = Event()
    calls = []
    run_plan = fixture_agent.run_plan

    def run_once(data):
        calls.append(data["job_id"])
        started.set()
        assert release.wait(timeout=5)
        return run_plan(data)

    monkeypatch.setattr(fixture_agent, "run_plan", run_once)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(process.run, owner, job_id, 0)
        try:
            assert started.wait(timeout=5)
            process.run(owner, job_id, 0)
        finally:
            release.set()
        first.result(timeout=5)
    assert calls == [job_id]
    result = api.get(f"/v1/jobs/{job_id}").json()
    assert result["status"] == "completed"
    assert result["plan_version"] == 1


def test_expired_execution_requeues_and_fences_old_delivery(api):
    owner = "user_demo_01"
    job_id = post(api, "/v1/sessions", PLAN).json()["job_id"]
    with transaction() as db:
        job = read(db, "job", owner, job_id)
        job.update(status="processing", execution_id="lost", execution_expires_at=1)
        put(db, "job", owner, job_id, job)
    maintenance.sweep()
    with transaction(write=False) as db:
        assert query(db, "SELECT attempt FROM outbox WHERE job=?", (job_id,)).fetchone()["attempt"] == 1
    process.run(owner, job_id, 0)
    assert api.get(f"/v1/jobs/{job_id}").json()["status"] == "queued"
    process.run(owner, job_id, 1)
    assert api.get(f"/v1/jobs/{job_id}").json()["status"] == "completed"


def test_unknown_photo_cannot_advance():
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="cannot advance"):
        PhotoOutput.model_validate(
            {
                "status": "completed",
                "judgement": "UNKNOWN",
                "unknown_reason": "BLUR",
                "next_action": "GO_NEXT",
                "message": "test",
            }
        )


def test_liveness_and_readiness_with_redis_outage(api, monkeypatch):
    monkeypatch.setattr(main.redis, "ping", lambda: True)
    assert api.get("/ready").json() == {"status": "ready"}

    def unavailable():
        raise ConnectionError("simulated Redis outage")

    monkeypatch.setattr(main.redis, "ping", unavailable)
    assert api.get("/health").status_code == 200
    response = api.get("/ready")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "QUEUE_UNAVAILABLE"


def test_health_schema_documents_only_applicable_responses(api):
    paths = api.get("/openapi.json").json()["paths"]
    assert set(paths["/health"]["get"]["responses"]) == {"200"}
    assert set(paths["/ready"]["get"]["responses"]) == {"200", "503"}
    assert "401" in paths["/v1/sessions"]["post"]["responses"]


def test_liveness_and_readiness_with_storage_outage(tmp_path, monkeypatch):
    if config.RECORDS_BACKEND == "postgresql":
        monkeypatch.setattr(config, "DATABASE_URL", "")
    unavailable_path = tmp_path / "unavailable"
    unavailable_path.touch()
    monkeypatch.setattr(config, "DATA", unavailable_path)
    monkeypatch.setattr(main.redis, "ping", lambda: True)
    with TestClient(main.app) as client:
        assert client.get("/health").status_code == 200
        response = client.get("/ready")
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "STORAGE_UNAVAILABLE"


def test_concurrent_session_creation_and_replay(api):
    key = str(uuid4())
    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(pool.map(lambda _: post(api, "/v1/sessions", PLAN, key), range(4)))
    assert all(response.status_code == 202 for response in responses)
    assert len({response.json()["job_id"] for response in responses}) == 1
    assert post(api, "/v1/sessions", PLAN).json()["error"]["code"] == "ACTIVE_SESSION_EXISTS"
    with transaction(False) as db:
        assert db.execute("SELECT COUNT(*) AS total FROM outbox").fetchone()["total"] == 1


def plan(api):
    j = post(api, "/v1/sessions", PLAN).json()
    process.run("user_demo_01", j["job_id"], 0)
    path = "/v1/sessions/" + j["session_id"]
    return j, path


@pytest.mark.parametrize("status", ["LIMITED", "BLOCKED", "READY"])
def test_planning_preview_is_opt_in_and_cannot_start_cooking(api, monkeypatch, status):
    from app.services import planning_preview

    payload = {"recipe_ids": [planning_preview.SAMPLE_RECIPE_ID], "servings": 2, "appliance_ids": []}
    monkeypatch.setattr(config, "PLANNING_FIXTURE", False)
    assert post(api, "/v1/sessions", payload).status_code == 422

    monkeypatch.setattr(config, "PLANNING_FIXTURE", True)
    preview = {
        "contract_version": "planning-3.0",
        "task_drafts": [],
        "plan": {
            "data_mode": "fixture",
            "execution_ready": status == "READY",
            "plan_status": status,
            "validation_issues": [{
                "code": "CURATED_MISSING", "location": "recipe",
                "reason": "Missing reviewed recipe", "severity": "limitation",
            }],
            "ingredients": [{"name": "감자"}],
        },
        "plan_status": status,
        "execution_trace": [],
    }
    monkeypatch.setattr(planning_preview, "run", lambda _: preview)
    accepted = post(api, "/v1/sessions", payload)
    assert accepted.status_code == 202
    ids = accepted.json()
    process.run("user_demo_01", ids["job_id"], 0)
    job = api.get(f"/v1/jobs/{ids['job_id']}").json()
    if status == "READY":
        assert job["status"] == "failed"
        assert job["error"]["code"] == "AGENT_CONTRACT_ERROR"
        assert job["result"] is None
    else:
        assert job["status"] == "completed"
        assert job["result"] == preview

    path = f"/v1/sessions/{ids['session_id']}"
    session = api.get(path).json()
    assert session["state"] == "plan_failed"
    assert session["tasks"] == []
    assert post(api, path + "/start", {"plan_version": session["plan_version"]}).status_code == 409


def start(api):
    _, path = plan(api)
    s = post(api, path + "/start", {"plan_version": 1}).json()
    return path, s


def send(api, path, s, body=b"", filename="normal_image", key=None):
    if not body:
        f = io.BytesIO()
        Image.new("RGB", (32, 32), "blue").save(f, "JPEG")
        body = f.getvalue()
    return api.post(
        path + "/photos",
        data={"task_id": s["tasks"][0]["task_id"], "plan_version": s["plan_version"]},
        files={"photo": (filename, body, "image/jpeg")},
        headers={"Idempotency-Key": key or str(uuid4())},
    )


@pytest.mark.parametrize(("text", "expected"), [
    ("다음으로 넘어가자", "next_step"),
    ("그럼 다음 단계로 진행해 주세요.", "next_step"),
    ("다음엔 뭐 해야 해?", "cooking_question"),
    ("지금 뭘 해야 해?", "cooking_question"),
    ("다음으로 넘어가지 마", "no_action"),
    ("다음으로 넘어가지 말라고 했어", "no_action"),
    ("다음으로 넘어가자고 했어", "no_action"),
    ("다음으로 넘어가자? 아직 아니야", "no_action"),
    ("불났어, 다음으로 넘어가자", "no_action"),
    ("다음", "next_step"),
    ("이 단계는 끝났으니 다음으로 넘겨줘", "next_step"),
    ("이전 단계 좀 보여줘", "previous_step"),
    ("방금 설명 한 번만 더 해줄래?", "repeat_step"),
    ("깍둑썰기 어떻게 하는지 도움말 열어줘", "open_preparation_help"),
    ("더보기", "open_preparation_help"),
    ("이 단계 사진 좀 찍어줄래", "photo_check"),
    ("확인", "confirm_safety"),
    ("확인 안 했어요", "no_action"),
    ("확인?", "no_action"),
    ("뭐라고?", "repeat_step"),
])
def test_cooking_voice_intent_is_read_only(api, monkeypatch, text, expected):
    monkeypatch.setattr(config, "OPENAI_API_KEY", "")
    path, before = start(api)
    response = api.post(path + "/voice-intent", json={"text": text})
    assert response.status_code == 200
    assert response.json() == {"intent": expected}
    assert api.get(path).json() == before


def test_cooking_voice_does_not_move_ready_or_other_users_session(api):
    _, path = plan(api)
    body = {"text": "다음으로 넘어가자"}
    assert api.post(path + "/voice-intent", json=body).json() == {"intent": "no_action"}
    main.app.dependency_overrides[main.owner] = lambda: "other_guest"
    assert api.post(path + "/voice-intent", json=body).status_code == 404


def test_queue_receipt_replay_and_conflict(api):
    key = str(uuid4())
    a = post(api, "/v1/sessions", PLAN, key)
    assert a.status_code == 202
    assert post(api, "/v1/sessions", PLAN, key).json() == a.json()
    assert (
        post(api, "/v1/sessions", {**PLAN, "servings": 3}, key).json()["error"]["code"]
        == "KEY_CONFLICT"
    )
    with transaction(False) as db:
        assert db.execute("SELECT count(*) AS total FROM outbox").fetchone()["total"] == 1


def test_schema_and_owner(api):
    assert post(api, "/v1/sessions", {**PLAN, "typo": True}).status_code == 422
    j, path = plan(api)
    main.app.dependency_overrides[main.owner] = lambda: "user_demo_02"
    for url in (path, "/v1/jobs/" + j["job_id"]):
        assert api.get(url).status_code == 404


def test_version_and_idempotent_event(api):
    path, s = start(api)
    payload = {
        "plan_version": 2,
        "event_id": str(uuid4()),
        "type": "task_completed",
        "task_id": s["tasks"][0]["task_id"],
    }
    first = post(api, path + "/events", payload)
    assert first.status_code == 200
    assert post(api, path + "/events", payload).json() == first.json()
    assert (
        post(api, path + "/finish", {"plan_version": 2}).json()["error"]["code"]
        == "VERSION_CONFLICT"
    )
    assert post(api, path + "/finish", {"plan_version": 3}).status_code == 409


def test_old_job_and_duplicate_delivery(api):
    path, s = start(api)
    old = send(api, path, s).json()["job_id"]
    latest = send(api, path, s).json()["job_id"]
    process.run("user_demo_01", old, 0)
    assert api.get("/v1/jobs/" + old).json()["error"]["code"] == "STALE_JOB"
    process.run("user_demo_01", latest, 0)
    before = api.get(path).json()
    process.run("user_demo_01", latest, 0)
    assert api.get(path).json() == before
    assert before["plan_version"] == 3
    assert api.get("/v1/jobs/" + latest).json()["result"]["next_action"] == "GO_NEXT"
    maintenance.sweep()
    assert not list((config.DATA / "photos").glob("*"))


def test_cancel_discards_late_result(api):
    path, s = start(api)
    job = send(api, path, s).json()["job_id"]
    c = post(api, path + "/cancel", {"plan_version": 2, "reason": "user_stop"})
    assert c.status_code == 200
    process.run("user_demo_01", job, 0)
    assert api.get(path).json()["state"] == "cancelled"
    assert api.get("/v1/jobs/" + job).json()["status"] == "failed"


def test_image_and_multipart_idempotency(api):
    path, s = start(api)
    assert send(api, path, s, b"not an image").status_code == 415
    assert send(api, path, s, b"x" * (5 * 1024 * 1024 + 1)).status_code == 413
    key = str(uuid4())
    assert send(api, path, s, key=key).json() == send(api, path, s, key=key).json()


def test_outbox_replay_and_replan(api, monkeypatch):
    j, path = plan(api)
    calls = []

    def offline(*args):
        raise OSError("broker offline")

    monkeypatch.setattr(maintenance, "publish", offline)
    with pytest.raises(OSError):
        maintenance.dispatch()
    monkeypatch.setattr(maintenance, "publish", lambda *args: calls.append(args))
    maintenance.dispatch()
    maintenance.dispatch()
    assert len(calls) == 1 and calls[0][1] == j["job_id"]
    again = post(api, path + "/replan", {"plan_version": 1, "servings": 3})
    assert again.status_code == 202
    process.run("user_demo_01", again.json()["job_id"], 0)
    assert api.get(path).json()["state"] == "ready"


def test_independent_menu_job_and_link_validation(api):
    assert (
        post(
            api, "/v1/menu-recognitions", {"kind": "link", "url": "file:///etc/passwd"}
        ).status_code
        == 422
    )
    res = post(
        api,
        "/v1/menu-recognitions",
        {"kind": "link", "url": "https://youtu.be/DEMOCOOK001"},
    )
    assert res.status_code == 202 and res.json()["plan_version"] is None
    job = res.json()["job_id"]
    process.run("user_demo_01", job, 0)
    assert api.get("/v1/jobs/" + job).json()["result"]["source"] == "fixture"
    assert api.get("/v1/recipes", params={"q": "없는 메뉴"}).json()["items"] == []


def test_failed_agent_result_is_not_applied(api, monkeypatch):
    from app.services import fixture_agent

    monkeypatch.setattr(fixture_agent, "run_plan", lambda data: {"broken": True})
    j = post(api, "/v1/sessions", PLAN).json()
    process.run("user_demo_01", j["job_id"], 0)
    assert (
        api.get("/v1/jobs/" + j["job_id"]).json()["error"]["code"]
        == "AGENT_CONTRACT_ERROR"
    )
    s = api.get("/v1/sessions/" + j["session_id"]).json()
    assert s["state"] == "plan_failed" and not s["tasks"]


def test_auth_required(api):
    main.app.dependency_overrides.clear()
    assert api.get("/v1/me").json()["error"]["code"] == "AUTH_REQUIRED"


def test_menu_plan_preview_is_read_only_and_off_by_default(api, monkeypatch):
    body = {"menu": "치킨 가라아게", "servings": 2}
    assert post(api, "/v1/menu-plans", body).json()["error"]["code"] == "FEATURE_DISABLED"
    monkeypatch.setattr(config, "AGENT_MENU_PLANNING", True)
    preview = {"schema_version": "menu-plan-preview/v1", "menu": "치킨 가라아게", "origin": "external",
               "plan_status": "READY", "executable": False, "issues": [],
               "tasks": [{"task_id": "t1", "label": "PREP", "instruction": "손질", "depends_on": []}],
               "external_source": {"url": "https://example.com/r", "human_reviewed": False}}
    from app.workers import jobs
    monkeypatch.setattr(jobs, "run_menu_plan", lambda data: ({**preview, "menu": data["menu"]}, None))
    accepted = post(api, "/v1/menu-plans", body)
    assert accepted.status_code == 202 and accepted.json()["session_id"] is None
    job_id = accepted.json()["job_id"]
    process.run("user_demo_01", job_id, 0)
    job = api.get(f"/v1/jobs/{job_id}").json()
    assert job["type"] == "menu_plan" and job["status"] == "completed"
    assert job["result"]["executable"] is False and job["result"]["tasks"][0]["task_id"] == "t1"
    monkeypatch.setattr(jobs, "run_menu_plan", lambda data: ({**preview, "executable": True}, None))
    job_id = post(api, "/v1/menu-plans", body).json()["job_id"]
    process.run("user_demo_01", job_id, 0)
    assert api.get(f"/v1/jobs/{job_id}").json()["error"]["code"] == "AGENT_CONTRACT_ERROR"


def test_step_photo_compares_observed_cut_with_requested_shape(monkeypatch):
    from types import SimpleNamespace

    provider = Mock()
    provider.observe.return_value = '{"visibility":"clear","cue":"julienned"}'
    monkeypatch.setattr(reference_photo, "OpenAIVisionProvider", lambda: provider)
    monkeypatch.setattr(reference_photo, "StoredImageResolver",
                        lambda: SimpleNamespace(resolve=lambda _: b"", limits=None))
    monkeypatch.setattr(reference_photo, "preprocess_image", lambda *_: None)
    data = SimpleNamespace(image_ref="mock", retakes=0)
    result = reference_photo.check_reference_photo(data, "소고기 카레", "당근을 깍뚝썰기 하세요.")
    assert result.check_kind == "cutting"
    assert "가늘고 긴 조각" in result.message
    assert "작은 네모 모양" in result.message
    assert "내부 익힘" not in result.message
    assert result.judgement == "UNKNOWN"
    prompt = provider.observe.call_args.args[1]
    assert "요구한 모양과 달라도 대상은 맞다" in prompt
    provider.observe.return_value = '{"visibility":"wrong_target","cue":null}'
    retake = reference_photo.check_reference_photo(data, "카레", "당근을 깍뚝썰기 하세요.")
    assert retake.next_action == "RETAKE"
    assert retake.check_kind == "cutting"
    assert "재료 조각" in retake.message
    provider.observe.return_value = '{"visibility":"clear","cue":"golden_surface"}'
    heating = reference_photo.check_reference_photo(data, "소고기 카레", "소고기를 볶아요.")
    assert heating.check_kind == "doneness"
    assert "노릇해" in heating.message
    assert "속까지 익었는지 알 수 없어요" in heating.message

    # Even if the model returns a cutting cue, it is ignored in a heating step.
    provider.observe.return_value = '{"visibility":"clear","cue":"sliced"}'
    for action in ("COOK", None):
        heating = reference_photo.check_reference_photo(
            data, "카레", "냄비에 버터를 넣고 썰어 놓은 쇠고기와 채소를 볶으세요.",
            step_action=action,
        )
        assert heating.check_kind == "doneness"
        assert "얇게" not in heating.message
        assert "속까지 익었는지 알 수 없어요" in heating.message
        assert heating.judgement == "UNKNOWN"


def test_meat_photo_prefers_visible_pink_and_keeps_doneness_unconfirmed(monkeypatch):
    from types import SimpleNamespace

    provider = Mock()
    monkeypatch.setattr(reference_photo, "OpenAIVisionProvider", lambda: provider)
    monkeypatch.setattr(reference_photo, "StoredImageResolver",
                        lambda: SimpleNamespace(resolve=lambda _: b"", limits=None))
    monkeypatch.setattr(reference_photo, "preprocess_image", lambda *_: None)
    data = SimpleNamespace(image_ref="mock", retakes=0)
    instruction = "썰어 놓은 쇠고기와 채소를 볶으세요."

    provider.observe.return_value = '{"visibility":"clear","cue":"pink_meat_surface"}'
    result = reference_photo.check_reference_photo(data, "카레", instruction, step_action="COOK")
    assert result.check_kind == "doneness"
    assert "고기 조각의 표면에 분홍빛" in result.message
    assert "식품용 온도계" in result.message
    assert result.judgement == "UNKNOWN"
    assert result.next_action == "MEASURE"
    prompt = provider.observe.call_args.args[1]
    assert "pink_meat_surface와 dark_surface를 모두" in prompt
    assert "화력을 한 단계" not in result.message

    provider.observe.return_value = (
        '{"visibility":"clear","cue":null,"meat_surface_cues":["dark_surface","pink_meat_surface"]}'
    )
    combined = reference_photo.check_reference_photo(data, "카레", instruction, step_action="COOK")
    assert "분홍빛" in combined.message
    assert "어두운 부분" in combined.message
    assert "화력을 한 단계 낮추는 것을 고려" in combined.message
    assert "식품용 온도계" in combined.message
    assert "분홍빛" in combined.sections.observation
    assert "어두운 부분" in combined.sections.observation
    assert "화력을 한 단계" in combined.sections.heat_adjustment
    assert "식품용 온도계" in combined.sections.doneness
    assert combined.sections.guidance is None
    assert combined.judgement == "UNKNOWN"
    assert combined.next_action == "MEASURE"
    assert '"small_bubbles"' not in prompt

    provider.observe.return_value = '{"visibility":"clear","cue":"small_bubbles"}'
    result = reference_photo.check_reference_photo(data, "카레", instruction, step_action="COOK")
    assert "작은 기포" not in result.message
    assert result.judgement == "UNKNOWN"


def test_photo_supported_only_for_implemented_observations():
    assert reference_photo.supports_photo("당근을 깍둑썰기 해요.", "PREP")
    assert reference_photo.supports_photo("썰어 놓은 쇠고기를 볶아요.", "COOK")
    assert reference_photo.supports_photo("소스를 끓여요.")
    assert not reference_photo.supports_photo("카레 가루를 찬물에 풀어요.", "PREP")
    assert not reference_photo.supports_photo("카레 가루를 찬물에 풀어요.")
    assert not reference_photo.supports_photo("밥 위에 카레를 얹어요.")


def test_voice_context_uses_model_but_cannot_authorize_safety_or_advance(api, monkeypatch):
    from app.services import cooking_voice

    monkeypatch.setattr(config, "OPENAI_API_KEY", "test-only")
    model = Mock(side_effect=['{"intent":"repeat_step"}', '{"intent":"next_step"}'])
    monkeypatch.setattr(cooking_voice, "generate_structured", model)
    path, before = start(api)
    assert api.post(path + "/voice-intent", json={"text": "잘 못 들었는데?"}).json() == {"intent": "repeat_step"}
    assert "current_step" in model.call_args.args[1]
    assert api.post(path + "/voice-intent", json={"text": "음 그거"}).json() == {"intent": "no_action"}
    assert api.get(path).json() == before

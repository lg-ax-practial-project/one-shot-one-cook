"""External (web/video) recipe snapshots: stored per user, never in the catalog. No external call."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from agent.recognition.external_recipe import planning_source_from_external
from app.core import config
from app.repositories import external_recipes
from app.repositories.db import Failure, initialize, query, transaction


def web_source(body="닭다리살 300g\n간장 1큰술\n1. 닭을 썬다.\n2. 튀긴다."):
    item = lambda name, amount: SimpleNamespace(name=name, amount_text=amount, group=None)  # noqa: E731
    return planning_source_from_external(
        {"title": "치킨 가라아게", "servings": 2,
         "ingredients": [item("닭다리살", "300g"), item("간장", "1큰술")],
         "steps": ["닭을 한입 크기로 썬다.", "170도 기름에 튀긴다."]},
        url="https://example.com/karaage", page_title="치킨 가라아게 만들기", body=body,
        retrieved_at="2026-12-17T01:00:00+00:00")


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA", tmp_path)
    initialize()
    with transaction() as conn:
        yield conn


def test_saves_the_agent_snapshot_unchanged_and_reads_it_back(db):
    source = web_source()
    record = external_recipes.save(db, "user_a", source)
    assert record["recipe_id"] == source["recipe_id"] and record["recipe_id"].startswith("ext-")
    assert record["origin"] == "web" and record["human_reviewed"] is False
    assert record["source_url"] == "https://example.com/karaage" and record["retrieved_at"]
    assert record["planning_source"] == source
    assert external_recipes.get(db, "user_a", source["recipe_id"])["planning_source"] == source


@pytest.mark.parametrize("stated, stored", [("2", 2), ("2.5", 2.5)])
def test_stated_servings_from_verification_are_stored(db, stated, stored):
    """verify_extraction returns servings as Decimal (page says "N인분"). The snapshot used to keep the Decimal and
    json.dumps in save() raised TypeError, failing every such web recipe with AGENT_CONTRACT_ERROR."""
    from decimal import Decimal

    item = lambda name, amount: SimpleNamespace(name=name, amount_text=amount, group=None)  # noqa: E731
    source = planning_source_from_external(
        {"title": "똠얌꿍", "servings": Decimal(stated),
         "ingredients": [item("새우", "200g"), item("피시소스", "2큰술")],
         "steps": ["새우를 손질한다.", "육수에 넣고 끓인다."]},
        url="https://example.com/tomyum", page_title="똠얌꿍 만들기", body="새우 200g 피시소스 2큰술",
        retrieved_at="2026-12-18T01:00:00+00:00")
    assert source["base_servings"] == stored and type(source["base_servings"]) is type(stored)
    record = external_recipes.save(db, "user_a", source)
    assert record["planning_source"]["base_servings"] == stored


def test_same_snapshot_twice_is_one_record(db):
    source = web_source()
    first = external_recipes.save(db, "user_a", source)
    again = external_recipes.save(db, "user_a", deepcopy(source))
    assert again == first
    rows = query(db, "SELECT count(*) AS n FROM records WHERE kind='external_recipe'", ()).fetchone()
    assert rows["n"] == 1


def test_same_recipe_fetched_later_reuses_the_stored_snapshot(db):
    source = web_source()
    first = external_recipes.save(db, "user_a", source)
    later = deepcopy(source)
    later["source"]["retrieved_at"] = "2026-12-18T09:00:00+00:00"
    again = external_recipes.save(db, "user_a", later)
    assert again == first and again["recipe_id"] == source["recipe_id"]
    rows = query(db, "SELECT count(*) AS n FROM records WHERE kind='external_recipe'", ()).fetchone()
    assert rows["n"] == 1


def test_same_id_with_other_content_is_kept_as_a_separate_snapshot(db, caplog):
    source = web_source()
    external_recipes.save(db, "user_a", source)
    changed = deepcopy(source)
    changed["steps"][1]["instruction"] = "200도 기름에 튀긴다."
    changed["source"]["retrieved_at"] = "2026-12-18T09:00:00+00:00"
    with caplog.at_level("INFO"):
        variant = external_recipes.save(db, "user_a", changed)
    assert variant["recipe_id"].startswith(source["recipe_id"] + "-") and len(variant["recipe_id"]) <= 80
    assert "changed=steps,source.retrieved_at" in caplog.text and "200도" not in caplog.text
    # The original is untouched; the variant is exactly what was previewed, under its own id.
    assert external_recipes.get(db, "user_a", source["recipe_id"])["planning_source"] == source
    stored_variant = external_recipes.get(db, "user_a", variant["recipe_id"])["planning_source"]
    assert stored_variant["steps"] == changed["steps"] and stored_variant["recipe_id"] == variant["recipe_id"]
    assert changed["recipe_id"] == source["recipe_id"]  # the caller's dict is not modified
    # The same variant again (even fetched later) is that one record, not a third.
    later = deepcopy(changed)
    later["source"]["retrieved_at"] = "2026-12-19T09:00:00+00:00"
    assert external_recipes.save(db, "user_a", later)["recipe_id"] == variant["recipe_id"]
    rows = query(db, "SELECT count(*) AS n FROM records WHERE kind='external_recipe'", ()).fetchone()
    assert rows["n"] == 2


def test_another_users_snapshot_is_not_found(db):
    source = web_source()
    external_recipes.save(db, "user_a", source)
    with pytest.raises(Failure) as error:
        external_recipes.get(db, "user_b", source["recipe_id"])
    assert error.value.status == 404


def test_catalog_recipe_ids_are_never_read_here(db):
    with pytest.raises(Failure) as error:
        external_recipes.get(db, "user_a", "MF-8-v1")
    assert error.value.status == 404


def test_a_stored_snapshot_that_changed_is_not_used(db):
    source = web_source()
    external_recipes.save(db, "user_a", source)
    row = query(db, "SELECT data FROM records WHERE kind='external_recipe'", ()).fetchone()
    import json
    data = json.loads(row["data"])
    data["planning_source"]["ingredients"][0]["amount_text"] = "3kg"
    query(db, "UPDATE records SET data=? WHERE kind='external_recipe'", (json.dumps(data, ensure_ascii=False),))
    with pytest.raises(Failure) as error:
        external_recipes.get(db, "user_a", source["recipe_id"])
    assert error.value.code == "EXTERNAL_RECIPE_CORRUPTED"


@pytest.mark.parametrize("change, reason", [
    (lambda s: s.update(recipe_id="MF-8-v1"), "recipe_id"),
    (lambda s: s.update(verification="imported"), "verification"),
    (lambda s: s["source"].update(kind="db"), "source.kind"),
    (lambda s: s["source"].update(db_registered=True), "source.review"),
    (lambda s: s["source"].update(human_reviewed=True), "source.review"),
    (lambda s: s["source"].update(url=""), "source.url"),
    (lambda s: s.update(ingredients=[]), "ingredients"),
    (lambda s: s.update(steps=[{"seq": 1, "instruction": " "}]), "steps"),
])
def test_only_a_complete_external_snapshot_is_accepted(db, change, reason):
    source = web_source()
    change(source)
    with pytest.raises(Failure) as error:
        external_recipes.save(db, "user_a", source)
    assert error.value.status == 422 and reason in str(error.value.message)
    assert query(db, "SELECT count(*) AS n FROM records", ()).fetchone()["n"] == 0


def test_video_origin_is_reserved_for_the_video_snapshot(db):
    source = web_source()
    source["source"]["kind"] = "external_video"
    assert external_recipes.save(db, "user_a", source)["origin"] == "video"


# --- Worker: /v1/menu-plans keeps the web recipe the user saw (REVIEW-R03 step 2) ---
from app.workers import jobs  # noqa: E402
from app.workers.jobs import process  # noqa: E402
from tests.test_contract import api, post  # noqa: E402,F401  (fixture reuse)

PREVIEW = {"schema_version": "menu-plan-preview/v1", "menu": "치킨 가라아게", "origin": "external",
           "plan_status": "READY", "executable": False, "issues": [],
           "tasks": [{"task_id": "t1", "label": "PREP", "instruction": "손질", "depends_on": []}],
           "external_source": {"url": "https://example.com/karaage", "human_reviewed": False}}


def preview_job(api, monkeypatch, preview, source):
    monkeypatch.setattr(config, "AGENT_MENU_PLANNING", True)
    monkeypatch.setattr(jobs, "run_menu_plan", lambda data: (dict(preview), deepcopy(source)))
    job_id = post(api, "/v1/menu-plans", {"menu": "치킨 가라아게", "servings": 2, "allow_external": True}).json()["job_id"]
    process.run("user_demo_01", job_id, 0)
    return api.get(f"/v1/jobs/{job_id}").json()


def stored(owner):
    with transaction(False) as conn:
        return [json_row["id"] for json_row in query(
            conn, "SELECT id FROM records WHERE kind='external_recipe' AND owner=?", (owner,)).fetchall()]


def test_web_recipe_preview_is_stored_for_the_user(api, monkeypatch):
    source = web_source()
    job = preview_job(api, monkeypatch, PREVIEW, source)
    assert job["status"] == "completed" and job["result"]["executable"] is False
    assert job["result"]["external_recipe_id"] == source["recipe_id"]
    assert stored("user_demo_01") == [source["recipe_id"]] and stored("user_demo_02") == []
    with transaction(False) as conn:
        assert external_recipes.get(conn, "user_demo_01", source["recipe_id"])["planning_source"] == source


def test_same_web_recipe_twice_stays_one_snapshot(api, monkeypatch):
    source = web_source()
    first = preview_job(api, monkeypatch, PREVIEW, source)
    second = preview_job(api, monkeypatch, PREVIEW, source)
    assert first["result"]["external_recipe_id"] == second["result"]["external_recipe_id"]
    assert len(stored("user_demo_01")) == 1


def test_second_search_with_a_new_retrieval_time_still_gets_an_id(api, monkeypatch):
    source = web_source()
    first = preview_job(api, monkeypatch, PREVIEW, source)
    later = deepcopy(source)
    later["source"]["retrieved_at"] = "2026-12-18T09:00:00+00:00"
    second = preview_job(api, monkeypatch, PREVIEW, later)
    assert second["result"]["external_recipe_id"] == first["result"]["external_recipe_id"] == source["recipe_id"]
    assert len(stored("user_demo_01")) == 1


def test_second_search_with_another_parse_starts_from_what_it_showed(api, monkeypatch):
    source = web_source()
    preview_job(api, monkeypatch, PREVIEW, source)
    changed = deepcopy(source)
    changed["ingredients"][1]["amount_text"] = "2큰술"
    second = preview_job(api, monkeypatch, PREVIEW, changed)
    variant = second["result"]["external_recipe_id"]
    assert variant and variant != source["recipe_id"] and sorted(stored("user_demo_01")) == sorted([source["recipe_id"], variant])
    with transaction(False) as conn:
        assert external_recipes.get(conn, "user_demo_01", variant)["planning_source"]["ingredients"] == changed["ingredients"]


def test_db_recipe_preview_stores_nothing(api, monkeypatch):
    db_preview = {**PREVIEW, "origin": "db", "external_source": None}
    job = preview_job(api, monkeypatch, db_preview, {"recipe_id": "MF-8-v1", "version": 1})
    assert job["status"] == "completed" and job["result"]["external_recipe_id"] is None
    assert stored("user_demo_01") == []


def test_invalid_web_snapshot_keeps_the_preview_without_an_id(api, monkeypatch):
    source = web_source()
    source["steps"] = []
    job = preview_job(api, monkeypatch, PREVIEW, source)
    assert job["status"] == "completed" and job["result"]["external_recipe_id"] is None
    assert job["result"]["tasks"][0]["task_id"] == "t1" and stored("user_demo_01") == []


def test_worker_preview_matches_the_agent_entrypoint(monkeypatch):
    import agent.entrypoints as entrypoints
    import agent.recognition.menu_plan as menu_plan

    source = web_source()
    out = {"menu_source": {"origin": "external", "status": "FOUND", "recipe_id": source["recipe_id"],
                           "recipe_version": 1, "title": source["title"]},
           "planning_source": source,
           "planning": {"plan_status": "LIMITED", "plan": {"cooking_tasks": [], "validation_issues": []}}}
    calls = []

    def fake(menu, servings, **options):
        calls.append((menu, servings, options))
        return deepcopy(out)

    monkeypatch.setattr(menu_plan, "plan_menu", fake)
    data = {"menu": "치킨 가라아게", "servings": 3, "allow_external": True}
    preview, returned = jobs.run_menu_plan(data)
    assert preview == entrypoints.run_menu_plan_preview(data)
    assert returned == source
    # The entrypoint spells out the defaults (None); the worker relies on them.
    assert calls[0] == ("치킨 가라아게", 3, {"allow_external": True})
    assert calls[1][:2] == calls[0][:2] and {k: v for k, v in calls[1][2].items() if v is not None} == calls[0][2]


# --- Sessions: a stored web recipe starts the detailed guide (REVIEW-R03 steps 3-4) ---
from unittest.mock import Mock  # noqa: E402

from app.services import detailed_planning  # noqa: E402


def save_for(owner, source):
    with transaction(owner=owner) as conn:
        return external_recipes.save(conn, owner, source)["recipe_id"]


def detailed(recipe_ids, **extra):
    return {"guide_mode": "detailed", "auto_generate": True, "recipe_ids": recipe_ids, "servings": 2,
            "appliance_ids": [], **extra}


def test_session_from_a_stored_web_recipe_is_planned_from_that_snapshot(api, monkeypatch):
    monkeypatch.setattr(config, "DETAILED_PLANNING_ENABLED", True)
    source = web_source()
    rid = save_for("user_demo_01", source)
    run = Mock(side_effect=Failure(503, "PLANNING_DISABLED", "test stop"))
    monkeypatch.setattr(detailed_planning, "run", run)
    accepted = post(api, "/v1/sessions", detailed([rid], base_servings={rid: 2}))
    assert accepted.status_code == 202, accepted.json()
    session = api.get(f"/v1/sessions/{accepted.json()['session_id']}").json()
    assert session["recipe_ids"] == [rid]
    [shown] = session["external_sources"]
    assert shown["origin"] == "web" and shown["source_url"] == "https://example.com/karaage"
    assert shown["human_reviewed"] is False and shown["snapshot_sha256"]
    process.run("user_demo_01", accepted.json()["job_id"], 0)
    assert run.call_args.args[1]["recipe_ids"] == [rid]


def test_session_refuses_a_web_recipe_the_user_does_not_have(api, monkeypatch):
    monkeypatch.setattr(config, "DETAILED_PLANNING_ENABLED", True)
    rid = save_for("user_demo_02", web_source())
    response = post(api, "/v1/sessions", detailed([rid]))
    assert response.status_code == 404 and response.json()["error"]["code"] == "NOT_FOUND"
    assert post(api, "/v1/sessions", detailed(["ext-0000000000000000"])).status_code == 404


def test_web_recipe_cannot_start_the_catalog_reference_guide(api, monkeypatch):
    rid = save_for("user_demo_01", web_source())
    response = post(api, "/v1/sessions", {"guide_mode": "reference", "recipe_ids": [rid], "servings": 2,
                                          "appliance_ids": []})
    assert response.status_code == 422 and response.json()["error"]["code"] == "INVALID_INPUT"
    plain = post(api, "/v1/sessions", {"recipe_ids": [rid], "servings": 2, "appliance_ids": []})
    assert plain.status_code == 422


def test_planning_reads_web_snapshots_from_the_user_and_others_from_the_catalog(monkeypatch, tmp_path):
    import agent.planning.repository as repository

    monkeypatch.setattr(config, "DATA", tmp_path)
    initialize()
    catalog = Mock()
    catalog.get_original.side_effect = lambda rid: {"recipe_id": rid, "from": "catalog"}
    monkeypatch.setattr(repository, "LiveRecipeRepository", lambda: catalog)
    source = web_source()
    rid = save_for("user_a", source)
    assert detailed_planning.recipe_repository("user_a", ["MF-8-v1"]) is None
    routes = detailed_planning.recipe_repository("user_a", [rid, "MF-8-v1"])
    assert routes.data_mode == "live"
    assert routes.get_original(rid) == source and routes.get_curated(rid) is None
    assert routes.get_original("MF-8-v1") == {"recipe_id": "MF-8-v1", "from": "catalog"}
    with pytest.raises(Failure) as error:
        detailed_planning.recipe_repository("user_b", [rid])
    assert error.value.status == 404


def test_detailed_planning_hands_the_snapshot_repository_to_the_agent(monkeypatch, tmp_path):
    import agent.entrypoints as entrypoints
    import agent.planning.enrichment as enrichment

    monkeypatch.setattr(config, "DATA", tmp_path)
    monkeypatch.setattr(config, "DETAILED_PLANNING_ENABLED", True)
    initialize()
    source = web_source()
    rid = save_for("user_a", source)
    seen = {}

    def stop(data, **options):
        seen.update(options)
        raise RuntimeError("stop after the call")

    monkeypatch.setattr(entrypoints, "run_plan_detailed", stop)
    monkeypatch.setattr(enrichment, "live_runtime", lambda limits: None)
    with pytest.raises(RuntimeError):
        detailed_planning.run("user_a", {**detailed([rid]), "session_id": "ses_1", "job_id": "job_1", "task_id": None}, 120)
    assert seen["repository"].get_original(rid) == source


def test_replan_keeps_the_web_recipe_and_its_source(api, monkeypatch):
    monkeypatch.setattr(config, "DETAILED_PLANNING_ENABLED", True)
    rid = save_for("user_demo_01", web_source())
    run = Mock(side_effect=Failure(503, "PLANNING_DISABLED", "test stop"))
    monkeypatch.setattr(detailed_planning, "run", run)
    accepted = post(api, "/v1/sessions", detailed([rid])).json()
    process.run("user_demo_01", accepted["job_id"], 0)
    path = f"/v1/sessions/{accepted['session_id']}"
    session = api.get(path).json()
    assert session["state"] == "plan_failed", session
    again = post(api, path + "/replan", {"plan_version": session["plan_version"], "servings": 3})
    assert again.status_code == 202, again.json()
    process.run("user_demo_01", again.json()["job_id"], 0)
    assert run.call_count == 2 and run.call_args.args[1]["recipe_ids"] == [rid]
    assert run.call_args.args[1]["servings"] == 3
    assert api.get(path).json()["external_sources"][0]["recipe_id"] == rid


# --- The user's saved web recipes: list, read, delete ---
def test_user_lists_reads_and_deletes_their_saved_web_recipe(api):
    source = web_source()
    rid = save_for("user_demo_01", source)
    items = api.get("/v1/external-recipes").json()["items"]
    assert [(i["recipe_id"], i["origin"], i["title"], i["human_reviewed"]) for i in items] == [
        (rid, "web", "치킨 가라아게", False)]
    shown = api.get(f"/v1/external-recipes/{rid}").json()
    assert shown["source_url"] == "https://example.com/karaage" and shown["base_servings"] == 2
    assert shown["ingredients"][0] == {"name": "닭다리살", "amount_text": "300g"}
    assert shown["steps"] == ["닭을 한입 크기로 썬다.", "170도 기름에 튀긴다."]
    key = str(__import__("uuid").uuid4())
    deleted = api.delete(f"/v1/external-recipes/{rid}", headers={"Idempotency-Key": key})
    assert deleted.status_code == 200 and deleted.json() == {"recipe_id": rid, "deleted": True}
    again = api.delete(f"/v1/external-recipes/{rid}", headers={"Idempotency-Key": key})
    assert again.status_code == 200 and again.json() == deleted.json()  # same request, same answer
    assert api.get("/v1/external-recipes").json()["items"] == []
    assert api.get(f"/v1/external-recipes/{rid}").status_code == 404
    fresh = api.delete(f"/v1/external-recipes/{rid}", headers={"Idempotency-Key": str(__import__("uuid").uuid4())})
    assert fresh.status_code == 404


def test_another_user_cannot_see_or_delete_my_web_recipe(api):
    rid = save_for("user_demo_02", web_source())
    assert api.get("/v1/external-recipes").json()["items"] == []
    assert api.get(f"/v1/external-recipes/{rid}").status_code == 404
    assert api.delete(f"/v1/external-recipes/{rid}",
                      headers={"Idempotency-Key": str(__import__("uuid").uuid4())}).status_code == 404
    assert stored("user_demo_02") == [rid]


def test_web_recipe_in_an_unfinished_session_is_kept_and_an_ended_session_keeps_its_source(api, monkeypatch):
    monkeypatch.setattr(config, "DETAILED_PLANNING_ENABLED", True)
    rid = save_for("user_demo_01", web_source())
    monkeypatch.setattr(detailed_planning, "run", Mock(side_effect=Failure(503, "PLANNING_DISABLED", "stop")))
    accepted = post(api, "/v1/sessions", detailed([rid])).json()
    process.run("user_demo_01", accepted["job_id"], 0)
    path = f"/v1/sessions/{accepted['session_id']}"
    blocked = api.delete(f"/v1/external-recipes/{rid}", headers={"Idempotency-Key": str(__import__("uuid").uuid4())})
    assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "EXTERNAL_RECIPE_IN_USE"
    session = api.get(path).json()
    assert post(api, path + "/cancel", {"plan_version": session["plan_version"], "reason": "user_stop"}).status_code == 200
    removed = api.delete(f"/v1/external-recipes/{rid}", headers={"Idempotency-Key": str(__import__("uuid").uuid4())})
    assert removed.status_code == 200
    assert api.get(path).json()["external_sources"][0]["source_url"] == "https://example.com/karaage"


def test_web_recipe_list_is_newest_first(db, monkeypatch):
    first = web_source()
    second = web_source(body="다른 본문 닭 200g")
    monkeypatch.setattr(external_recipes, "now", lambda: "2026-01-01T00:00:00+00:00")
    external_recipes.save(db, "user_a", first)
    monkeypatch.setattr(external_recipes, "now", lambda: "2026-12-17T00:00:00+00:00")
    external_recipes.save(db, "user_a", second)
    assert [r["recipe_id"] for r in external_recipes.listing(db, "user_a")] == [second["recipe_id"], first["recipe_id"]]

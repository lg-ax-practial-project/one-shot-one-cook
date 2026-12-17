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


def test_same_snapshot_twice_is_one_record(db):
    source = web_source()
    first = external_recipes.save(db, "user_a", source)
    again = external_recipes.save(db, "user_a", deepcopy(source))
    assert again == first
    rows = query(db, "SELECT count(*) AS n FROM records WHERE kind='external_recipe'", ()).fetchone()
    assert rows["n"] == 1


def test_same_id_with_other_content_is_refused(db):
    source = web_source()
    external_recipes.save(db, "user_a", source)
    changed = deepcopy(source)
    changed["steps"][1]["instruction"] = "200도 기름에 튀긴다."
    with pytest.raises(Failure) as error:
        external_recipes.save(db, "user_a", changed)
    assert error.value.status == 409 and error.value.code == "EXTERNAL_RECIPE_CONFLICT"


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

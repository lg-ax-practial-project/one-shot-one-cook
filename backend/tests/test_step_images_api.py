"""Step pictures reach the session card and are served from the Agent's bundled folder only."""
from app.services import agent_cooking
from tests.test_contract import api  # noqa: F401  (fixture reuse)


def test_bundled_step_picture_is_served_without_a_token(api):
    response = api.get("/v1/step-images/common/boil.jpg", headers={"Authorization": ""})
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/jpeg"
    assert response.content[:2] == b"\xff\xd8"
    assert "max-age" in response.headers["cache-control"]


def test_other_paths_are_not_served(api):
    for path in ["common/missing.jpg", "../catalog.json", "..%2Fcatalog.json", "../../app/core/config.py"]:
        assert api.get("/v1/step-images/" + path).status_code == 404, path


def test_ready_session_tasks_carry_the_picture_of_their_action():
    plan = {"recipes": [{"recipe_id": "ext-0123456789abcdef"}], "cooking_tasks": [
        {"task_id": "ext-0123456789abcdef:t1", "recipe_id": "ext-0123456789abcdef",
         "instruction": "감자와 당근을 도톰하게 깍둑썬다.", "task_type": "ACTIVE",
         "ingredients": [{"name": "감자"}, {"name": "당근"}]},
        # a picture must show the step's own food: plain water boiling has none (final agent fixes TASK 1)
        {"task_id": "ext-0123456789abcdef:t2", "recipe_id": "ext-0123456789abcdef",
         "instruction": "냄비에 물을 붓고 끓인다.", "task_type": "COOK"},
        {"task_id": "ext-0123456789abcdef:safety-check", "recipe_id": "ext-0123456789abcdef",
         "instruction": "중심온도를 확인한다.", "task_type": "CHECK"},
    ]}
    pictures = agent_cooking.step_pictures(plan)
    assert set(pictures) == {"ext-0123456789abcdef:t1"}
    picture = pictures["ext-0123456789abcdef:t1"]
    assert picture["image_url"].startswith("step-images/") and picture["image_alt"]


def test_a_broken_plan_means_text_only():
    assert agent_cooking.step_pictures({"cooking_tasks": "oops"}) == {}

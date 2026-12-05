from copy import deepcopy
from decimal import Decimal
import pytest
from pydantic import ValidationError

from agent.planning import run_planning
from agent.planning.repository import CatalogUnavailable
from agent.planning.schemas import CookingPlan


def run(raw, request, memory_repository, mode="live", **kwargs):
    rid = raw["recipe_id"]
    return run_planning({**request, "recipe_ids": [rid]}, repository=memory_repository({rid: raw}, mode=mode), data_mode=mode, **kwargs)


def codes(plan):
    return {i.code for i in plan.validation_issues}


def test_full_graph_fixture(request_data, repo):
    before = deepcopy(repo.curated)
    plan, trace = run_planning(request_data, data_mode="fixture", repository=repo)
    assert plan.plan_status == "LIMITED" and not plan.execution_ready
    assert codes(plan) == {"FIXTURE_ONLY"}
    assert [t["node"] for t in trace] == ["load_context", "resolve_recipes", "customize_recipes", "prepare_tools",
                                          "adapt_appliances", "build_cooking_plan", "validate_plan"]
    assert all(t["elapsed_ms"] >= 0 for t in trace)
    assert trace[1]["branch"] == "customize_recipes"
    assert any(len(stage.task_ids) == 2 for stage in plan.stages)
    assert "200g" in plan.cooking_tasks[0].instruction and "200mL" in plan.cooking_tasks[0].instruction
    assert plan.ingredients[3]["display"] == "2큰술"
    assert repo.curated == before
    assert plan.recipes[0]["vision_check"] == before[request_data["recipe_ids"][0]]["vision_check"]
    assert CookingPlan.model_validate_json(plan.model_dump_json()).model_dump(mode="json") == plan.model_dump(mode="json")
    assert len(plan.required_tools) == 2


def test_ready_only_for_complete_live_data(live_recipe, request_data, memory_repository):
    plan, _ = run(live_recipe, request_data, memory_repository)
    assert plan.plan_status == "READY" and plan.execution_ready and not plan.validation_issues


@pytest.mark.parametrize("bad", [{}, {"recipe_ids": []}, {"servings": 0}, {"servings": -1}, {"servings": 5},
                                  {"recipe_ids": ["x", "x"]}, {"preferences": {"unexpected": {"salt": "low"}}}])
def test_invalid_input(request_data, bad):
    request = {} if bad == {} else {**request_data, **bad}
    plan, trace = run_planning(request, data_mode="fixture")
    assert plan.plan_status == "BLOCKED" and "INVALID_INPUT" in codes(plan)
    assert [e["node"] for e in trace] == ["load_context", "blocked", "validate_plan"]


@pytest.mark.parametrize("change,expected", [
    (lambda r: r["planning"].update(base_servings=None), "BASE_SERVINGS_UNKNOWN"),
    (lambda r: r["verification"].update(verified=False), "VERIFICATION_INCOMPLETE"),
    (lambda r: r["source"].update(checked_by=None), "VERIFICATION_INCOMPLETE"),
    (lambda r: r["planning"]["ingredients"][0].update(scale=None), "SCALE_RULE_UNVERIFIED"),
    (lambda r: r["planning"]["tasks"][1].update(quantity_safe_without_templates=False), "INSTRUCTION_QUANTITY_UNREVIEWED"),
])
def test_limited_data(live_recipe, request_data, memory_repository, change, expected):
    change(live_recipe)
    plan, _ = run(live_recipe, request_data, memory_repository)
    assert plan.plan_status in {"LIMITED", "BLOCKED"} and expected in codes(plan)


@pytest.mark.parametrize("change,expected", [
    (lambda r: r["planning"]["tasks"][0].update(instruction="{undefined}"), "INGREDIENT_TEMPLATE_REFERENCE"),
    (lambda r: r["planning"]["tasks"][0].update(tool_ids=["missing"]), "TOOL_REFERENCE"),
    (lambda r: r["planning"]["tasks"][0].update(depends_on=["missing"]), "MISSING_DEPENDENCY"),
    (lambda r: r["planning"]["tasks"][0].update(depends_on=["wait"]), "DEPENDENCY_CYCLE"),
    (lambda r: r["planning"]["tasks"].append(deepcopy(r["planning"]["tasks"][0])), "DUPLICATE_TASK"),
    (lambda r: r["planning"]["ingredients"].append(deepcopy(r["planning"]["ingredients"][0])), "DUPLICATE_INGREDIENT"),
    (lambda r: r["planning"]["required_tools"][0].update(cleaning_required=True), "MISSING_CLEANING"),
    (lambda r: r["planning"]["required_tools"][0].update(cleaning_required=True, cleaning_tasks=["unknown"]), "TOOL_TASK_REFERENCE"),
    (lambda r: r["planning"]["required_tools"][0].update(cleaning_required=True, cleaning_tasks=["wait"]), "CLEANING_DEPENDENCY"),
    (lambda r: r["planning"]["ingredients"][0].update(quantity="50"), "ORIGINAL_QUANTITY_MISMATCH"),
    (lambda r: r["planning"]["ingredients"][0].update(quantity=None, amount_text=""), "INGREDIENT_TEMPLATE_REFERENCE"),
])
def test_blocked_integrity(live_recipe, request_data, memory_repository, change, expected):
    change(live_recipe)
    plan, _ = run(live_recipe, request_data, memory_repository)
    assert plan.plan_status == "BLOCKED" and expected in codes(plan)


def test_missing_curated_reference_only(request_data, live_recipe, memory_repository):
    rid = live_recipe["recipe_id"]
    repository = memory_repository({}, {rid: live_recipe})
    plan, trace = run_planning({**request_data, "recipe_ids": [rid]}, repository=repository)
    assert plan.plan_status == "LIMITED" and not plan.cooking_tasks and plan.recipes == [live_recipe]
    assert "CURATED_MISSING" in codes(plan)
    assert trace[1]["branch"] == "limited"


def test_partial_recipe_does_not_make_plan_ready(request_data, live_recipe, memory_repository):
    rid = live_recipe["recipe_id"]
    repository = memory_repository({rid: live_recipe}, {rid: live_recipe, "raw": {"recipe_id": "raw"}})
    plan, _ = run_planning({**request_data, "recipe_ids": [rid, "raw"]}, repository=repository)
    assert plan.plan_status == "LIMITED" and not plan.cooking_tasks


def test_missing_recipe(request_data, memory_repository):
    plan, _ = run_planning(request_data, repository=memory_repository({}))
    assert plan.plan_status == "BLOCKED" and "RECIPE_NOT_FOUND" in codes(plan)


def test_db_failure_is_system_result_not_fixture(request_data, memory_repository):
    repository = memory_repository({})
    def failed(_):
        raise CatalogUnavailable("contains-private-connection-information")
    repository.get_original = failed
    plan, trace = run_planning(request_data, repository=repository)
    assert plan.data_mode == "live" and plan.plan_status == "BLOCKED"
    assert "CATALOG_UNAVAILABLE" in codes(plan) and "FIXTURE_ONLY" not in codes(plan)
    assert "contains-private" not in plan.model_dump_json() + str(trace)


def test_appliance_unimplemented(request_data):
    plan, _ = run_planning({**request_data, "recipe_ids": ["fixture-appliance"]}, data_mode="fixture")
    assert plan.plan_status == "LIMITED" and "APPLIANCE_NOT_IMPLEMENTED" in codes(plan)
    assert plan.appliance_settings[0].validation_status == "NOT_IMPLEMENTED"
    assert plan.appliance_settings[0].final_setting is None
    assert plan.cooking_tasks[0].duration_sec == 120  # never scale time with servings


@pytest.mark.parametrize("version,verification,expected", [(1, "verified", None), (2, "verified", "RECIPE_VERSION_MISMATCH"), (1, "imported", "DB_UNVERIFIED")])
def test_db_provenance(live_recipe, request_data, memory_repository, version, verification, expected):
    rid = live_recipe["recipe_id"]
    live_recipe["source"].update(kind="db", recipe_id=rid, version=1)
    original = {"recipe_id": rid, "version": version, "verification": verification, "base_servings": 2}
    repository = memory_repository({rid: live_recipe}, {rid: original})
    plan, _ = run_planning({**request_data, "recipe_ids": [rid]}, repository=repository)
    if expected:
        assert expected in codes(plan) and not plan.execution_ready
    else:
        assert plan.execution_ready


def test_preferences(live_recipe, request_data, memory_repository):
    rid = live_recipe["recipe_id"]
    plan, _ = run(live_recipe, {**request_data, "preferences": {rid: {"salt": "low"}}}, memory_repository)
    assert plan.execution_ready and any("guidance" in item for item in plan.calculation_trace)
    plan, _ = run(live_recipe, {**request_data, "preferences": {rid: {"spicy": "high"}}}, memory_repository)
    assert "PREFERENCE_UNSUPPORTED" in codes(plan) and not plan.execution_ready


def test_invalid_readiness_model(request_data):
    plan, _ = run_planning(request_data, data_mode="fixture")
    with pytest.raises(ValidationError):
        CookingPlan.model_validate({**plan.model_dump(), "execution_ready": True, "plan_status": "READY"})


def test_mode_mismatch(request_data, repo):
    with pytest.raises(ValueError):
        run_planning(request_data, repository=repo)
    with pytest.raises(ValueError):
        run_planning(request_data, data_mode="anything")


def test_live_rejects_fixture_data(request_data, repo, memory_repository):
    raw = repo.get_curated("fixture-prep-a")
    plan, _ = run(raw, request_data, memory_repository)
    assert "FIXTURE_IN_LIVE" in codes(plan) and not plan.execution_ready


def test_capacity_zero_blocks(live_recipe, request_data, memory_repository):
    plan, _ = run(live_recipe, request_data, memory_repository, capacities={"tool:board": 0})
    assert "RESOURCE_CAPACITY" in codes(plan) and plan.plan_status == "BLOCKED"


def test_valid_cleaning(live_recipe, request_data, memory_repository):
    live_recipe["planning"]["tasks"].insert(0, {"task_id": "wash", "seq": 0, "label": "세척", "instruction": "검수된 세척 안내", "quantity_safe_without_templates": True})
    live_recipe["planning"]["tasks"][1]["depends_on"] = ["wash"]
    live_recipe["planning"]["required_tools"][0].update(cleaning_required=True, cleaning_tasks=["wash"])
    plan, _ = run(live_recipe, request_data, memory_repository)
    assert plan.execution_ready


@pytest.mark.parametrize("safety,expected", [({"missing": ["prep"]}, "MISSING_SAFETY_TASK"),
                                           ({"wait": ["prep"]}, "SAFETY_DEPENDENCY")])
def test_required_safety(live_recipe, request_data, memory_repository, safety, expected):
    live_recipe["planning"]["required_safety_tasks"] = safety
    plan, _ = run(live_recipe, request_data, memory_repository)
    assert plan.plan_status == "BLOCKED" and expected in codes(plan)


def test_tool_ids_are_namespaced(request_data):
    plan, _ = run_planning(request_data, data_mode="fixture")
    tool_ids = {t.tool_id for t in plan.required_tools}
    assert all(key in tool_ids for task in plan.cooking_tasks for key in task.tool_ids)


def test_same_name_different_tool_resource_is_conservative(request_data, repo):
    repo.curated["fixture-prep-b"]["planning"]["required_tools"][0]["resource_id"] = "tool:other-board"
    plan, _ = run_planning(request_data, repository=repo, data_mode="fixture")
    assert "TOOL_RESOURCE_ALIAS" in codes(plan)
    assert len({t.resource_id for t in plan.required_tools}) == 1


def test_partial_template_does_not_prove_literal_quantities_are_current(live_recipe, request_data, memory_repository):
    task = live_recipe["planning"]["tasks"][0]
    task.update(instruction="원문 수량 100g과 템플릿 {item}", quantity_template_complete=False)
    plan, _ = run(live_recipe, request_data, memory_repository)
    assert "INSTRUCTION_TEMPLATE_COVERAGE" in codes(plan) and not plan.execution_ready

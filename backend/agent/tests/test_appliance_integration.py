from contextlib import contextmanager
from copy import deepcopy
from decimal import Decimal
import json
from pathlib import Path

import pytest

from agent.planning import run_planning
from agent.planning.appliances import CatalogSelectionProvider, FixtureApplianceProvider, RegisteredApplianceProvider
from agent.planning.repository import ApplianceRepository, CatalogUnavailable, FixtureRecipeRepository
from agent.planning.validator import validate_appliance_plan

ROOT = Path(__file__).parent / "fixtures"


def codes(plan):
    return {issue.code for issue in plan.validation_issues}


@pytest.fixture
def recipe():
    return json.loads((ROOT / "recipes" / "fixture-oven-plan.json").read_text(encoding="utf-8"))


def request(recipe, ids=None, servings=2):
    return {"recipe_ids": [recipe["recipe_id"]], "servings": servings, "preferences": {}, "appliance_ids": ids or ["fixture:oven"]}


def test_full_fixture_graph_and_physical_oven(recipe):
    plan, trace = run_planning(request(recipe), data_mode="fixture", appliance_provider=FixtureApplianceProvider())
    result = plan.appliance_settings[0]
    assert result.validation_status == "FIXTURE_VALIDATED" and result.final_setting is None
    assert result.candidate_setting["temperature_c"] == 180 and result.candidate_setting["duration_sec"] == 540
    assert plan.plan_status == "LIMITED" and not plan.execution_ready
    assert len(plan.stages) == 2 and plan.cooking_tasks[1].depends_on == ["fixture-oven-plan:heat-a"]
    assert all(t.duration_sec == 600 for t in plan.cooking_tasks)  # fixture candidate is not an operational duration
    assert all(t.appliance_setting_ref == result.setting_id for t in plan.cooking_tasks)
    assert all("appliance:fixture:oven:device" in t.required_resources for t in plan.cooking_tasks)
    assert len(trace) == 7 and len(plan.appliance_specs) == 1


def live_shaped_stub(recipe):
    """Simulated verified metadata ONLY. No real manufacturer rule is created on disk."""
    recipe = deepcopy(recipe)
    recipe["source"]["kind"] = "team_curated"
    recipe["planning"]["appliance_requirements"][0]["cooking_condition"]["source"]["kind"] = "team_curated"
    provider = FixtureApplianceProvider()
    for raw in provider.specs:
        raw["source"]["kind"] = "team_curated"
        raw["_selection_origin"] = "registered"
    for rule in provider.rules:
        rule.source.kind = "team_curated"
    return recipe, provider


def test_simulated_live_proof_updates_duration_but_c0_stays_closed(recipe, memory_repository):
    recipe, provider = live_shaped_stub(recipe)
    plan, _ = run_planning(request(recipe), repository=memory_repository({recipe["recipe_id"]: recipe}), appliance_provider=provider)
    assert plan.plan_status == "READY" and plan.execution_ready
    assert plan.appliance_settings[0].final_setting["duration_sec"] == 540
    assert all(task.duration_sec == 540 for task in plan.cooking_tasks)
    assert plan.appliance_settings[0].execution_type == "manual"
    from agent.entrypoints import to_backend_output, PlanningContractNotSupported
    with pytest.raises(PlanningContractNotSupported):
        to_backend_output(plan)


def test_setting_success_does_not_override_recipe_verification(recipe, memory_repository):
    recipe, provider = live_shaped_stub(recipe)
    recipe["verification"]["verified"] = False
    plan, _ = run_planning(request(recipe), repository=memory_repository({recipe["recipe_id"]: recipe}), appliance_provider=provider)
    assert plan.appliance_settings[0].validation_status == "VERIFIED"
    assert plan.plan_status == "LIMITED" and not plan.execution_ready


@pytest.mark.parametrize("provider", [None, FixtureApplianceProvider()])
def test_missing_appliances_no_silent_fixture(recipe, provider):
    plan, _ = run_planning(request(recipe, ["not-registered"]), data_mode="fixture", appliance_provider=provider)
    assert plan.plan_status == "LIMITED" and "APPLIANCE_CONTEXT_MISSING" in codes(plan)


def test_catalog_failure_distinct_from_business_limits(recipe, memory_repository):
    recipe, provider = live_shaped_stub(recipe)
    def offline(_):
        raise CatalogUnavailable("PRIVATE-DB-MARKER")
    provider.get_specs = offline
    plan, trace = run_planning(request(recipe), repository=memory_repository({recipe["recipe_id"]: recipe}), appliance_provider=provider)
    assert plan.data_mode == "live" and plan.plan_status == "BLOCKED"
    assert "CATALOG_UNAVAILABLE" in codes(plan) and "PRIVATE-DB-MARKER" not in plan.model_dump_json() + str(trace)


def test_bad_appliance_task_reference(recipe, repo):
    recipe["planning"]["appliance_requirements"][0]["task_ids"] = ["missing"]
    repo.curated[recipe["recipe_id"]] = recipe
    plan, _ = run_planning(request(recipe), data_mode="fixture", repository=repo, appliance_provider=FixtureApplianceProvider())
    assert plan.plan_status == "BLOCKED" and "APPLIANCE_TASK_REFERENCE" in codes(plan)


def test_portions_adjust_food_mass_without_scaling_time(recipe):
    plan, _ = run_planning(request(recipe, servings=4), data_mode="fixture", appliance_provider=FixtureApplianceProvider())
    setting = plan.appliance_settings[0]
    condition = next(item["condition"] for item in setting.calculation_trace if item["step"] == "source_condition")
    assert condition["weight_g"] == 600
    assert setting.candidate_setting["duration_sec"] == 540 and plan.cooking_tasks[0].duration_sec == 600


def test_unreviewed_portion_blocks_final_setting(recipe, memory_repository):
    recipe, provider = live_shaped_stub(recipe)
    recipe["planning"]["appliance_requirements"][0]["cooking_condition"]["weight_ingredient_keys"] = []
    plan, _ = run_planning(request(recipe, servings=4), repository=memory_repository({recipe["recipe_id"]: recipe}), appliance_provider=provider)
    assert "APPLIANCE_WEIGHT_UNREVIEWED" in codes(plan) and plan.plan_status == "LIMITED"
    assert plan.appliance_settings[0].final_setting is None


@pytest.mark.parametrize("keys", [["missing"], ["food", "food"]])
def test_invalid_mass_binding(recipe, repo, keys):
    recipe["planning"]["appliance_requirements"][0]["cooking_condition"]["weight_ingredient_keys"] = keys
    repo.curated[recipe["recipe_id"]] = recipe
    plan, _ = run_planning(request(recipe), repository=repo, data_mode="fixture", appliance_provider=FixtureApplianceProvider())
    assert plan.plan_status == "BLOCKED" and "APPLIANCE_WEIGHT_REFERENCE" in codes(plan)


def induction_recipe(recipe, burners):
    condition = json.loads((ROOT / "appliance_conditions" / "induction.json").read_text(encoding="utf-8"))
    recipe = deepcopy(recipe)
    requirements = []
    for index, burner in enumerate(burners):
        condition_copy = {**condition, "burner_id": burner}
        requirements.append({"requirement_id": f"burner-{index}", "appliance_type":"induction",
                             "task_ids": [recipe["planning"]["tasks"][index]["task_id"]], "cooking_condition": condition_copy})
    recipe["planning"]["appliance_requirements"] = requirements
    return recipe


@pytest.mark.parametrize("burners,stages", [(["1","2"],1), (["1","1"],2)])
def test_burner_and_device_limits(recipe, repo, burners, stages):
    recipe = induction_recipe(recipe, burners)
    repo.curated[recipe["recipe_id"]] = recipe
    plan, _ = run_planning(request(recipe, ["fixture:hob"]), data_mode="fixture", repository=repo,
                           appliance_provider=FixtureApplianceProvider(), capacities={"appliance:fixture:hob:burner:1":99})
    assert len(plan.stages) == stages and plan.plan_status == "LIMITED"
    assert all(s.validation_status == "FIXTURE_VALIDATED" for s in plan.appliance_settings)


def test_unverified_shared_device_not_assumed_parallel(recipe, repo):
    recipe = induction_recipe(recipe, ["1","2"])
    repo.curated[recipe["recipe_id"]] = recipe
    provider = FixtureApplianceProvider()
    for raw in provider.specs:
        raw["capabilities"].pop("max_concurrent_burners", None)
    plan, _ = run_planning(request(recipe, ["fixture:hob"]), data_mode="fixture", repository=repo, appliance_provider=provider)
    assert len(plan.stages) == 2


def test_final_validator_appliance_resource_tamper(recipe):
    plan, _ = run_planning(request(recipe), data_mode="fixture", appliance_provider=FixtureApplianceProvider())
    plan.cooking_tasks[0].required_resources.clear()
    issues = validate_appliance_plan(plan.appliance_settings, plan.cooking_tasks, "fixture")
    assert "APPLIANCE_RESOURCE_LINK" in {issue.code for issue in issues}


def test_repository_parameter_binding_and_owner_scope():
    calls = []
    class Connection:
        def execute(self, sql, params):
            calls.append((sql,params))
            return self
        def fetchone(self):
            return {"model_code":"TEST"}
        def fetchall(self):
            return []
    @contextmanager
    def connection():
        yield Connection()
    repository = ApplianceRepository(connection)
    attack = "x'; DELETE FROM appliances; --"
    repository.get_model(attack)
    repository.list_models(attack)
    repository.get_registered("authorized-owner", ["device"])
    assert all(attack not in sql for sql, _ in calls)
    assert calls[2][1] == ("authorized-owner", ["device"])
    assert "u.user_id = %s" in calls[2][0] and "removed_at IS NULL" in calls[2][0]
    with pytest.raises(ValueError):
        repository.get_registered(None, ["device"])
    with pytest.raises(ValueError):
        RegisteredApplianceProvider(None)


def test_catalog_and_registration_are_separate():
    class Repository:
        def get_model(self, code):
            return {"model_code":code}
    provider = CatalogSelectionProvider(Repository())
    assert provider.get_specs(["untrusted-account-device"]) == []
    result = provider.get_specs(["catalog:MODEL"])
    assert result[0]["_selection_origin"] == "catalog"


def test_multiple_device_candidates_pick_valid_mode(recipe):
    plan, _ = run_planning(request(recipe, ["fixture:mw", "fixture:oven"]), data_mode="fixture", appliance_provider=FixtureApplianceProvider())
    assert plan.appliance_settings[0].model_code == "FIXTURE-OVEN"

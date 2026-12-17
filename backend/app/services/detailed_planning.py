"""Backend adapter for the read-only planning-3.0 result."""

from app.core import config
from app.repositories.db import Failure, demand
from app.schemas.contracts import AgentPlanInput, DetailedPlanResult


def run(owner, data, seconds):
    demand(config.DETAILED_PLANNING_ENABLED, "PLANNING_DISABLED", "상세 조리 계획을 사용할 수 없어요.", 503)
    demand(seconds > 0, "PLAN_TIMEOUT", "상세 조리 계획 시간이 초과됐어요.", 504)

    from agent.entrypoints import run_plan_detailed
    from agent.planning.appliances import RegisteredApplianceProvider
    from agent.planning.enrichment import live_runtime
    from agent.planning.repository import CatalogUnavailable
    from agent.planning.runtime import BudgetLimits
    from agent.planning.schemas import DetailedPlanningOutput
    from agent.planning.validator import validate_appliance_plan

    request = AgentPlanInput.model_validate(data)
    provider = RegisteredApplianceProvider(owner)
    try:
        registered = provider.get_specs(request.appliance_ids) if request.appliance_ids else []
    except CatalogUnavailable:
        raise Failure(503, "CATALOG_UNAVAILABLE", "등록한 가전을 조회할 수 없어요.") from None
    models = {spec["_appliance_id"]: spec["model_code"] for spec in registered}
    demand(set(request.appliance_ids) == models.keys(), "NOT_FOUND", "등록한 가전을 확인해 주세요.", 404)
    agent_input = request.model_dump()
    if agent_input.get("base_servings") is None:
        agent_input.pop("base_servings", None)
    if request.auto_generate:
        # The generated guidance looks up official guides by model code.
        agent_input["appliance_ids"] = list(dict.fromkeys(
            f"catalog:{models[appliance_id]}" for appliance_id in request.appliance_ids
        ))
    call_limit = 2 if request.auto_generate else 1
    limits = BudgetLimits(
        seconds=min(seconds, 60), llm_calls=call_limit, recipe_calls=call_limit,
        evidence_calls=0, retries=0, search_calls=0, extract_calls=0, documents=0,
    )
    result = DetailedPlanningOutput.model_validate(run_plan_detailed(
        agent_input, data_mode="live", runtime=live_runtime(limits),
        appliance_provider=provider, repository=recipe_repository(owner, request.recipe_ids),
    ))
    plan = result.plan
    requested = set(request.recipe_ids)
    demand(plan.data_mode == "live" and plan.target_servings == request.servings
           and not result.task_drafts, "AGENT_CONTRACT_ERROR")
    recipe_ids = {recipe.get("recipe_id") for recipe in plan.recipes}
    demand(recipe_ids <= requested and (result.plan_status != "READY" or recipe_ids == requested),
           "AGENT_CONTRACT_ERROR")
    demand(all(task.recipe_id in recipe_ids for task in plan.cooking_tasks), "AGENT_CONTRACT_ERROR")
    demand(all(setting.appliance_id is None or
               (setting.appliance_id in models and models[setting.appliance_id] == setting.model_code)
               for setting in plan.appliance_settings), "AGENT_CONTRACT_ERROR")
    for setting in plan.appliance_settings:
        if setting.final_setting is not None:
            demand(setting.selection_origin == "registered" and setting.appliance_id in models
                   and bool(setting.source_refs), "AGENT_CONTRACT_ERROR")
    if result.plan_status == "READY":
        demand(not validate_appliance_plan(plan.appliance_settings, plan.cooking_tasks, "live"),
               "AGENT_CONTRACT_ERROR")
    from app.services import agent_cooking
    output = result.model_dump(mode="json")
    output["start_allowed"] = agent_cooking.startable(
        output, session_id=data.get("session_id") or "dry-run", plan_id=data.get("job_id") or "dry-run")
    return DetailedPlanResult.model_validate(output)


def recipe_repository(owner, recipe_ids):
    """None (the Agent's live catalog) unless a web/video recipe was chosen: then each ext- id is planned
    from the user's stored snapshot and every other id still from the catalog (REVIEW-R03)."""
    from app.repositories import external_recipes

    external = [rid for rid in recipe_ids if external_recipes.is_external(rid)]
    if not external:
        return None
    from agent.planning.repository import InlineRecipeRepository, LiveRecipeRepository
    from agent.recognition.menu_plan import SelectedSourcesRepository
    from app.repositories.db import transaction

    with transaction(False, owner=owner) as db:
        snapshots = {rid: external_recipes.get(db, owner, rid)["planning_source"] for rid in external}
    catalog = LiveRecipeRepository()
    return SelectedSourcesRepository({rid: InlineRecipeRepository(snapshots[rid]) if rid in snapshots else catalog
                                      for rid in recipe_ids})

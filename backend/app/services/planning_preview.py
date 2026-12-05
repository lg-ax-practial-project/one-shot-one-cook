from app.core import config
from app.repositories.db import demand


SAMPLE_RECIPE_ID = "fixture-prep-a"


def run(data):
    demand(config.PLANNING_FIXTURE, "PLAN_RULE_MISSING")
    from agent.entrypoints import run_plan_detailed
    from agent.planning.schemas import DetailedPlanningOutput

    return DetailedPlanningOutput.model_validate(
        run_plan_detailed(data, data_mode="fixture")
    ).model_dump(mode="json")

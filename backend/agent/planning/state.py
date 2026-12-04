from typing import Any
from typing_extensions import TypedDict


class PlanningState(TypedDict, total=False):
    request: dict
    user_context: dict
    original_recipes: list[dict]
    normalized_recipes: list[Any]
    customized_recipes: list[Any]
    required_tools: list[Any]
    appliance_specs: list[dict]
    appliance_settings: list[Any]
    cooking_tasks: list[Any]
    stages: list[Any]
    ingredients: list[dict]
    calculation_trace: list[dict]
    validation_issues: list[Any]
    trace: list[dict]
    data_mode: str
    input_valid: bool
    curated_complete: bool
    capacities: dict[str, int]
    result: Any
    recipe_analysis: list[dict]
    extraction_usable: bool
    evidence: list[dict]
    evidence_events: list[dict]
    spec_supplements: list[dict]
    web_calculation_previews: list[dict]
    missing_fields: list[dict]

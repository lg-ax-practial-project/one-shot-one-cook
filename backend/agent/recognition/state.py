from typing import TypedDict


class RecognitionState(TypedDict, total=False):
    input: dict
    request: object
    ingredients: list[str]
    query: str
    rows: list[dict]
    method: str
    route: str
    ingredient_result: dict
    image_analysis: dict
    candidates: list
    ranking_details: dict
    issues: list[str]
    text_conditions: dict
    semantic_query: str
    trace: list[dict]
    output: dict
    recommendation_request: dict
    recommendation_result: dict
    recommendation_data: dict
    recommendation_selection: dict
    compatibility: bool
    legacy_recommendation: bool

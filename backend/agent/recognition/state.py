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
    trace: list[dict]
    output: dict

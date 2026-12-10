from typing import Literal

from pydantic import Field, JsonValue
from app.schemas.ingredient_recognition import Model
from agent.recognition.recommendation_schemas import RecommendationRequest


class RecommendationInput(RecommendationRequest):
    request_context_id: str = Field(min_length=1,max_length=100,pattern=r'^[A-Za-z0-9_-]+$')
    request_revision: int = Field(strict=True,ge=1)


class RecommendationPage(Model):
    schema_version: Literal['recommendation-page/v1']='recommendation-page/v1'
    recommendation_set_id: str
    status: Literal['CANDIDATES','WAIT_INPUT','NO_MATCH','REVIEW_REQUIRED','OUT_OF_SCOPE']
    next_cursor: str | None
    has_more: bool
    items: list[dict[str,JsonValue]] = Field(max_length=5)
    candidates: list[dict[str,JsonValue]] = Field(max_length=5)
    estimated_candidates: list[dict[str,JsonValue]] = Field(max_length=5)
    review_candidates: list[dict[str,JsonValue]]
    # Allergy-unconfirmed candidates: shown with safety_notice, never auto-selected (evaluation-policy-v1 D4).
    allergy_check_candidates: list[dict[str,JsonValue]] = Field(default_factory=list,max_length=10)
    safety_notice: str | None = None
    selection: dict[str,JsonValue]
    issues: list[str]
    policy_version: str | None
    statistics: dict[str,JsonValue]
    cache_hit: bool

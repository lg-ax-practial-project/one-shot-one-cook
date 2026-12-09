from typing import Literal

from pydantic import Field, model_validator
from .recommendation_schemas import RecommendationRequest

from app.schemas.ingredient_recognition import (
    Ingredient,
    IngredientRecognitionOutput as IngredientRecognitionOutput,
    Model,
    ReasonCode,
    Retake,
    UncertainIngredient,
    normalize_name as normalize_name,
)


class IngredientRecognitionInput(Model):
    image_ref: str = Field(min_length=1, max_length=180)
    job_id: str | None = Field(default=None, max_length=100)
    session_id: str | None = Field(default=None, max_length=100)
    task_id: str | None = Field(default=None, max_length=100)


class VisionObservation(Model):
    quality_issues: list[ReasonCode] = Field(max_length=7)
    analysis_possible: bool
    has_ingredients: bool
    ingredients: list[Ingredient] = Field(max_length=60)
    uncertain_ingredients: list[UncertainIngredient] = Field(max_length=60)
    proposed_status: Literal["SUCCESS", "RETAKE_REQUIRED", "NOT_INGREDIENT"]
    retake: Retake | None


class MenuRecognitionInput(Model):
    kind: Literal["MENU_ID", "TEXT", "IMAGE", "INGREDIENTS", "RECOMMEND"]
    menu_id: str | None = Field(default=None, min_length=1, max_length=120)
    text: str | None = Field(default=None, min_length=1, max_length=500)
    image_ref: str | None = Field(default=None, min_length=1, max_length=180)
    ingredients: list[Ingredient] = Field(default_factory=list, max_length=60)
    recommendation: RecommendationRequest | None = None

    @model_validator(mode="after")
    def matching_payload(self):
        values = {"MENU_ID": self.menu_id, "TEXT": self.text, "IMAGE": self.image_ref,
                  "INGREDIENTS": self.ingredients, "RECOMMEND": self.recommendation}
        if not values[self.kind] or any(v for k, v in values.items() if k != self.kind):
            raise ValueError("input kind and payload disagree")
        return self


class TextIntent(Model):
    intent: Literal["MENU", "INGREDIENTS", "RECOMMEND", "UNRELATED", "UNCLEAR"]
    menu_name: str | None = Field(max_length=100)
    ingredients: list[Ingredient] = Field(max_length=60)
    # Explicit conditions stated in the text (evaluation-policy-v1 D3/D4); never inferred.
    excluded_ingredients: list[str] = Field(default_factory=list, max_length=20)
    allergens: list[str] = Field(default_factory=list, max_length=20)
    required_ingredients: list[str] = Field(default_factory=list, max_length=20)
    no_spicy: bool = False

    @model_validator(mode="after")
    def matching_payload(self):
        if self.intent == "MENU" and not self.menu_name:
            raise ValueError("menu requires a name")
        if self.intent == "MENU" and self.ingredients:
            # Owned items mentioned next to a named menu are not used for the menu lookup; dropping them
            # is safer than failing the whole request (multi-dish combinations are not supported, D5).
            self.ingredients = []
        if self.intent == "INGREDIENTS" and (not self.ingredients or self.menu_name):
            raise ValueError("ingredients required")
        if self.intent in {"RECOMMEND", "UNRELATED", "UNCLEAR"} and (self.menu_name or self.ingredients):
            raise ValueError("unsupported intent cannot carry facts")
        if self.intent in {"UNRELATED", "UNCLEAR"} and (self.excluded_ingredients or self.allergens
                                                          or self.required_ingredients or self.no_spicy):
            raise ValueError("unsupported intent cannot carry conditions")
        if any(not n.strip() or len(n) > 60 for n in self.excluded_ingredients + self.allergens + self.required_ingredients):
            raise ValueError("invalid condition name")
        return self


class MenuCandidate(Model):
    dish_id: str
    recipe_id: str
    recipe_version: int = Field(ge=1)
    menu_name: str
    matched_ingredients: list[str]
    additional_ingredients: list[str]
    retrieval_method: Literal["exact_id", "exact_title", "title", "vector"]
    cosine_distance: float | None = Field(default=None, ge=0, le=2)
    review_status: Literal["REVIEWED", "UNREVIEWED", "UNKNOWN"]


class MenuRecognitionOutput(Model):
    schema_version: Literal["menu-recognition/v1"] = "menu-recognition/v1"
    status: Literal["INGREDIENT_RESULT", "CANDIDATES", "NO_MATCH", "LIMITED"]
    ingredient_result: IngredientRecognitionOutput | None = None
    candidates: list[MenuCandidate] = Field(default_factory=list, max_length=3)
    issues: list[str] = Field(default_factory=list)
    statistics: dict = Field(default_factory=dict)
    execution_trace: list[dict] = Field(default_factory=list)

    @model_validator(mode="after")
    def consistent(self):
        if self.status == "INGREDIENT_RESULT":
            if self.ingredient_result is None or self.candidates:
                raise ValueError("image ends before recommendation")
        elif self.ingredient_result is not None:
            raise ValueError("unexpected ingredient result")
        if (self.status == "CANDIDATES") != bool(self.candidates):
            raise ValueError("candidate status mismatch")
        return self

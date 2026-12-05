from typing import Annotated, Literal
import unicodedata

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


Name = Annotated[str, Field(min_length=1, max_length=60)]
ReasonCode = Literal["BLUR", "LOW_LIGHT", "OCCLUDED", "TOO_FAR", "GLARE", "UNIDENTIFIABLE", "NOT_INGREDIENT"]


def normalize_name(value):
    text = " ".join(unicodedata.normalize("NFKC", value).split())
    if not text or any(unicodedata.category(c).startswith("C") for c in text):
        raise ValueError("invalid ingredient name")
    return text


class Ingredient(Model):
    name: Name
    _name = field_validator("name")(normalize_name)


class UncertainIngredient(Ingredient):
    reason: str = Field(min_length=1, max_length=240)


class Retake(Model):
    reason_code: ReasonCode
    reason: str = Field(min_length=1, max_length=240)
    guidance: str = Field(min_length=1, max_length=240)


class IngredientRecognitionInput(Model):
    image_ref: str = Field(min_length=1, max_length=180)
    job_id: str | None = Field(default=None, max_length=100)
    session_id: str | None = Field(default=None, max_length=100)
    task_id: str | None = Field(default=None, max_length=100)


class IngredientRecognitionOutput(Model):
    schema_version: Literal["ingredient-recognition/v1"] = "ingredient-recognition/v1"
    status: Literal["SUCCESS", "RETAKE_REQUIRED", "NOT_INGREDIENT"]
    ingredients: list[Ingredient] = Field(default_factory=list, max_length=60)
    uncertain_ingredients: list[UncertainIngredient] = Field(default_factory=list, max_length=60)
    retake: Retake | None = None

    @field_validator("ingredients", "uncertain_ingredients")
    @classmethod
    def deduplicate(cls, items):
        seen = set()
        return [x for x in items if not (x.name.casefold() in seen or seen.add(x.name.casefold()))]

    @model_validator(mode="after")
    def consistent(self):
        if {x.name.casefold() for x in self.ingredients} & {x.name.casefold() for x in self.uncertain_ingredients}:
            raise ValueError("confirmed and uncertain ingredients overlap")
        if self.status == "SUCCESS":
            if not self.ingredients or self.retake is not None:
                raise ValueError("success requires confirmed ingredients and no retake")
        elif self.ingredients or self.uncertain_ingredients or self.retake is None:
            raise ValueError("retake requires empty ingredients and guidance")
        elif (self.status == "NOT_INGREDIENT") != (self.retake.reason_code == "NOT_INGREDIENT"):
            raise ValueError("status and reason disagree")
        return self


class VisionObservation(Model):
    quality_issues: list[ReasonCode] = Field(max_length=7)
    analysis_possible: bool
    has_ingredients: bool
    ingredients: list[Ingredient] = Field(max_length=60)
    uncertain_ingredients: list[UncertainIngredient] = Field(max_length=60)
    proposed_status: Literal["SUCCESS", "RETAKE_REQUIRED", "NOT_INGREDIENT"]
    retake: Retake | None


class MenuRecognitionInput(Model):
    kind: Literal["MENU_ID", "TEXT", "IMAGE", "INGREDIENTS"]
    menu_id: str | None = Field(default=None, min_length=1, max_length=120)
    text: str | None = Field(default=None, min_length=1, max_length=500)
    image_ref: str | None = Field(default=None, min_length=1, max_length=180)
    ingredients: list[Ingredient] = Field(default_factory=list, max_length=60)

    @model_validator(mode="after")
    def matching_payload(self):
        values = {"MENU_ID": self.menu_id, "TEXT": self.text, "IMAGE": self.image_ref,
                  "INGREDIENTS": self.ingredients}
        if not values[self.kind] or any(v for k, v in values.items() if k != self.kind):
            raise ValueError("input kind and payload disagree")
        return self


class TextIntent(Model):
    intent: Literal["MENU", "INGREDIENTS", "UNRELATED", "UNCLEAR"]
    menu_name: str | None = Field(max_length=100)
    ingredients: list[Ingredient] = Field(max_length=60)

    @model_validator(mode="after")
    def matching_payload(self):
        if self.intent == "MENU" and (not self.menu_name or self.ingredients):
            raise ValueError("menu requires only a name")
        if self.intent == "INGREDIENTS" and (not self.ingredients or self.menu_name):
            raise ValueError("ingredients required")
        if self.intent in {"UNRELATED", "UNCLEAR"} and (self.menu_name or self.ingredients):
            raise ValueError("unsupported intent cannot carry facts")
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

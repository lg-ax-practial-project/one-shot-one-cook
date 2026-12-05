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

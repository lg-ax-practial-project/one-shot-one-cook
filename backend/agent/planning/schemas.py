"""Internal versioned planning contract. Never confuses unknown quantities with zero."""
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_serializer, model_validator
from app.schemas.contracts import CreateSession
from .appliance.models import CookingCondition, SettingValues


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


ContextOrigin = Literal["recognition", "menu_selection", "user_input", "user_setting", "user_profile",
                        "verified_recipe", "shared_link", "backend_auth"]


class ContextModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class RecipeRef(ContextModel):
    """Which recipe the user selected and where that choice came from."""
    recipe_id: str = Field(min_length=1, max_length=120)
    recipe_version: int | None = Field(default=None, ge=1, strict=True)
    source_kind: Literal["db", "external_web", "curated"] | None = None
    origin: Literal["recognition", "menu_selection", "user_input"]


class RecognizedIngredient(ContextModel):
    name: str = Field(min_length=1, max_length=60)
    origin: Literal["recognition", "user_input"]
    confirmed_by_user: bool = False


class OwnedTool(ContextModel):
    name: str = Field(min_length=1, max_length=40)
    origin: Literal["user_input", "user_profile"]


class SharedVideoRef(ContextModel):
    video_id: str = Field(pattern=r"^[A-Za-z0-9_-]{11}$")
    url: str | None = Field(default=None, max_length=300, pattern=r"^https://(www\.|m\.)?(youtube\.com|youtu\.be)/")
    origin: Literal["recognition", "shared_link", "user_input"]


class PlanningContext(ContextModel):
    """User context with provenance (planning-context/v1). Every field is optional: None/UNKNOWN means
    "not provided", never "the user has nothing". user_id stays in Backend; owned appliances arrive
    as appliance_ids resolved by Backend from the authenticated account."""
    schema_version: Literal["planning-context/v1"] = "planning-context/v1"
    recipe_refs: list[RecipeRef] = Field(default_factory=list, max_length=2)
    recognized_ingredients: list[RecognizedIngredient] | None = Field(default=None, max_length=80)
    owned_tools: list[OwnedTool] | None = Field(default=None, max_length=40)
    thermometer: Literal["OWNED", "NOT_OWNED", "UNKNOWN"] = "UNKNOWN"
    thermometer_origin: Literal["user_input", "user_profile"] | None = None
    # How each recipe's original servings are handled (TASK-3). Absent = decide from verified data.
    servings_basis: dict[str, Literal["VERIFIED", "USER_CONFIRMED", "KEEP_ORIGINAL"]] = Field(default_factory=dict)
    shared_video: SharedVideoRef | None = None
    # STEP 5 TASK 4: container/tool counts the user confirmed (answer to the plan's resource question).
    # Absent = unconfirmed (count 1 assumed for scheduling, never "enough").
    tool_capacities: dict[Annotated[str, Field(pattern=r"^tool:[a-z0-9_-]{1,40}$")],
                          Annotated[int, Field(ge=0, le=20, strict=True)]] = Field(default_factory=dict, max_length=20)
    # STEP 5 TASK 5: Backend-verified ownership, catalog id -> the user's registered appliance id. Only with
    # this mapping may Planning bind an approval-gated (Mock) setting to a task. Absent = guidance only.
    registered_appliances: dict[Annotated[str, Field(pattern=r"^catalog:[A-Z0-9][A-Z0-9-]{0,39}$")],
                                Annotated[str, Field(min_length=1, max_length=80)]] = Field(default_factory=dict, max_length=8)
    # STEP 5-B B12 (approved option A): the user's own induction level per task ("<recipe_id>:<task id>"), chosen
    # inside the official usage range Planning showed. Code validates it; it is never a manufacturer recommendation.
    induction_levels: dict[Annotated[str, Field(min_length=3, max_length=160)],
                           Annotated[int, Field(ge=1, le=9, strict=True)]] = Field(default_factory=dict, max_length=8)

    @model_validator(mode="after")
    def consistent(self):
        if len({r.recipe_id for r in self.recipe_refs}) != len(self.recipe_refs):
            raise ValueError("duplicate recipe reference")
        if (self.thermometer == "UNKNOWN") != (self.thermometer_origin is None):
            raise ValueError("thermometer answer needs its origin")
        return self


class PlanningRequest(CreateSession):
    job_id: str | None = None
    session_id: str | None = None
    task_id: str | None = None
    auto_generate: bool = Field(default=False, strict=True)
    base_servings: dict[str, Decimal] = Field(default_factory=dict)
    context: PlanningContext | None = None

    @model_validator(mode="after")
    def valid_base_servings(self):
        if self.auto_generate and self.guide_mode=='reference':
            raise ValueError('reference-only guide cannot request executable automatic planning')
        if set(self.base_servings) - set(self.recipe_ids) or any(not x.is_finite() or x <= 0 for x in self.base_servings.values()):
            raise ValueError("base servings must be positive and belong to selected recipes")
        if self.context is not None:
            ids = set(self.recipe_ids)
            if {r.recipe_id for r in self.context.recipe_refs} - ids or set(self.context.servings_basis) - ids:
                raise ValueError("context must reference selected recipes")
            if set(self.context.registered_appliances) - set(self.appliance_ids):
                raise ValueError("registered appliances must be selected appliances")
            if any(v == "USER_CONFIRMED" and rid not in self.base_servings
                   for rid, v in self.context.servings_basis.items()):
                raise ValueError("user-confirmed servings basis needs the confirmed base servings")
        return self


class Issue(Model):
    code: str
    location: str
    reason: str
    severity: Literal["limitation", "error", "system"] = "limitation"


class Source(Model):
    kind: Literal["db", "team_curated", "manufacturer", "fixture", "llm_extracted"]
    reference: str | None = None
    checked_on: date | None = None
    checked_by: str | None = None
    recipe_id: str | None = None
    version: int | None = Field(default=None, ge=1)


class Ingredient(Model):
    key: str = Field(min_length=1)
    name: str = Field(min_length=1)
    amount_text: str = ""
    quantity: Decimal | None = Field(default=None, ge=0)
    unit: str | None = None
    scale: Literal["linear", "fixed", "qualitative"] | None = None


class Tool(Model):
    tool_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    resource_id: str = Field(min_length=1, pattern=r"^tool:")
    quantity: int = Field(default=1, ge=1, strict=True)
    used_by: list[str] = Field(default_factory=list)
    cleaning_tasks: list[str] = Field(default_factory=list)
    cleaning_required: bool = False
    cleaning_instruction: str | None = None
    container_conditions: str | None = None


class ApplianceRequirement(Model):
    requirement_id: str = Field(min_length=1)
    appliance_type: str
    task_ids: list[str] = Field(min_length=1)
    source_setting: dict = Field(default_factory=dict)
    cooking_condition: CookingCondition | None = None


class ApplianceSetting(Model):
    setting_id: str
    task_ids: list[str] = Field(default_factory=list)
    recipe_id: str | None = None
    appliance_id: str | None = None
    model_code: str | None = None
    cooking_mode: str | None = None
    source_setting: dict = Field(default_factory=dict)
    calculated_setting: dict | None = None
    final_setting: dict | None = None
    conversion_rule_id: str | None = None
    conversion_rule_version: int | None = None
    compatibility: Literal["DIRECT_MATCH", "OFFICIAL_MAPPING", "VERIFIED_CONVERSION", "MANUAL_GUIDANCE", "UNSUPPORTED", "UNKNOWN"] = "UNKNOWN"
    candidate_setting: dict | None = None
    calculation_trace: list[dict] = Field(default_factory=list)
    source_refs: list[str] = Field(default_factory=list)
    validation_status: Literal["NOT_IMPLEMENTED", "UNVERIFIED", "VERIFIED", "FIXTURE_VALIDATED", "FAILED"] = "NOT_IMPLEMENTED"
    execution_type: Literal["manual", "automatic", "unsupported"] = "unsupported"
    requires_user_approval: bool = True
    limitation: str | None = None
    # G03: the one setting value shown to the user ("인덕션 6단"); always the same value as final_setting.
    display_text: str | None = Field(default=None, max_length=60)
    validation_issues: list[Issue] = Field(default_factory=list)
    data_mode: Literal["live", "fixture"] = "live"
    selection_origin: Literal["catalog", "registered", "fixture"] | None = None
    required_resources: dict[str, int] = Field(default_factory=dict)
    resource_capacities: dict[str, int] = Field(default_factory=dict)

    @model_validator(mode="after")
    def final_requires_proof(self):
        if self.final_setting is not None and (self.validation_status != "VERIFIED" or self.data_mode != "live" or self.validation_issues):
            raise ValueError("final settings require live verified evidence and no issues")
        if self.final_setting is not None:
            SettingValues.model_validate(self.final_setting)
        if self.validation_status == "VERIFIED" and self.final_setting is None:
            raise ValueError("verified result requires a final setting")
        if self.execution_type == "automatic":
            raise ValueError("phase two does not establish device control capability")
        level = (self.final_setting or {}).get("heat_level")
        if self.display_text is not None and (self.final_setting is None or (level is not None and f"{level}단" not in self.display_text)):
            raise ValueError("display text must show the final setting")  # G03: shown value == transferred value
        return self


class StepIngredient(Model):
    """G2 card ingredient (planning-step-card/v1). amount_text is final display text from Planning, or None."""
    name: str = Field(min_length=1, max_length=80)
    amount_text: str | None = Field(min_length=1, max_length=40)


CARD_FIELDS = ("title", "ingredients")


class CookingTask(Model):
    task_id: str = Field(min_length=1)
    recipe_id: str = ""
    seq: int = Field(ge=0)
    label: str = Field(min_length=1)
    instruction: str = Field(min_length=1)
    depends_on: list[str] = Field(default_factory=list)
    task_type: Literal["ACTIVE", "PASSIVE", "MONITORED", "CHECK"] = "ACTIVE"
    duration_sec: int | None = Field(default=None, ge=0, strict=True)
    required_resources: dict[str, int] = Field(default_factory=dict)
    resource_assignments: dict[str, list[int]] = Field(default_factory=dict)
    tool_ids: list[str] = Field(default_factory=list)
    appliance_setting_ref: str | None = None
    allow_parallel_active: bool = False
    parallel_safe: bool = False
    allow_with_monitored: bool = False
    quantity_safe_without_templates: bool = False
    quantity_template_complete: bool = False
    # G2 display fields (planning-step-card/v1). Never execution policy: they do not change plan readiness.
    title: str | None = Field(default=None, min_length=1, max_length=30)
    ingredients: list[StepIngredient] = Field(default_factory=list, max_length=30)

    @model_serializer(mode="wrap")
    def _card_fields_only_when_given(self, handler):
        # New Planning output always sets both fields (null/[] included). A plan stored before the card
        # contract has no such keys: omitting unset card fields keeps its dump, and so Cooking's plan_hash
        # of an in-progress session, unchanged.
        data = handler(self)
        if isinstance(data, dict):
            for key in CARD_FIELDS:
                if key not in self.model_fields_set:
                    data.pop(key, None)
        return data

    @model_validator(mode="after")
    def resources_positive(self):
        if any(type(n) is not int or n < 1 for n in self.required_resources.values()):
            raise ValueError("resource quantities must be positive integers")
        return self


class PlanningFacts(Model):
    base_servings: Decimal | None = Field(default=None, gt=0)
    ingredients: list[Ingredient] = Field(min_length=1)
    required_tools: list[Tool] = Field(default_factory=list)
    tasks: list[CookingTask] = Field(min_length=1)
    appliance_requirements: list[ApplianceRequirement] = Field(default_factory=list)
    preference_rules: dict[str, dict[str, str]] = Field(default_factory=dict)
    # safety task ID -> tasks that must explicitly depend on its completion
    required_safety_tasks: dict[str, list[str]] = Field(default_factory=dict)


class CuratedRecipe(Model):
    # Top-level Cooking extensions (including vision_check) are preserved by repository,
    # and are deliberately outside this projection of Planning-owned fields.
    recipe_id: str = Field(min_length=1, pattern=r"^[^:]+$")
    recipe_version: int = Field(ge=1, strict=True)
    schema_version: Literal["1.0"] = "1.0"
    source: Source
    verification: dict
    planning: PlanningFacts


class Stage(Model):
    stage_id: str
    task_ids: list[str] = Field(min_length=1)


class CookingPlan(Model):
    plan_schema_version: Literal["1.0"] = "1.0"
    recipes: list[dict] = Field(default_factory=list)
    target_servings: int | None = Field(default=None, ge=1, le=4)
    ingredients: list[dict] = Field(default_factory=list)
    required_tools: list[Tool] = Field(default_factory=list)
    appliance_settings: list[ApplianceSetting] = Field(default_factory=list)
    appliance_specs: list[dict] = Field(default_factory=list)
    cooking_tasks: list[CookingTask] = Field(default_factory=list)
    dependencies: list[tuple[str, str]] = Field(default_factory=list)
    stages: list[Stage] = Field(default_factory=list)
    calculation_trace: list[dict] = Field(default_factory=list)
    sources: list[Source] = Field(default_factory=list)
    validation_issues: list[Issue] = Field(default_factory=list)
    recipe_analysis: list[dict] = Field(default_factory=list)
    evidence: list[dict] = Field(default_factory=list)
    evidence_events: list[dict] = Field(default_factory=list)
    spec_supplements: list[dict] = Field(default_factory=list)
    web_calculation_previews: list[dict] = Field(default_factory=list)
    missing_fields: list[dict] = Field(default_factory=list)
    api_usage: dict = Field(default_factory=dict)
    execution_ready: bool = False
    plan_status: Literal["READY", "LIMITED", "BLOCKED"] = "BLOCKED"
    data_mode: Literal["live", "fixture"]

    @model_validator(mode="after")
    def readiness(self):
        ready = self.plan_status == "READY"
        if self.execution_ready != ready:
            raise ValueError("readiness and status disagree")
        if ready and (self.data_mode != "live" or self.validation_issues or not self.cooking_tasks):
            raise ValueError("READY requires live, validated, nonempty plan")
        return self


class DetailedPlanningOutput(Model):
    contract_version: Literal["planning-3.0"] = "planning-3.0"
    task_drafts: list[dict] = Field(default_factory=list)
    plan: CookingPlan
    plan_status: Literal["READY", "LIMITED", "BLOCKED"]
    execution_trace: list[dict] = Field(default_factory=list)

    @model_validator(mode="after")
    def consistent_status(self):
        if self.plan_status != self.plan.plan_status or (self.plan_status != "READY" and self.task_drafts):
            raise ValueError("detailed status and executable drafts must match plan readiness")
        return self

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import UUID4, BaseModel, ConfigDict, Field, model_validator

from app.schemas.ingredient_recognition import IngredientRecognitionOutput, Retake


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Error(Model):
    code: str
    message: str
    details: dict = Field(default_factory=dict)


class ErrorResponse(Model):
    error: Error


class Version(Model):
    plan_version: int = Field(ge=0)


Taste = Literal["low", "normal", "high"]


class Preference(Model):
    spicy: Taste = "normal"
    salt: Taste = "normal"


class CreateSession(Model):
    recipe_ids: list[str] = Field(min_length=1, max_length=2)
    servings: int = Field(ge=1, le=4)
    preferences: dict[str, Preference] = Field(default_factory=dict)
    appliance_ids: list[str] = Field(max_length=8)
    guide_mode: Literal["reference", "detailed"] | None = None

    @model_validator(mode="after")
    def valid_ids(self):
        if len(set(self.recipe_ids)) != len(self.recipe_ids) or len(
            set(self.appliance_ids)
        ) != len(self.appliance_ids):
            raise ValueError("duplicate id")
        if set(self.preferences) - set(self.recipe_ids):
            raise ValueError("unexpected recipe")
        if self.guide_mode == "reference" and (
            len(self.recipe_ids) != 1 or self.preferences or self.appliance_ids
        ):
            raise ValueError("reference guide takes one recipe, without personalization or devices")
        return self


class SessionCreateRequest(CreateSession):
    auto_generate: bool = Field(default=False, strict=True)
    # User-confirmed original servings for recipes whose source does not state them.
    # Source-declared servings still take precedence inside Planning.
    base_servings: dict[str, Annotated[int, Field(ge=1, le=20, strict=True)]] | None = None

    @model_validator(mode="after")
    def validate_generation_mode(self):
        if self.auto_generate and self.guide_mode != "detailed":
            raise ValueError("auto_generate requires detailed guide mode")
        if self.base_servings and (not self.auto_generate or set(self.base_servings) - set(self.recipe_ids)):
            raise ValueError("base_servings requires auto_generate and selected recipes")
        return self


class StepIngredient(Model):
    name: str = Field(min_length=1, max_length=80)
    amount_text: str | None = Field(min_length=1, max_length=40)


class PreferenceNote(Model):
    preference: Literal["spicy", "salt"]
    value: str = Field(max_length=20)
    text: str = Field(min_length=1, max_length=300)


class Task(Model):
    photo_allowed: bool | None = None
    task_id: str
    recipe_id: str
    label: str
    title: str | None = Field(default=None, min_length=1, max_length=30)
    ingredients: list[StepIngredient] = Field(default_factory=list, max_length=30)
    state: Literal["pending", "active", "done"] = "pending"
    extra_s: int = Field(default=0, ge=0)
    task_revision: int = 0
    # Example picture for the step card (Agent step-images/v1): a reference only, never the user's food.
    image_url: str | None = Field(default=None, max_length=200)
    image_alt: str | None = Field(default=None, max_length=200)
    # P0 TASK 3: existing = catalog picture, generated = AI picture made and checked for this step, pending = a guide
    # drawing is shown while the picture is being made, fallback = guide drawing only. image_key identifies the step
    # content the generated picture was made for.
    image_status: Literal["existing", "generated", "pending", "fallback"] | None = None
    image_key: str | None = Field(default=None, max_length=64)
    # Scene of the picked reference video for this step (Agent reference-video map). A reference only.
    video_url: str | None = Field(default=None, max_length=300)
    video_start_sec: int | None = Field(default=None, ge=0)
    video_end_sec: int | None = Field(default=None, ge=0)
    # Agent plan estimate for the step timer (seconds). An estimate only: never a doneness or safety time.
    time_min_sec: int | None = Field(default=None, ge=0, le=86400)
    time_max_sec: int | None = Field(default=None, ge=0, le=86400)
    # Agent taste notes (spicy/salt preference) for this step, shown on the step card as text only.
    preference_notes: list[PreferenceNote] = Field(default_factory=list, max_length=6)


class Session(Version):
    session_id: str
    state: Literal[
        "planning", "plan_failed", "ready", "cooking", "finished", "saved", "cancelled"
    ]
    hold: Literal["none", "waiting_answer", "safety"] = "none"
    recipe_ids: list[str]
    tasks: list[Task] = Field(default_factory=list)
    active_jobs: list[str] = Field(default_factory=list)
    saved_at: str | None = None
    guide_mode: Literal["reference", "detailed"] | None = None
    recipe_title: str | None = None
    planning_result: DetailedPlanResult | None = None
    cooking_engine: Literal["agent"] | None = None
    cooking: dict | None = None
    # Web/video recipes this session was planned from (REVIEW-R03): origin, URL, retrieved time, not reviewed.
    external_sources: list[dict] | None = None


class Accepted(Version):
    job_id: str
    session_id: str


class MenuAccepted(Model):
    job_id: str
    session_id: None = None
    plan_version: None = None


class MenuLink(Model):
    kind: Literal["link"]
    url: str = Field(min_length=6, max_length=2048)


class TextRecognitionRequest(Model):
    text: str = Field(min_length=1, max_length=200)


MenuDecision = Literal["DB_MATCH", "COMPONENT_DISHES", "WEB_FALLBACK", "NO_FALLBACK"]


class TextRecognitionResult(Model):
    status: Literal["CANDIDATES", "LIMITED", "NO_MATCH"]
    items: list[dict] = Field(max_length=3)
    issues: list[str]
    message: str | None = None
    safety_notice: str | None = None
    decision: MenuDecision
    menu: str | None
    decision_reason: str | None
    # P0 TASK 2: the sentence names one menu the catalog lacks; the app may offer the web recipe search
    # (with the user's consent, as for a bare menu name). Never searched here.
    web_search_available: bool = False


class MenuResult(Model):
    source: str
    detected_ingredients: list[str]
    recipe_ids: list[str]
    next_action: Literal[
        "confirm_ingredients", "confirm_menu", "search_by_name", "retake"
    ]
    dish_name: str | None = None
    retake: Retake | None = None
    decision: MenuDecision | None = None
    menu: str | None = None
    decision_reason: str | None = None
    # DB candidates are offered for explicit selection.
    candidates: list[dict] = Field(default_factory=list, max_length=10)
    lookup_basis: Literal["EXACT_MENU", "COMPONENT_DISHES"] | None = None
    notice: str | None = None
    # Shared video link (R04): the video's own recipe, saved to the user's account as an ext- snapshot.
    video_recipe: VideoRecipePreview | None = None
    external_recipe_id: str | None = None


class VideoRecipeIngredient(Model):
    name: str
    amount_text: str = ""


class VideoRecipeStep(Model):
    seq: int
    instruction: str
    video_start_sec: int | None = None
    video_end_sec: int | None = None


class VideoRecipePreview(Model):
    """Read-only view of the extracted recipe. Amounts appear only where the video stated them."""
    origin: Literal["video_description", "shared_video"] | None = None
    found: bool
    title: str | None = None
    base_servings: int | None = None
    source_url: str | None = None
    source_title: str | None = None
    ingredients: list[VideoRecipeIngredient] = Field(default_factory=list)
    steps: list[VideoRecipeStep] = Field(default_factory=list)
    issues: list[str] = Field(default_factory=list)


class Recipe(Model):
    recipe_id: str
    label: str
    verified: bool


class RecipeSearch(Model):
    items: list[Recipe]
    suggestions: list[Recipe]


class Ingredients(Model):
    ingredients: list[Annotated[str, Field(min_length=1, max_length=60)]] = Field(
        max_length=60
    )


class Match(Recipe):
    match_ratio: float
    used: list[str]
    missing: list[str]


class Matches(Model):
    items: list[Match]


class ReferenceVideo(Model):
    title: str = Field(min_length=1)
    url: str


class ReferenceVideos(Model):
    videos: list[ReferenceVideo] = Field(max_length=3)


class CookingSpeech(Model):
    text: Annotated[str, Field(min_length=1, max_length=600)]


class CookingQuestion(Model):
    question: str = Field(min_length=1, max_length=300, pattern=r"\S")
    task_id: str | None = Field(default=None, min_length=1, max_length=100)


class CookingHelp(Model):
    help_id: str
    title: str
    description: str
    steps: list[str] = []
    tips: list[str] = []


class CookingAnswer(Model):
    """Fields after state_changed are optional and left out when empty, so older clients see no change."""
    answer: str
    state_changed: Literal[False] = False
    intent: str | None = None
    source: Literal["dictionary", "recipe", "llm", "safety"] | None = None
    help_id: str | None = None
    help: CookingHelp | None = None
    image_url: str | None = None
    suggested_event: dict | None = None  # A suggestion only; the client sends the real event after the user taps.
    task_ids: list[str] | None = None
    retryable: bool | None = None


class CookingVoiceInput(Model):
    text: str = Field(min_length=1, max_length=300, pattern=r"\S")


class CookingVoiceIntent(Model):
    intent: Literal[
        "next_step", "previous_step", "repeat_step", "photo_check",
        "open_preparation_help", "confirm_safety", "cooking_question", "no_action",
        "confirm_next_step", "open_video", "close_video",
    ]


class Created(Accepted):
    state: Literal["planning"] = "planning"


class Replan(Version):
    servings: int | None = Field(default=None, ge=1, le=4)
    preferences: dict[str, Preference] | None = None


class ConsentItems(Model):
    privacy: bool
    history_storage: bool
    test_photo_storage: bool


class ConsentInput(Model):
    version: str = Field(min_length=1, max_length=64)
    items: ConsentItems


class ConsentAccepted(Model):
    version: str
    agreed_at: str


class ConsentStatus(ConsentAccepted):
    items: ConsentItems


class ApplianceModel(Model):
    model_code: str
    display_name: str
    appliance_type: str


class ApplianceModels(Model):
    items: list[ApplianceModel]


class RegisterAppliance(Model):
    model_code: str = Field(min_length=1, max_length=100)
    source: Literal["catalog"] = "catalog"


class UserAppliance(ApplianceModel):
    appliance_id: str
    connection: Literal["not_connected", "status_only"]
    is_demo: bool = False


class UserAppliances(Model):
    items: list[UserAppliance]


class Me(Model):
    user_id: str
    active_session_id: str | None
    appliance_ids: list[str]
    consent: ConsentStatus | None = None
    demo_appliance_status: Literal["ready", "unavailable"] | None = None


class AgentContext(Model):
    job_id: str
    session_id: str
    task_id: str | None


class AgentPlanInput(SessionCreateRequest, AgentContext):
    pass


class AgentPhotoInput(AgentContext):
    task_id: str
    task_revision: int
    image_ref: str
    scenario: Literal["retake", "ask", "normal"]
    retakes: int
    resume: bool = False
    answer: str | None = None
    question_id: str | None = None


class EventBase(Version):
    event_id: UUID4
    task_id: str


class SafetyMeasurement(Model):
    temperature_c: float = Field(ge=-50, le=300, allow_inf_nan=False)
    held_sec: int = Field(ge=0, le=7200, strict=True)
    method: Literal["FOOD_THERMOMETER"] = "FOOD_THERMOMETER"


class Complete(EventBase):
    type: Literal["task_completed"]
    confirm_unmet: bool = False
    # Agent Cooking sessions only: an explicit safety confirmation or a thermometer reading.
    safety_confirmed: bool = False
    measurement: SafetyMeasurement | None = None


class Acknowledge(EventBase):
    type: Literal["photo_result_acknowledged"]
    job_id: str


class Answer(EventBase):
    type: Literal["answer_submitted"]
    job_id: str
    question_id: str
    answer: str = Field(min_length=1, max_length=120)


class TimerElapsed(EventBase):
    """Agent Cooking sessions only: the step timer in the app reached its estimate. A reminder, never a completion."""
    type: Literal["timer_elapsed"]


Event = Annotated[Complete | Acknowledge | Answer | TimerElapsed, Field(discriminator="type")]


class Cancel(Version):
    reason: Literal["user_stop", "safety"]


class Cancelled(Version):
    session_id: str
    state: Literal["cancelled"]
    notice: str


class Saved(Version):
    session_id: str
    state: Literal["saved"]
    saved_at: str


class SessionDeleted(Model):
    session_id: str
    deleted: Literal[True]


class History(Model):
    items: list[Saved]
    limit: int
    offset: int
    total: int


class Draft(Model):
    recipe_id: str
    label: str = Field(min_length=1, max_length=200)


class PlanOutput(Model):
    task_drafts: list[Draft] = Field(min_length=1, max_length=64)


class ReferencePlanOutput(Model):
    task_drafts: list[Task]
    recipe_title: str = Field(min_length=1)


PreviewStatus = Literal["LIMITED", "BLOCKED"]


class PlanningIssue(Model):
    code: str
    location: str
    reason: str
    severity: Literal["limitation", "error", "system"]


class PreviewPlan(Model):
    model_config = ConfigDict(extra="allow")

    data_mode: Literal["fixture"]
    execution_ready: Literal[False]
    plan_status: PreviewStatus
    validation_issues: list[PlanningIssue]


class PlanningPreview(Model):
    contract_version: Literal["planning-3.0"]
    task_drafts: list[dict] = Field(max_length=0)
    plan: PreviewPlan
    plan_status: PreviewStatus
    execution_trace: list[dict]

    @model_validator(mode="after")
    def consistent_status(self):
        if self.plan_status != self.plan.plan_status:
            raise ValueError("preview status and plan status must match")
        return self


class MenuPlanRequest(Model):
    menu: str = Field(min_length=1, max_length=60)
    servings: int = Field(default=2, ge=1, le=4)
    allow_external: bool = Field(default=False, strict=True)


class MenuPlanPreview(Model):
    """Agent menu-plan-preview/v1. Never executable: no session, tasks or device commands come from it."""
    model_config = ConfigDict(extra="allow")

    schema_version: Literal["menu-plan-preview/v1"]
    menu: str
    origin: Literal["db", "external"] | None
    plan_status: Literal["READY", "LIMITED", "BLOCKED"] | None
    executable: Literal[False]
    tasks: list[dict]
    issues: list[dict]
    # Set by the Backend when a web recipe was found: the user's stored snapshot (ext-...), never a catalog id.
    external_recipe_id: str | None = None


class DetailedPlanPayload(PreviewPlan):
    data_mode: Literal["live"]
    execution_ready: bool
    plan_status: Literal["READY", "LIMITED", "BLOCKED"]
    cooking_tasks: list[dict]
    appliance_settings: list[dict]


class DetailedPlanResult(Model):
    contract_version: Literal["planning-3.0"]
    task_drafts: list[dict] = Field(max_length=0)
    plan: DetailedPlanPayload
    plan_status: Literal["READY", "LIMITED", "BLOCKED"]
    execution_trace: list[dict]
    # True only when Agent Cooking is enabled and accepted this READY plan (dry run, nothing stored).
    start_allowed: bool = False

    @model_validator(mode="after")
    def consistent_status(self):
        if self.plan_status != self.plan.plan_status or self.plan.execution_ready != (self.plan_status == "READY"):
            raise ValueError("detailed planning status and readiness must agree")
        if self.start_allowed and self.plan_status != "READY":
            raise ValueError("only a READY plan can start cooking")
        return self


Session.model_rebuild()
MenuResult.model_rebuild()


class Question(Model):
    question_id: str
    message: str


class PhotoResultSections(Model):
    observation: str
    guidance: str | None = None
    heat_adjustment: str | None = None
    doneness: str | None = None


class PhotoOutput(Model):
    sections: PhotoResultSections | None = None
    check_kind: Literal["cutting", "observation", "doneness"] | None = None
    status: Literal["completed", "waiting_input"]
    judgement: Literal["UNKNOWN", "NORMAL"] | None = None
    next_action: (
        Literal["RETAKE", "MEASURE", "GO_NEXT", "KEEP_COOKING", "ANSWER_QUESTION"]
        | None
    ) = None
    message: str
    unknown_reason: Literal["BLUR", "NOT_VISIBLE_IN_PHOTO"] | None = None
    question: Question | None = None

    @model_validator(mode="after")
    def shape(self):
        if self.status == "waiting_input":
            if self.question is None or self.next_action != "ANSWER_QUESTION":
                raise ValueError("missing question")
        elif (
            self.question
            or not self.judgement
            or not self.next_action
            or self.next_action == "ANSWER_QUESTION"
        ):
            raise ValueError("invalid completed result")
        if (
            self.status == "completed"
            and self.judgement == "UNKNOWN"
            and not self.unknown_reason
        ):
            raise ValueError("missing reason")
        if self.judgement == "UNKNOWN" and self.next_action == "GO_NEXT":
            raise ValueError("unknown judgement cannot advance cooking")
        return self


class StepImageFocus(Model):
    """The step the user is looking at (parallel cooking): its picture is made next."""
    task_id: str = Field(min_length=1, max_length=120)


class VideoLinkRequest(Model):
    """Find scenes in a chosen video, or select a video when the URL is omitted."""
    recipe_id: str = Field(min_length=1, max_length=120)
    url: str | None = Field(default=None, min_length=1, max_length=300, pattern=r"^https://")


class VideoLinkResult(Model):
    status: Literal["LINKED", "NO_MATCH", "STALE_PLAN", "STALE_RECIPE", "FAILED"]
    linked_tasks: int = Field(ge=0)
    video_url: str | None = None
    video_title: str | None = None
    # Automatic search only: YouTube/Gemini calls, languages searched and seconds spent (P0 TASK 3).
    metrics: dict | None = None


class Job(Model):
    updated_at: str | None = None
    plan_version: int | None = Field(default=None, ge=0)
    job_id: str
    session_id: str | None
    task_id: str | None
    type: Literal["plan", "photo_check", "menu_recognition", "menu_plan", "video_link"]
    status: Literal["queued", "processing", "completed", "waiting_input", "failed"]
    stage: str | None = None
    result: (
        PlanOutput | ReferencePlanOutput | PlanningPreview | DetailedPlanResult | PhotoOutput | MenuResult
        | IngredientRecognitionOutput | MenuPlanPreview | VideoLinkResult | None
    ) = None
    error: Error | None = None


class ExternalRecipeSummary(Model):
    """A web/video recipe the user saved from a preview (REVIEW-R03). Not reviewed, not in the catalog."""
    recipe_id: str
    origin: Literal["web", "video"]
    title: str
    source_url: str
    source_title: str | None = None
    retrieved_at: str
    saved_at: str
    human_reviewed: Literal[False]


class ExternalRecipes(Model):
    items: list[ExternalRecipeSummary]


class ExternalRecipeIngredient(Model):
    name: str
    amount_text: str | None = None


class ExternalRecipeDetail(ExternalRecipeSummary):
    base_servings: float | None = None
    ingredients: list[ExternalRecipeIngredient]
    steps: list[str]


class ExternalRecipeDeleted(Model):
    recipe_id: str
    deleted: Literal[True]


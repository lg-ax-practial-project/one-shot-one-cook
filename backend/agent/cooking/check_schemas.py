"""Cooking vision check contract: checkpoint data, model observation and Python decision result.

The model only observes (quality, target, step-defined items). Python decides (agent/cooking/check_rules.py).
Checkpoint data is recipe policy data, never hard-coded in decision code.
"""
from dataclasses import dataclass
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator


class Model(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False, str_strip_whitespace=True)


QualityIssue = Literal['BLUR', 'DARK', 'GLARE', 'STEAM', 'OCCLUDED', 'OUT_OF_FRAME']
Assessment = Literal['RETAKE_REQUIRED', 'EXPECTED_STATE', 'NOT_YET', 'POSSIBLE_OVERCOOKING', 'UNCERTAIN', 'SAFETY_NOTICE']
RecommendedAction = Literal['RETAKE', 'CONFIRM_COMPLETION', 'EXTEND_AND_RECHECK', 'CHECK_HEAT_AND_STATE',
                            'REDUCE_HEAT_OR_ADJUST', 'ASK_USER', 'KEEP_MINIMUM_TIME']
RetakeReason = Literal['BLUR', 'DARK', 'GLARE', 'STEAM', 'OCCLUDED', 'OUT_OF_FRAME', 'TARGET_NOT_VISIBLE', 'WRONG_TARGET']
CheckDecision = Literal['ACCEPT_COMPLETION', 'ACCEPT_EXTENSION', 'DECLINE']
Code = str


class ObservationItemSpec(Model):
    item_id: str = Field(pattern=r'^[a-z][a-z0-9_]{0,40}$')
    label: str = Field(min_length=1, max_length=60)
    look_for: str = Field(min_length=1, max_length=200)  # What the observer should describe; not a verdict.
    allowed_values: list[str] = Field(min_length=2, max_length=8)
    expected_values: list[str] = Field(min_length=1, max_length=8)
    overcook_values: list[str] = Field(default_factory=list, max_length=8)
    value_descriptions: dict[str, str] = Field(default_factory=dict)  # Observable meaning of each value (prompt data).

    @model_validator(mode='after')
    def values_known(self):
        allowed = set(self.allowed_values)
        if not set(self.value_descriptions) <= allowed or any(len(v) > 160 for v in self.value_descriptions.values()):
            raise ValueError('value descriptions must describe allowed values')
        if len(allowed) != len(self.allowed_values) or not set(self.expected_values) <= allowed or not set(self.overcook_values) <= allowed:
            raise ValueError('checkpoint values must come from allowed_values')
        if set(self.expected_values) & set(self.overcook_values):
            raise ValueError('expected and overcook values overlap')
        return self


class AllowedExtension(Model):
    """Recipe-reviewed extra time range. Without it, no numeric extension is ever proposed."""
    step_sec: int = Field(gt=0, le=1800, strict=True)
    max_total_extra_sec: int = Field(gt=0, le=3600, strict=True)
    source_ref: str = Field(min_length=1, max_length=300)

    @model_validator(mode='after')
    def bounded(self):
        if self.step_sec > self.max_total_extra_sec:
            raise ValueError('step exceeds allowed range')
        return self


class CheckpointSource(Model):
    kind: Literal['TEST_FIXTURE', 'REVIEWED_RECIPE']
    reference: str = Field(min_length=1, max_length=300)


class VisionCheckpoint(Model):
    schema_version: Literal['cooking-checkpoint/v1'] = 'cooking-checkpoint/v1'
    checkpoint_id: str = Field(min_length=1, max_length=120)
    source: CheckpointSource
    target: str = Field(min_length=1, max_length=120)  # Food and container visible at this step.
    step_goal: str = Field(min_length=1, max_length=200)
    items: list[ObservationItemSpec] = Field(min_length=1, max_length=6)
    allowed_extension: AllowedExtension | None = None
    overcook_guidance: str = Field(min_length=1, max_length=300)
    not_yet_question: str = Field(min_length=1, max_length=300)  # Asked when the allowed range is exceeded.
    photo_unverifiable_safety: list[str] = Field(default_factory=list, max_length=4)
    retake_tips: dict[RetakeReason, str] = Field(default_factory=dict)

    @model_validator(mode='after')
    def unique_items(self):
        if len({i.item_id for i in self.items}) != len(self.items):
            raise ValueError('duplicate checkpoint item')
        return self


@dataclass(frozen=True)
class GenericPhotoCheckpoint:
    """Internal observation context for an unreviewed task."""

    checkpoint_id: str
    target: str
    step_goal: str
    task_type: str
    confirmation_instruction: str
    items: tuple[ObservationItemSpec, ...]


@dataclass(frozen=True)
class GenericPhotoGuidance:
    """Advisory text with no structured result or confirmation action."""

    code: str
    notices: tuple[str, ...]
    # Hotfix v4 T7: where the advice was given, so a retake counts toward the same retake limit as reviewed checks.
    task_id: str | None = None
    task_revision: int | None = None
    check_id: str | None = None
    image_ref: str | None = None


# ---- Model observation (structured output; the model never decides completion) ----

class ItemObservation(Model):
    item_id: str = Field(max_length=41)
    value: str | None = Field(default=None, max_length=40)  # One of allowed_values, or null when not visible.
    uncertain: bool
    note: str = Field(default='', max_length=200)


class CookingVisionObservation(Model):
    quality_issues: list[QualityIssue] = Field(max_length=6)
    quality_usable: bool
    target_visible: bool
    target_matches_step: Literal['YES', 'NO', 'UNSURE']
    target_description: str = Field(default='', max_length=200)
    items: list[ItemObservation] = Field(max_length=6)


# ---- Python decision result ----

class ObservedItem(Model):
    item_id: str
    label: str
    value: str | None
    note: str = ''


class ExpectedItem(Model):
    item_id: str
    label: str
    expected_values: list[str]


class ImageQuality(Model):
    status: Literal['GOOD', 'POOR']
    issues: list[QualityIssue] = Field(default_factory=list)


class ExtensionProposal(Model):
    proposed_extra_sec: int | None = Field(default=None, gt=0, strict=True)
    basis: Literal['RECIPE_ALLOWED_RANGE', 'NO_NUMERIC_BASIS']
    basis_ref: str | None = None
    reason_code: str
    guidance: str

    @model_validator(mode='after')
    def evidence_bound(self):
        numeric = self.basis == 'RECIPE_ALLOWED_RANGE'
        if numeric != (self.proposed_extra_sec is not None) or numeric != bool(self.basis_ref):
            raise ValueError('numeric extension requires a recipe allowed range reference')
        return self


class ProviderStats(Model):
    provider: str
    model: str
    calls: int = Field(ge=0)
    elapsed_ms: float = Field(ge=0)


class CookingCheckResult(Model):
    schema_version: Literal['cooking-check/v1'] = 'cooking-check/v1'
    session_id: str
    plan_version: int = Field(ge=0, strict=True)
    task_id: str
    task_revision: int = Field(ge=0, strict=True)  # Request-time revision, echoed unchanged.
    check_id: str
    checkpoint_id: str
    checkpoint_source: Literal['TEST_FIXTURE', 'REVIEWED_RECIPE']
    image_ref: str
    image_hash: str = Field(pattern=r'^[0-9a-f]{64}$')
    image_quality: ImageQuality
    observed_state: list[ObservedItem] = Field(default_factory=list)
    uncertain_observations: list[ObservedItem] = Field(default_factory=list)
    expected_state: list[ExpectedItem] = Field(default_factory=list)
    assessment: Assessment
    recommended_action: RecommendedAction
    retake_reason: RetakeReason | None = None
    retake_guidance: str | None = None
    consecutive_retakes: int = Field(default=0, ge=0)
    user_confirmation_required: bool
    user_question: str | None = None
    extension_proposal: ExtensionProposal | None = None
    safety_notice: str | None = None
    elapsed_sec: int = Field(ge=0, strict=True)
    min_elapsed_sec: int = Field(ge=0, strict=True)
    evidence: list[str] = Field(default_factory=list, max_length=12)
    provider: ProviderStats

    @model_validator(mode='after')
    def consistent(self):
        retake = self.assessment == 'RETAKE_REQUIRED'
        if retake != (self.recommended_action == 'RETAKE') or retake != bool(self.retake_reason and self.retake_guidance):
            raise ValueError('retake fields mismatch')
        if self.recommended_action == 'CONFIRM_COMPLETION' and (self.assessment != 'EXPECTED_STATE' or self.elapsed_sec < self.min_elapsed_sec):
            raise ValueError('completion proposed without expected state and safety minimum')
        if self.assessment == 'SAFETY_NOTICE' and not self.safety_notice:
            raise ValueError('safety notice text required')
        if (self.extension_proposal is not None) != (self.recommended_action == 'EXTEND_AND_RECHECK'):
            raise ValueError('extension proposal mismatch')
        if self.user_confirmation_required and self.recommended_action not in {'CONFIRM_COMPLETION', 'EXTEND_AND_RECHECK', 'ASK_USER', 'CHECK_HEAT_AND_STATE'}:
            raise ValueError('unexpected confirmation request')
        return self

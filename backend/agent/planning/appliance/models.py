from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Mode = Literal["OVEN_BAKE", "AIR_FRY", "MICROWAVE", "GRILL", "STIR_FRY", "BOIL", "SIMMER"]
Support = Literal["SUPPORTED", "UNSUPPORTED", "UNKNOWN"]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Evidence(Model):
    kind: Literal["manufacturer", "team_curated", "fixture", "retrieved", "catalog"] = "catalog"
    reference: str | None = None
    excerpt: str | None = None
    checked_on: date | None = None
    checked_by: str | None = None


def evidenced(source: Evidence) -> bool:
    return bool(source.reference and source.reference.strip() and source.excerpt and source.excerpt.strip()
                and source.checked_on and source.checked_by and source.checked_by.strip()
                and source.kind in {"manufacturer", "team_curated", "fixture"})


class Verification(Model):
    verified: bool = False


class SettingValues(Model):
    temperature_c: Decimal | None = Field(default=None, gt=0)
    duration_sec: Decimal | None = Field(default=None, gt=0)
    power_w: Decimal | None = Field(default=None, gt=0)
    heat_level: int | None = Field(default=None, ge=1, strict=True)


class Domain(Model):
    minimum: Decimal | None = Field(default=None, gt=0)
    maximum: Decimal | None = Field(default=None, gt=0)
    step: Decimal | None = Field(default=None, gt=0)
    values: list[Decimal] = Field(default_factory=list)

    @model_validator(mode="after")
    def valid_domain(self):
        if (self.minimum is None) != (self.maximum is None):
            raise ValueError("range requires both bounds")
        if self.minimum is not None and self.minimum > self.maximum:
            raise ValueError("reversed range")
        if any(not value.is_finite() or value <= 0 for value in self.values):
            raise ValueError("settings must be finite and positive")
        if self.values and (len(set(self.values)) != len(self.values) or self.minimum is not None or self.step is not None):
            raise ValueError("use discrete values or a range, not both")
        if self.step is not None and self.minimum is None:
            raise ValueError("step needs an anchored range")
        return self


class ModeSpec(Model):
    support: Support = "UNKNOWN"
    temperature_c: Domain | None = None
    duration_sec: Domain | None = None
    power_w: Domain | None = None
    heat_level: Domain | None = None
    preheat: Support = "UNKNOWN"
    cookware: list[str] = Field(default_factory=list)
    weight_range_g: tuple[Decimal, Decimal] | None = None

    @model_validator(mode="after")
    def valid_weight_range(self):
        if self.weight_range_g is not None:
            low, high = self.weight_range_g
            if not low.is_finite() or not high.is_finite() or low <= 0 or low > high:
                raise ValueError("invalid mode weight range")
        return self


class ApplianceSpec(Model):
    model_code: str
    appliance_id: str
    appliance_type: str
    display_name: str = ""
    selection_origin: Literal["catalog", "registered", "fixture"] = "catalog"
    data_mode: Literal["live", "fixture"] = "live"
    exact_model: bool = True
    modes: dict[str, ModeSpec] = Field(default_factory=dict)
    observed_temperature_c: Domain | None = None
    observed_power_w: list[Decimal] = Field(default_factory=list)
    rated_power_observation_w: Decimal | None = None
    capacity_l: Decimal | None = None
    burner_count: int | None = None
    heat_level_max: int | None = None
    max_concurrent_burners: int = 1
    flags: dict[str, Support] = Field(default_factory=dict)
    source: Evidence = Field(default_factory=Evidence)
    source_refs: list[str] = Field(default_factory=list)
    verification: Verification = Field(default_factory=Verification)
    normalization_status: Literal["COMPLETE", "PARTIAL", "FAILED"] = "PARTIAL"
    normalization_issues: list[str] = Field(default_factory=list)
    raw: dict = Field(default_factory=dict)


class CookingCondition(Model):
    food_type: str = Field(min_length=1)
    food_state: str = Field(min_length=1)
    weight_g: Decimal = Field(gt=0)
    source_mode: str = Field(min_length=1)
    source_model: str = Field(min_length=1)
    source_setting: SettingValues
    preheat: bool | None = None
    cookware: list[str] = Field(default_factory=list)
    burner_id: str | None = None
    weight_ingredient_keys: list[str] = Field(default_factory=list)
    source: Evidence = Field(default_factory=Evidence)
    verification: Verification = Field(default_factory=Verification)

    @model_validator(mode="after")
    def concrete_names(self):
        if any(not value.strip() for value in [self.food_type, self.food_state, self.source_mode, self.source_model, *self.cookware, *self.weight_ingredient_keys]):
            raise ValueError("condition fields must not be blank")
        return self


class TableEntry(Model):
    weight_g: Decimal = Field(gt=0)
    source_power_w: Decimal | None = Field(default=None, gt=0)
    setting: SettingValues


class Parameters(Model):
    temperature_offset_c: Decimal | None = None
    time_multiplier: Decimal | None = Field(default=None, gt=0)
    target_power_w: Decimal | None = Field(default=None, gt=0)
    table: list[TableEntry] = Field(default_factory=list)
    heat_map: dict[str, int] = Field(default_factory=dict)

    @model_validator(mode="after")
    def positive_heat(self):
        if any(type(value) is not int or value < 1 for value in self.heat_map.values()):
            raise ValueError("invalid heat map")
        return self


class Rounding(Model):
    policy: Literal["exact", "floor", "ceil", "nearest"] = "exact"
    max_deviation: Decimal = Field(default=Decimal(0), ge=0)


class ConversionRule(Model):
    rule_id: str = Field(min_length=1)
    rule_version: int = Field(ge=1, strict=True)
    rule_type: Literal["DIRECT_MATCH", "OFFICIAL_MAPPING", "TEMPERATURE_TIME", "POWER_TIME", "QUANTITY_TABLE", "HEAT_MAPPING"]
    source_mode: Mode
    target_mode: Mode
    source_models: list[str] = Field(min_length=1)
    target_models: list[str] = Field(min_length=1)
    food_types: list[str] = Field(min_length=1)
    food_states: list[str] = Field(min_length=1)
    weight_range_g: tuple[Decimal, Decimal]
    required_source_setting: SettingValues
    preheat: bool
    cookware: list[str] = Field(min_length=1)
    parameters: Parameters = Field(default_factory=Parameters)
    rounding_policy: dict[str, Rounding] = Field(default_factory=dict)
    allowed_final_settings: list[SettingValues] = Field(default_factory=list)
    source: Evidence
    verification: Verification = Field(default_factory=Verification)

    @model_validator(mode="after")
    def scoped_rule(self):
        low, high = self.weight_range_g
        if not low.is_finite() or not high.is_finite() or low <= 0 or low > high:
            raise ValueError("invalid weight scope")
        if any("*" in values for values in [self.source_models, self.target_models, self.food_types, self.food_states]):
            raise ValueError("unbounded wildcard scope is not verified evidence")
        if any(not value.strip() for values in [self.source_models, self.target_models, self.food_types, self.food_states, self.cookware] for value in values):
            raise ValueError("rule scope must not contain blank values")
        if set(self.rounding_policy) - set(SettingValues.model_fields):
            raise ValueError("unknown rounding field")
        return self

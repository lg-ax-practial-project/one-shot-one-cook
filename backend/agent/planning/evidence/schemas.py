from typing import Literal
from pydantic import Field
from ..schemas import Model
from ..appliance.models import ConversionRule


class Finding(Model):
    document_url: str
    scope: Literal["spec", "cooking", "conversion"]
    field_path: str
    value: str
    unit: str | None = None
    quote: str
    model_codes: list[str]
    mode: str | None = None
    food_type: str | None = None
    food_state: str | None = None
    weight_g: str | None = None
    preheat: bool | None = None
    cookware: list[str] = Field(default_factory=list)


class QuotedRule(Model):
    document_url: str
    quote: str
    rule: ConversionRule


class DocumentExtraction(Model):
    findings: list[Finding] = Field(default_factory=list)
    rule_candidates: list[QuotedRule] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)

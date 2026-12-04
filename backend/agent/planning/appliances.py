"""Phase two extension points. This module never issues device commands."""
from typing import Protocol
from .schemas import ApplianceSetting, Issue


class ApplianceProvider(Protocol):
    def get_specs(self, appliance_ids: list[str]) -> list[dict]: ...


class UnimplementedApplianceProvider:
    def get_specs(self, appliance_ids):
        return []


def adapt_requirements(recipes, appliance_ids, provider=None):
    provider = provider or UnimplementedApplianceProvider()
    specs = provider.get_specs(appliance_ids)
    settings, issues = [], []
    for recipe in recipes:
        for requirement in recipe.planning.appliance_requirements:
            setting_id = f"{recipe.recipe_id}:{requirement.requirement_id}"
            settings.append(ApplianceSetting(setting_id=setting_id, source_setting=requirement.source_setting,
                                            source_refs=[recipe.source.reference] if recipe.source.reference else [],
                                            limitation="Phase two appliance mapping and calculation not implemented"))
            issues.append(Issue(code="APPLIANCE_NOT_IMPLEMENTED", location=setting_id,
                                reason="가전 매핑 및 수치 계산은 2차 개발 범위입니다."))
    return specs, settings, issues

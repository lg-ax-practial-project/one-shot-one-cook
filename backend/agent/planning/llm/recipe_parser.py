from copy import deepcopy
from decimal import Decimal
import json
import re
from typing import Literal

from pydantic import Field
from ..schemas import CuratedRecipe, Model, PlanningFacts, Source
from ..quantity import parse_quantity, scale_ingredient
from ..appliance.models import SettingValues
from .provider import ask
from .prompts import RECIPE_PROMPT


class FieldEvidence(Model):
    location: str
    source_path: str
    quote: str
    value: str | None = None
    unit: str | None = None
    origin: Literal["llm_extracted", "llm_inferred"]


class RecipeExtraction(Model):
    recipe_id: str
    recipe_version: int
    planning: PlanningFacts
    source_refs: list[FieldEvidence] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    cooking_settings: list["PartialCookingSettings"] = Field(default_factory=list)


class PartialCookingSettings(Model):
    task_id: str
    values: SettingValues
    source_mode: str | None = None
    food_state: str | None = None
    source_model: str | None = None
    weight_g: Decimal | None = Field(default=None, gt=0)
    preheat: bool | None = None
    cookware: list[str] = Field(default_factory=list)


RecipeExtraction.model_rebuild()


class RecipeBatch(Model):
    recipes: list[RecipeExtraction]


def pointer(data, path):
    current = data
    for key in path.strip("/").split("/"):
        key = key.replace("~1", "/").replace("~0", "~")
        current = current[int(key)] if isinstance(current, list) else current[key]
    return current


def scalar_in_quote(value, quote, unit=None):
    # Numeric tokens are bounded: 20 is not evidence for 200 or a model number.
    # v3 TASK 7: a Unicode/full-width minus is the same sign as '-' (−18℃ is -18, never 18).
    quote = str(quote).translate(str.maketrans({'−': '-', '－': '-', '–': '-'}))
    try:
        expected = Decimal(str(value))
        if not expected.is_finite():
            return False
    except Exception:
        if isinstance(value, str) and re.fullmatch(r"[0-9\s.,/|]+", value.strip()):
            parts = [part for part in re.split(r"[,|\s]+", value.strip()) if part]
            return bool(parts) and all(scalar_in_quote(part, quote, unit) for part in parts)
        return str(value) in quote
    unit_alias = {"sec": "s", "초": "s", "℃": "degC", "°C": "degC", "단": "level"}
    unit = unit_alias.get(unit, unit)
    if unit in {"s", "g", "W"}:
        conversions = {"초": ("s", Decimal(1)), "s": ("s", Decimal(1)), "분": ("s", Decimal(60)), "시간": ("s", Decimal(3600)),
                       "g": ("g", Decimal(1)), "kg": ("g", Decimal(1000)), "W": ("W", Decimal(1)), "kW": ("W", Decimal(1000))}
        for number, original_unit in re.findall(r"(?<![A-Za-z0-9.])(-?\d+(?:\.\d+)?)\s*(시간|분|초|kg|g|kW|W|s)(?![A-Za-z])", quote):
            group, factor = conversions[original_unit]
            if group == unit and Decimal(number) * factor == expected:
                return True
        return False
    if unit:
        units = r"(?:℃|°C)" if unit == "degC" else "단" if unit == "level" else re.escape(unit)
        for token in re.findall(r"(?<![A-Za-z0-9.-])(-?\d+(?:\.\d+)?(?:/\d+)?)\s*" + units, quote):
            parts = token.split("/")
            if len(parts) == 2 and Decimal(parts[1]) == 0:
                continue
            actual = Decimal(parts[0]) / Decimal(parts[1]) if len(parts) == 2 else Decimal(parts[0])
            if actual == expected:
                return True
        return False
    numbers = re.findall(r"(?<![\w.-])-?\d+(?:\.\d+)?(?:/\d+)?(?![\w.-])", quote)
    # Korean quantity units can follow numbers without whitespace.
    numbers += re.findall(r"(?<![A-Za-z0-9.])\d+(?:\.\d+)?(?:/\d+)?(?=g|kg|mL|ml|L|℃|°C|초|분|시간|인분|개|큰술|작은술|W|단)", quote)
    for token in numbers:
        parts = token.split("/")
        numeric = Decimal(parts[0]) / Decimal(parts[1]) if len(parts) == 2 and Decimal(parts[1]) else Decimal(parts[0]) if len(parts) == 1 else None
        if numeric == expected:
            if not unit or unit in quote or (unit == "degC" and any(u in quote for u in ["℃", "°C"])) or (unit == "level" and "단" in quote):
                return True
    return False


def public_recipe(original):
    keys = ["recipe_id", "version", "title", "base_servings", "ingredients", "steps", "adjust_rules", "source", "raw_text"]
    raw = {k: deepcopy(original.get(k)) for k in keys}
    # No arbitrary request/context/environment dictionaries enter the prompt.
    forbidden = {"api_key", "token", "password", "authorization", "session_id", "job_id", "connection", "database_url", "db_password", "user_id"}
    def scrub(value):
        if isinstance(value, dict):
            return {key: scrub(item) for key, item in value.items() if key.lower() not in forbidden}
        if isinstance(value, list):
            return [scrub(item) for item in value]
        if isinstance(value, str) and re.search(r"(?:sk-[A-Za-z0-9]{20,}|tvly-[A-Za-z0-9-]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|postgres(?:ql)?://)", value):
            return "[REDACTED]"
        return value
    return scrub(raw)


def validate_extraction(candidate, original, source_index=0):
    failures = []
    if candidate.recipe_id != original["recipe_id"] or candidate.recipe_version != original.get("version", 1):
        failures.append("EXTRACTION_ID_VERSION_MISMATCH")
    facts = candidate.planning
    source_steps = original.get("steps", [])
    if len(facts.tasks) != len(source_steps) or any(t.seq != step.get("seq", i + 1) or t.instruction != step.get("instruction", "")
                                                    or t.task_id != step.get("step_key", f"step-{i + 1}")
                                                    for i, (t, step) in enumerate(zip(facts.tasks, source_steps))):
        failures.append("ORIGINAL_STEPS_NOT_PRESERVED")
    source_ingredients = original.get("ingredients", [])
    if original.get("raw_text"):
        if any(item.name not in original["raw_text"] or item.amount_text not in original["raw_text"] for item in facts.ingredients):
            failures.append("ORIGINAL_INGREDIENTS_NOT_PRESERVED")
    elif len(source_ingredients) != len(facts.ingredients) or any(
        (item.key, item.name, item.amount_text) != (raw.get("key"), raw.get("name"), raw.get("amount_text", ""))
        for item, raw in zip(facts.ingredients, source_ingredients)):
        failures.append("ORIGINAL_INGREDIENTS_NOT_PRESERVED")
    proof = {}
    for item in candidate.source_refs:
        if item.value is None or item.origin == "llm_inferred":
            continue
        try:
            prefix = f"/recipes/{source_index}"
            if item.source_path.startswith(prefix + "/"):
                item.source_path = item.source_path[len(prefix):]
            if item.location.startswith(prefix + "/"):
                item.location = item.location[len(prefix):]
            if item.location.split("/")[1] in {"ingredients", "tasks", "required_tools", "appliance_requirements", "base_servings"}:
                item.location = "/planning" + item.location
            source_text = str(pointer(original, item.source_path))
            if not item.quote or item.quote not in source_text:
                raise ValueError()
            value = pointer(candidate.model_dump(), item.location)
            if isinstance(value, dict) and re.fullmatch(r"/planning/ingredients/\d+", item.location):
                # A whole-ingredient citation can establish preserved amount_text,
                # never a different step's numeric setting or an execution flag.
                item.location += "/amount_text"
                value = value["amount_text"]
            if item.origin != "llm_extracted" or not scalar_in_quote(value, item.quote, item.unit):
                raise ValueError()
            proof[item.location] = item
        except (KeyError, IndexError, ValueError, TypeError):
            failures.append("EXTRACTION_QUOTE_MISMATCH")
    if facts.base_servings is not None:
        binding = proof.get("/planning/base_servings")
        original_base = original.get("base_servings")
        if original_base is not None:
            if Decimal(str(original_base)) != facts.base_servings:
                failures.append("BASE_SERVINGS_MISMATCH")
        elif binding is None or not re.search(r"\d+(?:\.\d+)?\s*인분", binding.quote):
            failures.append("BASE_SERVINGS_UNGROUNDED")
    task_ids = {task.task_id for task in facts.tasks}
    ingredient_ids = {item.key for item in facts.ingredients}
    for i, task in enumerate(facts.tasks):
        if any(key not in task_ids for key in task.depends_on):
            failures.append("EXTRACTION_DEPENDENCY_REFERENCE")
        if any(key not in ingredient_ids for key in re.findall(r"\{([^{}]+)\}", task.instruction)):
            failures.append("EXTRACTION_INGREDIENT_REFERENCE")
        if any(key not in {tool.tool_id for tool in facts.required_tools} for key in task.tool_ids):
            failures.append("EXTRACTION_TOOL_REFERENCE")
        if task.duration_sec is not None and f"/planning/tasks/{i}/duration_sec" not in proof:
            failures.append("EXTRACTION_NUMBER_UNGROUNDED")
    for i, item in enumerate(facts.ingredients):
        parsed = parse_quantity(item.amount_text)
        if item.quantity is not None and parsed["quantity"] is not None:
            from ..quantity import convert_unit
            try:
                if convert_unit(parsed["quantity"], parsed["unit"], item.unit or parsed["unit"]) != item.quantity:
                    failures.append("EXTRACTION_NUMBER_UNGROUNDED")
            except ValueError:
                failures.append("EXTRACTION_UNIT_UNGROUNDED")
        if item.quantity is not None and parsed["quantity"] != item.quantity and f"/planning/ingredients/{i}/quantity" not in proof:
            # Exact mass/volume normalization was already independently checked.
            if parsed["quantity"] is None:
                failures.append("EXTRACTION_NUMBER_UNGROUNDED")
    for i, tool in enumerate(facts.required_tools):
        if any(key not in task_ids for key in tool.used_by + tool.cleaning_tasks):
            failures.append("EXTRACTION_TOOL_REFERENCE")
        if not any(ref.location.startswith(f"/planning/required_tools/{i}") for ref in candidate.source_refs):
            # Inferred tools remain candidates in analysis, not executable metadata.
            pass
    for i, req in enumerate(facts.appliance_requirements):
        if any(key not in task_ids for key in req.task_ids):
            failures.append("EXTRACTION_APPLIANCE_REFERENCE")
        if req.cooking_condition:
            for field in ["temperature_c", "duration_sec", "power_w", "heat_level"]:
                if getattr(req.cooking_condition.source_setting, field) is not None:
                    path = f"/planning/appliance_requirements/{i}/cooking_condition/source_setting/{field}"
                    if path not in proof:
                        failures.append("EXTRACTION_NUMBER_UNGROUNDED")
    for i, partial in enumerate(candidate.cooking_settings):
        if partial.task_id not in task_ids:
            failures.append("EXTRACTION_APPLIANCE_REFERENCE")
        for field, value in partial.values.model_dump().items():
            if value is not None and f"/cooking_settings/{i}/values/{field}" not in proof:
                failures.append("EXTRACTION_NUMBER_UNGROUNDED")
    return sorted(set(failures))


def adapt_extraction(candidate, original):
    facts = candidate.planning.model_copy(deep=True)
    facts.preference_rules = {}
    facts.required_safety_tasks = {}
    for ingredient in facts.ingredients:
        kind = parse_quantity(ingredient.amount_text)["kind"]
        ingredient.scale = "qualitative" if kind == "qualitative" else None
        if kind in {"ambiguous", "unknown"}:
            ingredient.quantity = None
    for tool in facts.required_tools:
        tool.cleaning_required, tool.cleaning_tasks = False, []
        tool.used_by = [task.task_id for task in facts.tasks if tool.tool_id in task.tool_ids]
    for i, task in enumerate(facts.tasks):
        task.task_type, task.parallel_safe = "ACTIVE", False
        task.allow_parallel_active, task.allow_with_monitored = False, False
        task.quantity_safe_without_templates, task.quantity_template_complete = False, False
        task.required_resources, task.resource_assignments = {}, {}
        task.recipe_id = candidate.recipe_id
        task.depends_on = [facts.tasks[i - 1].task_id] if i else []
    for requirement in facts.appliance_requirements:
        if requirement.cooking_condition:
            requirement.cooking_condition.verification.verified = False
            requirement.cooking_condition.source.kind = "retrieved"
    return CuratedRecipe(recipe_id=candidate.recipe_id, recipe_version=candidate.recipe_version,
                         source=Source(kind="llm_extracted", recipe_id=candidate.recipe_id, version=candidate.recipe_version),
                         verification={"verified": False, "status": "extracted_unverified"}, planning=facts)


def structure_recipes(originals, runtime, target_servings):
    batch = ask(runtime, "recipe", RECIPE_PROMPT, {"recipes": [public_recipe(raw) for raw in originals]}, RecipeBatch)
    by_id = {item.recipe_id: item for item in batch.recipes}
    if len(by_id) != len(batch.recipes) or set(by_id) != {raw["recipe_id"] for raw in originals}:
        from ..runtime import ExternalFailure
        raise ExternalFailure("EXTRACTION_RECIPE_SET_MISMATCH")
    normalized, analysis = [], []
    for source_index, raw in enumerate(originals):
        candidate = by_id[raw["recipe_id"]]
        failures = validate_extraction(candidate, raw, source_index)
        previews = []
        for ingredient in candidate.planning.ingredients:
            if candidate.planning.base_servings is not None:
                row, trace = scale_ingredient(ingredient, candidate.planning.base_servings, target_servings)
                previews.append({"candidate": row, "trace": trace, "verification": "extracted_unverified", "executable": False})
        analysis.append({"recipe_id": candidate.recipe_id, "verification": "extracted_unverified",
                         "extraction": candidate.model_dump(mode="json"), "validation_codes": failures,
                         "calculation_previews": previews, "missing_fields": candidate.missing_fields})
        if not failures:
            normalized.append(adapt_extraction(candidate, raw))
    return normalized, analysis


def text_recipe(text):
    if not isinstance(text, str) or not text.strip() or len(text) > 16000:
        raise ValueError("recipe text must contain 1..16000 characters")
    parts = re.split(r"(?:^|\n)\s*(?:조리|만드는 방법)\s*[:：]\s*", text, maxsplit=1)
    instructions = [line for line in (parts[1] if len(parts) == 2 else text).splitlines() if line.strip()]
    return {"recipe_id": "developer-text", "version": 1, "title": "개발용 직접 입력", "base_servings": None,
            "raw_text": text, "ingredients": [], "steps": [{"step_key": f"step-{i + 1}", "seq": i + 1,
                                                           "instruction": line} for i, line in enumerate(instructions)],
            "source": {"kind": "user_input", "development_only": True}}

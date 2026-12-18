"""Servings basis and analysis reuse (TASK-3). Code only; no model ever estimates base servings.

Three modes only:
- VERIFIED: the recorded base servings is confirmed by the recipe's own text ("N인분" equal to the value)
  or by a reviewed verification status. A DB number alone is not a source confirmation.
- USER_CONFIRMED: the user entered or confirmed the base servings.
- KEEP_ORIGINAL: no confirmed base; original amounts are kept and never presented as scaled.
"""
from collections import OrderedDict
from copy import deepcopy
from decimal import Decimal
import re

VERIFIED_STATUSES = {"verified", "reviewed", "human_reviewed"}
SERVING_TEXT = re.compile(r"(\d+(?:\.\d+)?)\s*인분")


EXPORT_SERVINGS_TEXT = re.compile(r"\s*([1-9][0-9]*)\s*인분\s*")
# "2~3인분", "4-6인분", "약 4인분", "4인분 이상": a range or an approximation is never one confirmed base.
APPROXIMATE_BEFORE = re.compile(r"(?:[~∼\-–]\s*|약\s*|대략\s*)$")
APPROXIMATE_AFTER = re.compile(r"^\s*(?:[~∼\-–]|이상|이하|내외|정도|가량|분량\s*이상)")


def _texts(original):
    """(origin_kind, text) pairs from the recipe's own record. Kinds tell the user where the quote came from."""
    yield "RECIPE_TITLE", original.get("title") or ""
    yield "RECIPE_TEXT", original.get("raw_text") or ""
    source = original.get("source")
    if isinstance(source, dict):
        for value in source.values():
            if isinstance(value, str):
                yield "SOURCE_METADATA", value
        # PR #153 restore: the original export's servings text ("4인분") is kept verbatim in a nested record,
        # and only for servings taken from the original recipe. Other nested values are never read, and the
        # text must be exactly one "N인분" (the restore script itself rejects ranges and approximations).
        evidence = source.get("servings_evidence")
        if source.get("servings_source") == "원본" and isinstance(evidence, dict):
            text = evidence.get("servings_text")
            if isinstance(text, str) and EXPORT_SERVINGS_TEXT.fullmatch(text):
                yield "SOURCE_EXPORT_SERVINGS_TEXT", text
    for step in original.get("steps", []):
        yield "RECIPE_STEP", step.get("instruction", "")


def source_quote(original, value):
    """(origin_kind, quote) of one exact "N인분" in the recipe's own text equal to the recorded value, else None."""
    if value is None:
        return None
    for kind, text in _texts(original):
        for match in SERVING_TEXT.finditer(text):
            if APPROXIMATE_BEFORE.search(text[:match.start()]) or APPROXIMATE_AFTER.match(text[match.end():]):
                continue
            if Decimal(match[1]) == Decimal(str(value)):
                return kind, text[max(0, match.start() - 15):match.end() + 5]
    return None


def source_evidence(original, value):
    """Quote of "N인분" in the recipe's own text that equals the recorded value, else None."""
    found = source_quote(original, value)
    return found[1] if found else None


def resolve(original, request):
    rid = original["recipe_id"]
    recorded = original.get("base_servings")
    recorded = Decimal(str(recorded)) if recorded is not None else None
    user = request.get("base_servings", {}).get(rid)
    user = Decimal(str(user)) if user is not None else None
    requested = ((request.get("context") or {}).get("servings_basis") or {}).get(rid)
    found = source_quote(original, recorded)
    quote_kind, quote = found if found else (None, None)
    reviewed = original.get("verification") in VERIFIED_STATUSES and recorded is not None
    source = original.get("source") if isinstance(original.get("source"), dict) else {}
    # External recipes: Recognition accepts servings only from a verbatim quote of the retrieved body.
    # R04: a video recipe's servings come only from what the video said or showed ("N인분" with evidence).
    external_quote = (source.get("kind") in {"external_web", "video_description", "shared_video"}
                      and source.get("servings_origin") == "SOURCE" and recorded is not None)
    verified = recorded is not None and (quote is not None or reviewed or external_quote)
    notes = []

    def result(mode, base, origin):
        return {"mode": mode, "base": base, "origin": origin,
                "recorded_candidate": str(recorded) if recorded is not None and mode != "VERIFIED" else None,
                "evidence": ({"kind": "SOURCE_TEXT", "quote": quote, "origin_kind": quote_kind,
                              **({"export_sha256": (source.get("servings_evidence") or {}).get("export_sha256"),
                                  "previous_recipe_id": (source.get("servings_evidence") or {}).get("previous_recipe_id")}
                                 if quote_kind == "SOURCE_EXPORT_SERVINGS_TEXT" else {})} if quote else {"kind": "EXTERNAL_VERBATIM_QUOTE"}
                             if external_quote else {"kind": "VERIFICATION_STATUS", "value": original.get("verification")}) if mode == "VERIFIED" else None,
                "notes": notes}

    if requested == "KEEP_ORIGINAL":
        return result("KEEP_ORIGINAL", None, "user_input")
    if requested == "USER_CONFIRMED" and user is not None:
        return result("USER_CONFIRMED", user, "user_input")
    if verified:
        if user is not None and user != recorded:
            notes.append(("SOURCE_SERVINGS_PRIORITY", "원문으로 확인된 기준 인분을 우선 사용했습니다."))
        return result("VERIFIED", recorded, "verified_recipe")
    if requested == "VERIFIED":
        notes.append(("SERVINGS_NOT_VERIFIABLE", "원문에서 기준 인분을 확인하지 못해 검증 기준으로 쓰지 않았습니다."))
    if user is not None:
        return result("USER_CONFIRMED", user, "user_input")
    return result("KEEP_ORIGINAL", None, "default")


def heat_review(mode, base, target, has_heat, notes_out, notice):
    """Scaled amounts never scale heating time, power or safety criteria. Only advise; never change them."""
    if mode == "KEEP_ORIGINAL" or base is None or not has_heat:
        return None
    factor = Decimal(target) / base
    if factor == 1:
        return {"factor": "1", "time_basis": "SOURCE"}
    if factor > 1:
        notes_out.append(notice("HEAT_REVIEW_SCALED_UP", "heating",
            f"재료가 원문의 {factor.normalize()}배입니다. 가열 시간·화력은 비례해 늘리지 않았습니다. 팬·냄비에 한 겹으로 "
            "담기지 않으면 나눠서 조리하고, 원문의 상태 기준과 안전 확인으로 완료를 판단하세요.", "CONDITIONAL"))
        if factor >= 2:
            notes_out.append(notice("BATCH_SPLIT_SUGGESTED", "heating",
                "분량이 두 배 이상이라 한 번에 넣으면 온도가 떨어지거나 덜 익을 수 있습니다. 용량에 맞게 나눠 조리하세요.",
                "CONDITIONAL"))
    else:
        notes_out.append(notice("HEAT_REVIEW_SCALED_DOWN", "heating",
            f"재료가 원문의 {factor.normalize()}배입니다. 원문 시간보다 먼저 익을 수 있으니 시간보다 상태를 먼저 확인하세요. "
            "안전 기준(중심온도)은 줄이지 않습니다.", "CONDITIONAL"))
    return {"factor": str(factor.normalize()), "time_basis": "SOURCE_BASE_SERVINGS_NOT_SCALED"}


class AnalysisCache:
    """Process-local reuse of a validated (repaired/recovered) proposal. The model input contains only the
    recipe itself, so servings, appliances and preferences never change it. Bounded and copy-on-read."""

    def __init__(self, size=128):
        self.size, self.items = size, OrderedDict()
        self.enabled = True

    def get(self, key):
        if not self.enabled or key not in self.items:
            return None
        self.items.move_to_end(key)
        return deepcopy(self.items[key])

    def put(self, key, value):
        if not self.enabled:
            return
        self.items[key] = deepcopy(value)
        self.items.move_to_end(key)
        while len(self.items) > self.size:
            self.items.popitem(last=False)

    def discard(self, key):
        self.items.pop(key, None)

    def clear(self):
        self.items.clear()


ANALYSIS_CACHE = AnalysisCache()

from .errors import RecognitionPermanentError
from .schemas import IngredientRecognitionOutput, VisionObservation


# A category is not an ingredient the user has: it needs the user's confirmation, never auto-confirmation.
GENERIC_CATEGORIES = frozenset({"채소", "야채", "과일", "유제품", "고기", "육류", "소스", "소스류", "양념", "양념류",
                                "해산물", "음료", "반찬", "식재료", "재료", "가공식품", "냉동식품", "식품", "음식"})
RETAKE_GUIDANCE = {
    "BLUR": "카메라를 고정하고 초점을 맞춘 뒤 다시 촬영해 주세요.",
    "LOW_LIGHT": "조명을 켜거나 밝은 곳에서 다시 촬영해 주세요.",
    "OCCLUDED": "가린 물건을 치우고 재료가 보이게 다시 촬영해 주세요.",
    "TOO_FAR": "재료에 더 가까이 다가가 다시 촬영해 주세요.",
    "GLARE": "빛 반사가 없도록 각도를 바꿔 다시 촬영해 주세요.",
    "UNIDENTIFIABLE": "재료가 잘 보이도록 가까이에서 다시 촬영해 주세요.",
}


def readable_result(observation):
    """Branch from what was observed, not from the model's proposed status.

    Clear photo: SUCCESS. Some ingredients clear despite a quality issue: SUCCESS with the rest left for the
    user to confirm (partial). Quality issue and most of what is visible unreadable: RETAKE.
    """
    confirmed = [x for x in observation.ingredients if x.name not in GENERIC_CATEGORIES]
    uncertain = list(observation.uncertain_ingredients) + [
        {"name": x.name, "reason": "종류만 보이고 재료 이름은 확인되지 않음"} for x in observation.ingredients
        if x.name in GENERIC_CATEGORIES]
    issues = [code for code in observation.quality_issues if code != "NOT_INGREDIENT"]
    if not confirmed or (issues and len(uncertain) > len(confirmed)):
        code = issues[0] if issues else "UNIDENTIFIABLE"
        return IngredientRecognitionOutput(status="RETAKE_REQUIRED", retake={
            "reason_code": code, "reason": "사진 품질 때문에 보이는 재료 대부분을 확인할 수 없습니다.",
            "guidance": RETAKE_GUIDANCE[code]})
    return IngredientRecognitionOutput(status="SUCCESS", ingredients=confirmed, uncertain_ingredients=uncertain, retake=None)


NOT_INGREDIENT_RETAKE = {"reason_code": "NOT_INGREDIENT", "reason": "식재료를 찾지 못했습니다.",
                        "guidance": "요리할 재료를 도마나 접시 위에 올리고 화면 가운데에 맞춰 다시 촬영해 주세요."}
# Codes that describe how the photo was taken. UNIDENTIFIABLE and NOT_INGREDIENT describe what is (not) in it.
PHOTO_QUALITY_CODES = frozenset({"BLUR", "LOW_LIGHT", "OCCLUDED", "TOO_FAR", "GLARE"})


def _invalid():
    raise RecognitionPermanentError("PROVIDER_RESPONSE_INVALID")


def finalize_observation(raw):
    """Turn one Vision observation into the finite ingredient-recognition/v1 state.

    The schema lets the model report NOT_INGREDIENT and UNIDENTIFIABLE both as a quality code and as a
    proposed status, and lets it suggest a retake while still naming the ingredients it saw (Issue #73).
    Those are legitimate combinations and are mapped here; only contradictions (ingredients next to
    "no ingredients", overlapping confirmed/uncertain names, a retake without a reason) stay invalid.
    """
    observation = VisionObservation.model_validate(raw)
    nonfood_signal = "NOT_INGREDIENT" in observation.quality_issues or observation.proposed_status == "NOT_INGREDIENT" or (
        observation.retake is not None and observation.retake.reason_code == "NOT_INGREDIENT")
    photo_issues = [code for code in observation.quality_issues if code in PHOTO_QUALITY_CODES]
    if observation.ingredients:
        # Something was named: "nothing edible here" or "no ingredients" contradicts that.
        if nonfood_signal or not observation.has_ingredients or not observation.analysis_possible:
            _invalid()
        if {x.name.casefold() for x in observation.ingredients} & {x.name.casefold() for x in observation.uncertain_ingredients}:
            _invalid()
        if observation.proposed_status == "SUCCESS" and observation.retake:
            _invalid()
        if observation.proposed_status == "RETAKE_REQUIRED" and not (observation.retake or photo_issues):
            _invalid()
        # SUCCESS, or "some ingredients plus a retake suggestion": Python decides from what was observed.
        return readable_result(observation)
    if observation.has_ingredients and observation.proposed_status == "SUCCESS":
        _invalid()  # claims success with nothing named
    if nonfood_signal and not observation.uncertain_ingredients:
        # A non-food photo is not a photo-quality problem, unless the model also could not read the photo.
        if photo_issues and not observation.analysis_possible:
            code = photo_issues[0]
            return IngredientRecognitionOutput(status="RETAKE_REQUIRED", retake={
                "reason_code": code, "reason": "사진 품질 때문에 재료가 있는지 확인할 수 없습니다.",
                "guidance": RETAKE_GUIDANCE[code]})
        return IngredientRecognitionOutput(status="NOT_INGREDIENT", retake=NOT_INGREDIENT_RETAKE)
    if nonfood_signal:
        _invalid()  # "no food" next to candidate ingredients
    if observation.analysis_possible and not observation.has_ingredients and not observation.quality_issues:
        if observation.proposed_status != "NOT_INGREDIENT" or observation.uncertain_ingredients:
            _invalid()
        return IngredientRecognitionOutput(status="NOT_INGREDIENT", retake=NOT_INGREDIENT_RETAKE)
    if observation.proposed_status != "RETAKE_REQUIRED" or not observation.retake:
        _invalid()
    code = observation.retake.reason_code
    if code not in observation.quality_issues and code != "UNIDENTIFIABLE":
        _invalid()
    return IngredientRecognitionOutput(status="RETAKE_REQUIRED", retake=observation.retake)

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


def finalize_observation(raw):
    observation = VisionObservation.model_validate(raw)
    if 'NOT_INGREDIENT' in observation.quality_issues:
        raise RecognitionPermanentError('PROVIDER_RESPONSE_INVALID')
    # The model proposes; Python checks consistency and fixes the finite state.
    if observation.ingredients:
        if not observation.has_ingredients or not observation.analysis_possible or observation.proposed_status != "SUCCESS" or observation.retake:
            raise RecognitionPermanentError("PROVIDER_RESPONSE_INVALID")
        if {x.name.casefold() for x in observation.ingredients} & {x.name.casefold() for x in observation.uncertain_ingredients}:
            raise RecognitionPermanentError("PROVIDER_RESPONSE_INVALID")
        return readable_result(observation)
    elif observation.analysis_possible and not observation.has_ingredients and not observation.quality_issues:
        if observation.proposed_status != "NOT_INGREDIENT" or observation.uncertain_ingredients or (observation.retake and observation.retake.reason_code != 'NOT_INGREDIENT'):
            raise RecognitionPermanentError("PROVIDER_RESPONSE_INVALID")
        status = "NOT_INGREDIENT"
        retake = {"reason_code": "NOT_INGREDIENT", "reason": "식재료를 찾지 못했습니다.",
                  "guidance": "식재료가 잘 보이도록 다시 촬영해 주세요."}
    else:
        if observation.proposed_status != "RETAKE_REQUIRED" or not observation.retake:
            raise RecognitionPermanentError("PROVIDER_RESPONSE_INVALID")
        if observation.retake.reason_code == "NOT_INGREDIENT" or (
            observation.retake.reason_code not in observation.quality_issues and observation.retake.reason_code != "UNIDENTIFIABLE"
        ):
            raise RecognitionPermanentError("PROVIDER_RESPONSE_INVALID")
        status, retake = "RETAKE_REQUIRED", observation.retake
    return IngredientRecognitionOutput(status=status, ingredients=observation.ingredients if status == "SUCCESS" else [],
        uncertain_ingredients=observation.uncertain_ingredients if status == "SUCCESS" else [], retake=retake)

from .errors import RecognitionPermanentError
from .schemas import IngredientRecognitionOutput, VisionObservation


def finalize_observation(raw):
    observation = VisionObservation.model_validate(raw)
    if 'NOT_INGREDIENT' in observation.quality_issues:
        raise RecognitionPermanentError('PROVIDER_RESPONSE_INVALID')
    # The model proposes; Python checks consistency and fixes the finite state.
    if observation.ingredients:
        if not observation.has_ingredients or not observation.analysis_possible or observation.proposed_status != "SUCCESS" or observation.retake:
            raise RecognitionPermanentError("PROVIDER_RESPONSE_INVALID")
        status, retake = "SUCCESS", None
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

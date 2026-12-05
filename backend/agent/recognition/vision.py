"""PR1 supports explicit development Mock only; no production fallback."""
from copy import deepcopy
import os

from .errors import RecognitionPermanentError, RecognitionTemporaryError


def ensure_mock_allowed():
    if os.getenv("APP_ENV", "local") not in {"local", "development", "dev", "test"}:
        raise RecognitionPermanentError("MOCK_NOT_ALLOWED")


class MockVisionProvider:
    provider = "mock"
    model = "deterministic-contract-v1"

    def __init__(self, scenario="success"):
        ensure_mock_allowed()
        self.scenario = scenario

    def analyze(self, image, *, timeout=30):
        ensure_mock_allowed()
        if self.scenario == "temporary_error":
            raise RecognitionTemporaryError("PROVIDER_TEMPORARY")
        if self.scenario == "permanent_error":
            raise RecognitionPermanentError("PROVIDER_AUTHENTICATION")
        if self.scenario == "success":
            return {"status": "SUCCESS", "ingredients": [{"name": x} for x in ["감자", "양파", "당근"]],
                    "uncertain_ingredients": [{"name": "대파", "reason": "일부가 가려져 확실하지 않습니다."}], "retake": None}
        if self.scenario in {"retake_blur", "not_ingredient"}:
            nonfood = self.scenario == "not_ingredient"
            return {"status": "NOT_INGREDIENT" if nonfood else "RETAKE_REQUIRED", "ingredients": [],
                    "uncertain_ingredients": [], "retake": {
                        "reason_code": "NOT_INGREDIENT" if nonfood else "BLUR",
                        "reason": "식재료를 찾지 못했습니다." if nonfood else "사진이 흐려 식재료를 구분하기 어렵습니다.",
                        "guidance": "식재료 전체가 보이도록 초점을 맞추고 다시 촬영해 주세요."}}
        raise RecognitionPermanentError("CONFIGURATION_ERROR")


def configured_provider():
    name = os.getenv("RECOGNITION_VISION_PROVIDER", "").strip().lower()
    if name == "mock":
        return MockVisionProvider(os.getenv("RECOGNITION_MOCK_SCENARIO", "success"))
    if not name:
        raise RecognitionPermanentError("CONFIGURATION_ERROR")
    raise RecognitionPermanentError("PROVIDER_NOT_IMPLEMENTED")

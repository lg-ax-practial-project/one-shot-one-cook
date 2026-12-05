"""Safe machine codes; never retain provider exceptions, paths or credentials."""

MESSAGES = {
    "INVALID_INPUT": "입력 형식과 이미지 참조를 확인해 주세요.",
    "IMAGE_REF_INVALID": "허용된 이미지 참조가 아닙니다. 사진을 다시 업로드해 주세요.",
    "IMAGE_UNAVAILABLE": "사진을 읽을 수 없습니다. 사진을 다시 업로드해 주세요.",
    "IMAGE_TOO_LARGE": "파일 크기 제한을 초과했습니다. 더 작은 사진을 보내 주세요.",
    "IMAGE_PIXELS_EXCEEDED": "해상도 제한을 초과했습니다. 사진 크기를 줄여 주세요.",
    "IMAGE_UNSUPPORTED": "JPEG, PNG 또는 WebP 사진을 보내 주세요. HEIC는 지원하지 않습니다.",
    "IMAGE_CORRUPT": "손상된 사진입니다. 다른 사진을 업로드해 주세요.",
    "CONFIGURATION_ERROR": "사진 분석 연결 설정을 확인해 주세요.",
    "PROVIDER_NOT_IMPLEMENTED": "선택한 사진 분석 Provider는 아직 지원하지 않습니다.",
    "MOCK_NOT_ALLOWED": "현재 실행 환경에서는 Mock을 사용할 수 없습니다.",
    "PROVIDER_TIMEOUT": "사진 분석 시간이 초과되었습니다. 잠시 후 다시 시도해 주세요.",
    "PROVIDER_TEMPORARY": "분석 서비스에 일시적인 문제가 있습니다. 잠시 후 다시 시도해 주세요.",
    "PROVIDER_RATE_LIMIT": "일시적으로 분석 요청이 많습니다. 잠시 후 다시 시도해 주세요.",
    "PROVIDER_QUOTA_EXHAUSTED": "분석 서비스 사용 한도를 확인해 주세요.",
    "PROVIDER_AUTHENTICATION": "분석 서비스 인증 설정을 확인해 주세요.",
    "PROVIDER_MODEL_INVALID": "사진 분석 모델 설정을 확인해 주세요.",
    "PROVIDER_RESPONSE_INVALID": "분석 서비스 응답을 확인할 수 없습니다. 사진 품질 오류가 아닙니다.",
    "CALL_BUDGET_EXHAUSTED": "이번 요청의 분석 호출 한도를 초과했습니다.",
    "CATALOG_UNAVAILABLE": "메뉴 저장소를 조회할 수 없습니다. 잠시 후 다시 시도해 주세요.",
    "EMBEDDING_UNAVAILABLE": "메뉴 검색 연결 설정 또는 응답을 확인해 주세요.",
    "EMBEDDING_INCOMPATIBLE": "저장된 검색 모델과 차원 설정을 확인해 주세요.",
    "RECIPE_VERSION_CHANGED": "선택한 레시피가 변경되었습니다. 메뉴를 다시 선택해 주세요.",
}


class RecognitionPermanentError(RuntimeError):
    retryable = False

    def __init__(self, code):
        self.code = code if code in MESSAGES else "CONFIGURATION_ERROR"
        self.message = MESSAGES[self.code]
        super().__init__(self.code)

    def as_dict(self):
        return {"code": self.code, "message": self.message, "retryable": self.retryable}


class RecognitionTemporaryError(RecognitionPermanentError, ConnectionError):
    """Compatible with the existing Worker's ConnectionError retry boundary."""
    retryable = True

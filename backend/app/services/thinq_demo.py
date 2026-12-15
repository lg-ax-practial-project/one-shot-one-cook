"""Shared-PAT demo lookup for opted-in sign-in and local manual verification."""
import base64
from datetime import UTC, datetime
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import requests

from app.core import config
from app.repositories.db import Failure, demand, put, transaction
from app.services.demo_appliances import MODELS, prepare_in_connection

URL = "https://api-kic.lgthinq.com/devices"
TRANSIENT = {429, 500, 502, 503, 504}


def enabled(*, for_login=False):
    if for_login:
        demand(config.ENV in {"local", "development", "dev", "test"} and config.THINQ_LOGIN_SYNC_ENABLED
               and config.RECORDS_BACKEND == "postgresql",
               "THINQ_LOGIN_SYNC_DISABLED", "ThinQ 시연 로그인 조회 설정을 확인해 주세요.", 503)
        if config.ENV == "local":
            local_database()
    else:
        local_enabled()
    credentials_ready()


def local_enabled():
    demand(config.ENV == "local" and config.LOCAL_THINQ_DEMO_ENABLED,
           "THINQ_DEMO_DISABLED", "로컬 시연 조회가 꺼져 있어요.", 404)
    local_database()


def local_database():
    host = urlsplit(config.DATABASE_URL.replace("postgresql+psycopg://", "postgresql://", 1)).hostname
    demand(config.RECORDS_BACKEND == "postgresql" and host in {"localhost", "127.0.0.1", "host.docker.internal"},
           "THINQ_LOCAL_DATABASE_REQUIRED", "로컬 PostgreSQL에서만 시험할 수 있어요.", 503)


def credentials_ready():
    demand(config.THINQ_PAT and config.THINQ_API_KEY and config.THINQ_CLIENT_ID,
           "THINQ_CONFIGURATION_REQUIRED", "ThinQ 로컬 설정을 확인해 주세요.", 503)
    try:
        UUID(config.THINQ_CLIENT_ID)
    except ValueError:
        raise Failure(503, "THINQ_CONFIGURATION_REQUIRED", "ThinQ client ID 형식을 확인해 주세요.") from None


def real_devices():
    """Only device listing; no control calls or automatic retries."""
    try:
        response = requests.get(URL, headers={
            "Authorization": "Bearer " + config.THINQ_PAT,
            "x-api-key": config.THINQ_API_KEY, "x-country": "KR",
            "x-client-id": config.THINQ_CLIENT_ID, "x-service-phase": "OP",
            "x-message-id": base64.urlsafe_b64encode(uuid4().bytes).decode().rstrip("="),
        }, timeout=(3, 5), allow_redirects=False)
    except requests.exceptions.SSLError:
        raise Failure(503, "THINQ_TLS_ERROR", "ThinQ 보안 연결을 확인해 주세요.") from None
    except (requests.Timeout, requests.ConnectionError):
        return None, {"outcome": "unavailable", "reason": "network_unavailable"}
    if response.status_code in TRANSIENT:
        return None, {"outcome": "unavailable", "reason": "temporary_http_error", "http_status": response.status_code}
    if response.status_code in {401, 403}:
        raise Failure(503, "THINQ_AUTH_FAILED", "ThinQ PAT의 만료와 조회 권한을 확인해 주세요.")
    demand(response.status_code == 200, "THINQ_REQUEST_FAILED", "ThinQ 조회 요청을 확인해 주세요.", 503)
    try:
        body = response.json()
    except ValueError:
        raise Failure(503, "THINQ_INVALID_RESPONSE", "ThinQ 응답 형식을 확인해 주세요.") from None
    demand(isinstance(body, dict) and isinstance(body.get("response"), list) and not body.get("error"),
           "THINQ_INVALID_RESPONSE", "ThinQ 응답 형식을 확인해 주세요.", 503)
    return body, {"outcome": "success", "http_status": 200, "device_count": len(body["response"])}


def mock_devices():
    # Same list envelope; IDs are explicitly synthetic and never stored as ThinQ IDs.
    return {"messageId": str(uuid4()), "timestamp": datetime.now(UTC).isoformat(), "response": [
        {"deviceId": "mock-" + model, "deviceInfo": {
            "deviceType": "DEVICE_COOKTOP" if kind == "induction" else "DEVICE_OVEN",
            "modelName": model, "alias": "시연용 인덕션" if kind == "induction" else "시연용 광파오븐",
        }} for model, kind in MODELS.items()
    ]}


def lookup(*, for_login=False):
    enabled(for_login=for_login)
    real, observed = real_devices()
    demand(real is None or not real["response"], "SHARED_PAT_HAS_REAL_DEVICES",
           "공용 시연 PAT에서 실제 기기가 조회돼 등록을 중단했어요.", 409)
    reason = "empty_device_list" if real is not None else observed["reason"]
    mock = mock_devices()
    demand({item["deviceInfo"]["modelName"] for item in mock["response"]} == set(MODELS),
           "DEMO_MODELS_INVALID", "시연 모델 구성을 확인해 주세요.", 503)
    return {"status": "ready", "source": "mock", "fallback_reason": reason,
            "physical_connection": False, "real_query": observed,
            "model_codes": list(MODELS), "checked_at": datetime.now(UTC).isoformat()}


def sync(owner):
    status = lookup()  # Never hold a DB writer lock during external I/O.
    with transaction(owner=owner) as db:
        prepared = prepare_in_connection(db, owner, apply=True)
        put(db, "demo_appliance_setup", owner, "current", status)
    return {"source": "mock", "fallback_reason": status["fallback_reason"], "physical_connection": False,
            "real_query": status["real_query"], "created": prepared["created"], "thinq_response": mock_devices()}

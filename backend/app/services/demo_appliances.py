"""Explicit, owner-scoped mock appliance provisioning for verified demo members."""
import hashlib
import re
from uuid import NAMESPACE_URL, uuid5

import psycopg

from app.core import config
from app.repositories.db import Failure, demand, find, put

MODELS = {"BEF3WBQT": "induction", "MLJ39KR": "oven"}


def email_key(email):
    """Exact Gmail address matching, without provider-specific alias merging."""
    normalized = email.strip().lower() if isinstance(email, str) else ""
    demand(re.fullmatch(r"[a-z0-9._%+-]+@gmail\.com", normalized),
           "INVALID_DEMO_EMAIL", "구글 계정 이메일을 확인해 주세요.", 422)
    return hashlib.sha256(normalized.encode()).hexdigest()


def provision_for_google(db, owner, claims):
    if claims.get("email_verified") is not True:
        return
    try:
        key = email_key(claims.get("email"))
    except Failure:
        return
    allowed = find(db, "demo_team_email", "_auth", key)
    if not allowed or allowed.get("enabled") is not True:
        return
    provision_allowed(db, owner)


def provision_for_kakao(db, owner, subject):
    mode = find(db, "demo_settings", "_auth", "kakao_all")
    if config.ENV in {"local", "test", "development", "dev"} and mode and mode.get("enabled") is True:
        provision_allowed(db, owner)
        return
    key = hashlib.sha256(str(subject).encode()).hexdigest()
    allowed = find(db, "demo_team_kakao", "_auth", key)
    if allowed and allowed.get("enabled") is True:
        provision_allowed(db, owner)


def provision_allowed(db, owner):
    status = {"status": "unavailable", "code": "DEMO_STORAGE_REQUIRED"}
    if config.RECORDS_BACKEND == "postgresql":
        try:
            # Keep sign-in working if catalog preparation fails; no partial appliance writes.
            with db.transaction():
                prepare_in_connection(db, owner, apply=True)
            status = {"status": "ready"}
        except Failure as error:
            status = {"status": "unavailable", "code": error.code}
        except psycopg.Error:
            status = {"status": "unavailable", "code": "DEMO_STORAGE_UNAVAILABLE"}
    put(db, "demo_appliance_setup", owner, "current", status)


def validate_target(owner):
    demand(isinstance(owner, str) and re.fullmatch(r"user_[a-f0-9]{32}", owner),
           "INVALID_DEMO_TARGET", "확인된 소셜 회원을 지정해 주세요.", 422)


def prepare_in_connection(db, owner, *, apply=False):
    validate_target(owner)
    db.execute("SET LOCAL lock_timeout = '5s'")
    db.execute("SET LOCAL statement_timeout = '15s'")
    user = db.execute(
        "SELECT user_id FROM oneshot.users WHERE user_id = %s" + (" FOR UPDATE" if apply else ""),
        (owner,),
    ).fetchone()
    account = db.execute(
        "SELECT 1 FROM oneshot.social_accounts WHERE provider IN ('google','kakao') AND user_id=%s", (owner,),
    ).fetchone()
    demand(user and account, "INVALID_DEMO_TARGET", "확인된 소셜 회원을 지정해 주세요.", 422)
    pending = []
    for model, category in MODELS.items():
        spec = db.execute(
            "SELECT appliance_type FROM oneshot.appliance_specs WHERE model_code=%s", (model,),
        ).fetchone()
        demand(spec and spec["appliance_type"] == category,
               "UNSUPPORTED_MODEL", "시연 모델 사양을 확인해 주세요.", 422)
        identifier = "app_demo_" + uuid5(NAMESPACE_URL, f"oneshotcook:{owner}:{model}").hex
        existing = db.execute(
            """SELECT appliance_id, registered_via, connection, thinq_device_id, removed_at
               FROM oneshot.user_appliances WHERE user_id=%s AND (model_code=%s OR appliance_id=%s)""",
            (owner, model, identifier),
        ).fetchall()
        demand(not existing or (
            len(existing) == 1 and existing[0]["appliance_id"] == identifier
            and existing[0]["registered_via"] == "mock"
            and existing[0]["connection"] == "not_connected"
            and existing[0]["thinq_device_id"] is None and existing[0]["removed_at"] is None
        ), "DEMO_MODEL_CONFLICT", "기존 가전은 덮어쓰지 않아요. 등록 상태를 확인해 주세요.")
        pending.append((model, category, identifier, bool(existing)))
    # Validate both models before inserting either; the connection commits them together.
    if apply:
        for model, category, identifier, exists in pending:
            if not exists:
                db.execute(
                    """INSERT INTO oneshot.user_appliances
                       (appliance_id,user_id,model_code,nickname,registered_via,connection)
                       VALUES (%s,%s,%s,%s,'mock','not_connected')""",
                    (identifier, owner, model, "시연용 인덕션" if category == "induction" else "시연용 광파오븐"),
                )
    return {"applied": apply, "created": sum(not row[3] for row in pending) if apply else 0,
            "items": [{"model_code": row[0], "already_registered": row[3], "is_demo": True}
                      for row in pending]}

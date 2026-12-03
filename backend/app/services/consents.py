from app.repositories.db import demand, find, now, put


def get(db, owner):
    return find(db, "consent", owner, "current")


def record(db, owner, body):
    demand(
        body.items.privacy or not (body.items.history_storage or body.items.test_photo_storage),
        "CONSENT_INCOMPLETE",
        "개인정보 처리 동의를 먼저 확인해 주세요.",
        422,
    )
    saved = {**body.model_dump(), "agreed_at": now()}
    put(db, "consent", owner, "current", saved)
    return saved


def require(db, owner, item="privacy"):
    saved = get(db, owner)
    demand(
        saved and saved["items"]["privacy"] and saved["items"][item],
        "CONSENT_REQUIRED",
        "이 기능에 필요한 동의를 먼저 확인해 주세요.",
        403,
    )

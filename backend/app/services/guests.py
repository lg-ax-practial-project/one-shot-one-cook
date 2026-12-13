import hashlib
import secrets
import time

from app.core import config
from app.repositories.db import demand, ensure_owner, query, transaction, uid


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def issue():
    demand(config.GUEST_DAILY_LIMIT > 0, "GUEST_DISABLED", "체험 접수가 닫혀 있어요.", 403)
    token = "guest_" + secrets.token_urlsafe(32)
    with transaction() as db:
        now = int(time.time())
        # Keep expired tokens until they no longer count towards the 24-hour cap.
        query(db, "DELETE FROM guest_tokens WHERE issued <= ?", (now - 86400,))
        count = db.execute("SELECT COUNT(*) AS total FROM guest_tokens").fetchone()["total"]
        demand(count < config.GUEST_DAILY_LIMIT, "RATE_LIMITED", "오늘 체험 인원이 찼어요.", 429)
        owner = uid("guest")
        ensure_owner(db, owner)
        query(
            db,
            "INSERT INTO guest_tokens(digest, owner, issued, expires) VALUES (?, ?, ?, ?)",
            (digest(token), owner, now, now + config.GUEST_TTL_SECONDS),
        )
    return {"access_token": token, "token_type": "Bearer", "expires_in": config.GUEST_TTL_SECONDS}


def resolve(token):
    if not config.GUEST_DAILY_LIMIT or not token.startswith("guest_"):
        return None
    with transaction(False) as db:
        row = query(
            db,
            "SELECT owner FROM guest_tokens WHERE digest=? AND expires>?",
            (digest(token), int(time.time())),
        ).fetchone()
    return row["owner"] if row else None

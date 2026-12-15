"""Verify Google identity, map provider subjects to members, and issue app JWTs."""
import hashlib
import secrets
import time

import jwt
from google.auth.exceptions import GoogleAuthError, TransportError
from google.auth.transport.requests import Request
from google.oauth2.id_token import verify_oauth2_token

from app.core import config
from app.services import demo_appliances
from app.repositories.db import Failure, demand, ensure_owner, find, put, query, transaction, uid

ISSUER = "oneshotcook"
AUDIENCE = "oneshotcook-app"
LIFETIME = 86400


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def enabled():
    demand(config.GOOGLE_CLIENT_ID and len(config.APP_JWT_SECRET.encode()) >= 32,
           "LOGIN_DISABLED", "구글 로그인 준비 중이에요.", 503)


def challenge():
    enabled()
    nonce = secrets.token_urlsafe(32)
    with transaction() as db:
        query(db, "DELETE FROM records WHERE kind IN ('google_nonce','member_session') AND CAST(data ->> 'expires' AS BIGINT) <= ?",
              (int(time.time()),))
        put(db, "google_nonce", "_auth", digest(nonce), {"expires": int(time.time()) + 300})
    return {"client_id": config.GOOGLE_CLIENT_ID, "nonce": nonce}


def login(credential, nonce):
    enabled()
    with transaction(False) as db:
        pending = find(db, "google_nonce", "_auth", digest(nonce))
    demand(pending and pending["expires"] > int(time.time()),
           "GOOGLE_AUTH_FAILED", "구글 인증을 다시 진행해 주세요.", 401)

    def request(*args, **kwargs):
        kwargs["timeout"] = 5
        return Request()(*args, **kwargs)

    try:
        claims = verify_oauth2_token(credential, request, config.GOOGLE_CLIENT_ID)
    except TransportError:
        raise Failure(503, "GOOGLE_UNAVAILABLE", "구글 인증 연결을 다시 시도해 주세요.") from None
    except (ValueError, GoogleAuthError):
        raise Failure(401, "GOOGLE_AUTH_FAILED", "구글 인증을 다시 진행해 주세요.") from None
    subject = claims.get("sub")
    demand(claims.get("nonce") == nonce and isinstance(subject, str) and 0 < len(subject) <= 255,
           "GOOGLE_AUTH_FAILED", "구글 인증을 다시 진행해 주세요.", 401)
    lookup = demo_appliances.lookup_for_login("google", claims)
    now = int(time.time())
    with transaction() as db:
        # The global runtime writer lock also serializes concurrent first sign-ins.
        saved = find(db, "google_nonce", "_auth", digest(nonce))
        demand(saved and saved["expires"] > now,
               "GOOGLE_AUTH_FAILED", "구글 인증을 다시 진행해 주세요.", 401)
        query(db, "DELETE FROM records WHERE kind=? AND owner=? AND id=?",
              ("google_nonce", "_auth", digest(nonce)))
        account = query(db, "SELECT user_id FROM social_accounts WHERE provider=? AND provider_subject=?",
                        ("google", subject)).fetchone()
        if account:
            owner = account["user_id"]
        else:
            owner = uid("user")
            if config.RECORDS_BACKEND == "postgresql":
                ensure_owner(db, owner)
            else:
                query(db, "INSERT INTO users(user_id) VALUES (?)", (owner,))
            query(db, "INSERT INTO social_accounts(provider,provider_subject,user_id) VALUES (?,?,?)",
                  ("google", subject, owner))
        # Verified email is used transiently for the private demo roster, never persisted.
        demo_appliances.provision_for_google(db, owner, claims, lookup)
        # Persist only the provider subject, never ID tokens, email, or profile photos.
        token_id = secrets.token_urlsafe(32)
        put(db, "member_session", owner, digest(token_id), {"expires": now + LIFETIME})
    token = jwt.encode({"sub": owner, "iss": ISSUER, "aud": AUDIENCE,
                        "iat": now, "exp": now + LIFETIME, "jti": token_id},
                       config.APP_JWT_SECRET, algorithm="HS256")
    return {"access_token": token, "token_type": "Bearer", "expires_in": LIFETIME}


def _member_claims(token):
    if not token.startswith("eyJ") or len(config.APP_JWT_SECRET.encode()) < 32:
        return None
    try:
        claims = jwt.decode(token, config.APP_JWT_SECRET, algorithms=["HS256"],
                            issuer=ISSUER, audience=AUDIENCE,
                            options={"require": ["sub", "iss", "aud", "iat", "exp", "jti"]})
    except jwt.InvalidTokenError:
        return None
    if not isinstance(claims["jti"], str):
        return None
    return claims


def revoke(token):
    claims = _member_claims(token)
    if claims is None:
        return False
    with transaction() as db:
        query(
            db, "DELETE FROM records WHERE kind=? AND owner=? AND id=?",
            ("member_session", claims["sub"], digest(claims["jti"])),
        )
    return True


def resolve(token):
    claims = _member_claims(token)
    if claims is None:
        return None
    with transaction(False) as db:
        saved = find(db, "member_session", claims["sub"], digest(claims["jti"]))
    return claims["sub"] if saved and saved["expires"] > int(time.time()) else None

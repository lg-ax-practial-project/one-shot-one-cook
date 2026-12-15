"""Server-side Kakao code exchange and one-time browser-bound app login."""
import secrets
import time
from urllib.parse import urlencode, urlsplit

import jwt
import requests

from app.core import config
from app.services import demo_appliances
from app.repositories.db import Failure, demand, ensure_owner, find, put, query, transaction, uid
from app.services.google_login import AUDIENCE, ISSUER, LIFETIME, digest


def begin(*, request_nickname=True):
    demand(config.KAKAO_REST_API_KEY and config.KAKAO_CLIENT_SECRET
           and len(config.APP_JWT_SECRET.encode()) >= 32 and config.KAKAO_REDIRECT_URI,
           "LOGIN_DISABLED", "카카오 로그인 준비 중이에요.", 503)
    state = secrets.token_urlsafe(32)
    with transaction() as db:
        put(db, "kakao_state", "_auth", digest(state), {"expires": int(time.time()) + 300, "nickname_requested": request_nickname})
    return state, "https://kauth.kakao.com/oauth/authorize?" + urlencode({
        "client_id": config.KAKAO_REST_API_KEY, "redirect_uri": config.KAKAO_REDIRECT_URI,
        "response_type": "code", "state": state,
        **({"scope": "profile_nickname"} if request_nickname else {}),
    })


def complete(code, state, cookie, *, include_profile=False):
    demand(isinstance(state, str) and len(state) <= 128 and cookie
           and secrets.compare_digest(state, cookie) and code and len(code) <= 2048,
           "KAKAO_AUTH_FAILED", "카카오 인증을 다시 진행해 주세요.", 401)
    now = int(time.time())
    with transaction() as db:
        saved = find(db, "kakao_state", "_auth", digest(state))
        demand(saved and saved["expires"] > now,
               "KAKAO_AUTH_FAILED", "카카오 인증을 다시 진행해 주세요.", 401)
        query(db, "DELETE FROM records WHERE kind=? AND owner=? AND id=?",
              ("kakao_state", "_auth", digest(state)))
    try:
        response = requests.post("https://kauth.kakao.com/oauth/token", data={
            "grant_type": "authorization_code", "client_id": config.KAKAO_REST_API_KEY,
            "client_secret": config.KAKAO_CLIENT_SECRET, "redirect_uri": config.KAKAO_REDIRECT_URI,
            "code": code,
        }, timeout=5)
        response.raise_for_status()
        access = response.json()["access_token"]
        response = requests.get("https://kapi.kakao.com/v2/user/me",
                                headers={"Authorization": "Bearer " + access}, timeout=5)
        response.raise_for_status()
        user_info = response.json()
        subject = user_info["id"]
        demand(type(subject) is int and subject > 0,
               "KAKAO_AUTH_FAILED", "카카오 인증을 다시 진행해 주세요.", 401)
    except (requests.RequestException, ValueError, KeyError, TypeError):
        raise Failure(503, "KAKAO_UNAVAILABLE", "카카오 인증을 다시 시도해 주세요.") from None
    lookup = demo_appliances.lookup_for_login("kakao", subject)
    with transaction() as db:
        account = query(db, "SELECT user_id FROM social_accounts WHERE provider=? AND provider_subject=?",
                        ("kakao", str(subject))).fetchone()
        if account:
            owner = account["user_id"]
        else:
            owner = uid("user")
            if config.RECORDS_BACKEND == "postgresql":
                ensure_owner(db, owner)
            else:
                query(db, "INSERT INTO users(user_id) VALUES (?)", (owner,))
            query(db, "INSERT INTO social_accounts(provider,provider_subject,user_id) VALUES (?,?,?)",
                  ("kakao", str(subject), owner))
        demo_appliances.provision_for_kakao(db, owner, subject, lookup)
        token_id = secrets.token_urlsafe(32)
        put(db, "member_session", owner, digest(token_id), {"expires": now + LIFETIME})
    token = jwt.encode({"sub": owner, "iss": ISSUER, "aud": AUDIENCE, "iat": now,
                       "exp": now + LIFETIME, "jti": token_id}, config.APP_JWT_SECRET, algorithm="HS256")
    if not include_profile:
        return token
    result = {"token": token}
    account = user_info.get("kakao_account")
    if isinstance(account, dict) and account.get("profile_nickname_needs_agreement") is not True:
        profile = account.get("profile")
        name = profile.get("nickname") if isinstance(profile, dict) else None
        if isinstance(name, str) and name.strip():
            result["display_name"] = name.strip()
    return result


def origin():
    parsed = urlsplit(config.KAKAO_REDIRECT_URI)
    return parsed.scheme + "://" + parsed.netloc


def decline_nickname(state, cookie):
    if not state or not cookie or not secrets.compare_digest(state, cookie):
        return False
    with transaction() as db:
        saved = find(db, "kakao_state", "_auth", digest(state))
        if not saved or saved["expires"] <= int(time.time()) or not saved.get("nickname_requested"):
            return False
        query(db, "DELETE FROM records WHERE kind=? AND owner=? AND id=?", ("kakao_state", "_auth", digest(state)))
    return True

"""Google server-side code flow for a single-click popup login."""
import base64
import hashlib
import secrets
import time
from urllib.parse import urlencode, urlsplit

import jwt
import requests

from app.core import config
from app.repositories.db import Failure, demand, find, put, transaction
from app.services import google_login


def origin():
    parsed = urlsplit(config.GOOGLE_REDIRECT_URI)
    return parsed.scheme + "://" + parsed.netloc


def begin():
    google_login.enabled()
    demand(config.GOOGLE_CLIENT_SECRET and config.GOOGLE_REDIRECT_URI,
           "LOGIN_DISABLED", "구글 로그인 설정을 확인해 주세요.", 503)
    settings = google_login.challenge()
    state = settings["nonce"]
    verifier = secrets.token_urlsafe(48)
    with transaction() as db:
        put(db, "google_nonce", "_auth", google_login.digest(state),
            {"expires": int(time.time()) + 300, "verifier": verifier})
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    return state, "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode({
        "client_id": config.GOOGLE_CLIENT_ID, "redirect_uri": config.GOOGLE_REDIRECT_URI,
        "response_type": "code", "scope": "openid email profile", "state": state,
        "nonce": state, "prompt": "select_account", "code_challenge": challenge,
        "code_challenge_method": "S256",
    })


def complete(code, state, cookie):
    demand(state and len(state) <= 128 and cookie and secrets.compare_digest(state, cookie)
           and code and len(code) <= 4096,
           "GOOGLE_AUTH_FAILED", "구글 인증을 다시 진행해 주세요.", 401)
    with transaction(False) as db:
        pending = find(db, "google_nonce", "_auth", google_login.digest(state))
    demand(pending and pending["expires"] > int(time.time()) and pending.get("verifier"),
           "GOOGLE_AUTH_FAILED", "구글 인증을 다시 진행해 주세요.", 401)
    try:
        response = requests.post("https://oauth2.googleapis.com/token", data={
            "grant_type": "authorization_code", "client_id": config.GOOGLE_CLIENT_ID,
            "client_secret": config.GOOGLE_CLIENT_SECRET, "redirect_uri": config.GOOGLE_REDIRECT_URI,
            "code": code, "code_verifier": pending["verifier"],
        }, timeout=5)
        response.raise_for_status()
        credential = response.json()["id_token"]
    except (requests.RequestException, ValueError, KeyError, TypeError):
        raise Failure(503, "GOOGLE_UNAVAILABLE", "구글 인증을 다시 시도해 주세요.") from None
    result = google_login.login(credential, state)
    # The existing login service verified this token's signature, audience, expiry and nonce.
    claims = jwt.decode(credential, options={"verify_signature": False})
    profile = {"token": result["access_token"]}
    name = claims.get("name")
    if isinstance(name, str) and name.strip():
        profile["display_name"] = name.strip()[:80]
    return profile

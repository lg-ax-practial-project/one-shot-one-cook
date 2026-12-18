"""Hand a browser login result back to the Android app.

Google and Kakao refuse to sign in inside an app WebView, so the APK opens the
existing web login (`/v1/auth/{provider}/start`) in the phone's browser with a
random handoff id. The callback stores the member token under that id, and the
app collects it once with `POST /v1/auth/app-login`. The redirect URIs already
registered for the web stay the same.
"""
import re
import time

from app.repositories.db import find, put, query, transaction
from app.services.google_login import digest

HANDOFF = re.compile(r"[A-Za-z0-9_-]{32,128}")
TTL = 300


def valid(handoff):
    return isinstance(handoff, str) and HANDOFF.fullmatch(handoff) is not None


def save(handoff, provider, profile):
    now = int(time.time())
    with transaction() as db:
        query(db, "DELETE FROM records WHERE kind='app_login' AND CAST(data ->> 'expires' AS BIGINT) <= ?", (now,))
        put(db, "app_login", "_auth", digest(handoff), {
            "expires": now + TTL, "provider": provider, "token": profile["token"],
            **({"display_name": profile["display_name"]} if profile.get("display_name") else {}),
        })


def take(handoff):
    """Return the saved login once, or None while the user is still signing in."""
    if not valid(handoff):
        return None
    key = digest(handoff)
    with transaction() as db:
        saved = find(db, "app_login", "_auth", key)
        if saved is None:
            return None
        query(db, "DELETE FROM records WHERE kind=? AND owner=? AND id=?", ("app_login", "_auth", key))
    if saved["expires"] <= int(time.time()):
        return None
    result = {"token": saved["token"], "provider": saved["provider"]}
    if saved.get("display_name"):
        result["display_name"] = saved["display_name"]
    return result

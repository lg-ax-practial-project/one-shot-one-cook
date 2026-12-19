"""Server-wide daily budget for the reference-video search (TASK 1-3).

YouTube Data API quota and the Gemini video calls are shared by every user of the server. Each request already has
its own cap (selection.MAX_SEARCHES / MAX_ANALYSES); this keeps the whole server inside the real daily quota and
holds back a reserve, so a later run (the rehearsal) still has calls left. When what is left falls under the
reserve, new searches and new video analyses stop and only stored results (verified videos, cached analyses) are
used. Counts are kept per Pacific day, the day the Google quotas reset on. The store is the shared cache, so the
count is approximate under concurrent requests (read-modify-write) but never blocks cooking.
"""
import os
from datetime import datetime, timedelta, timezone

YOUTUBE_SEARCH_UNITS = 100   # search.list
YOUTUBE_DETAILS_UNITS = 1    # videos.list


def _env_int(name, default):
    try:
        return max(0, int(os.getenv(name, "") or default))
    except ValueError:
        return default


def pacific_day(now=None):
    """Google daily quotas reset at midnight Pacific time (PST, UTC-8; a day boundary off by DST is harmless)."""
    now = now or datetime.now(timezone.utc)
    return (now - timedelta(hours=8)).strftime("%Y-%m-%d")


class DailyQuota:
    """get/put cache (agent cache interface) -> per-day counters. limit 0 means no server limit for that kind."""

    def __init__(self, cache=None, *, youtube_units=None, youtube_reserve=None, gemini_calls=None, gemini_reserve=None,
                 day=pacific_day):
        self.cache, self.day = cache, day
        self.limits = {"youtube_units": _env_int("YOUTUBE_DAILY_QUOTA_UNITS", 10000) if youtube_units is None else youtube_units,
                       "gemini_video_calls": _env_int("GEMINI_VIDEO_DAILY_CALLS", 0) if gemini_calls is None else gemini_calls}
        self.reserve = {"youtube_units": _env_int("YOUTUBE_RESERVED_UNITS", 1500) if youtube_reserve is None else youtube_reserve,
                        "gemini_video_calls": _env_int("GEMINI_VIDEO_RESERVED_CALLS", 0) if gemini_reserve is None else gemini_reserve}

    def _key(self):
        return "video-quota:" + self.day()

    def used(self):
        stored = self.cache.get(self._key()) if self.cache is not None else None
        stored = stored if isinstance(stored, dict) else {}
        return {kind: int(stored.get(kind) or 0) for kind in self.limits}

    def allows(self, kind, amount):
        """True when spending `amount` still leaves the reserve. A cache error reads as zero use."""
        limit = self.limits.get(kind) or 0
        if not limit:
            return True
        try:
            used = self.used()[kind]
        except Exception:  # noqa: BLE001 - quota bookkeeping never blocks a request
            return True
        return used + amount <= limit - self.reserve.get(kind, 0)

    def record(self, kind, amount):
        if self.cache is None or not amount:
            return
        try:
            used = self.used()
            used[kind] = used.get(kind, 0) + amount
            self.cache.put(self._key(), {**used, "day": self.day()})
        except Exception:  # noqa: BLE001
            pass

    def snapshot(self):
        try:
            used = self.used()
        except Exception:  # noqa: BLE001
            used = {}
        return {"day": self.day(), "used": used, "limits": dict(self.limits), "reserve": dict(self.reserve),
                "remaining": {k: (self.limits[k] - used.get(k, 0)) if self.limits[k] else None for k in self.limits}}

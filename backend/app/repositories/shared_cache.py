"""Server-wide cache records that outlive a deploy (TASK 1, TASK 3).

Stored in the same records table as sessions (PostgreSQL on EC2, SQLite locally/CI) under one system owner,
so a reference-video analysis, a recipe's chosen video or a generated step picture is reused by every user
and after every restart. Never on the cooking path: a storage error reads as a miss and a failed write is
only logged.
"""
import logging
import time

from app.repositories.db import find, put, transaction

OWNER = "system_shared_cache"
log = logging.getLogger(__name__)


class RecordCache:
    """get/put adapter with the interface `agent.reference_video` expects from a cache."""

    def __init__(self, kind, *, ttl_seconds=None, clock=time.time):
        self.kind, self.ttl_seconds, self.clock = kind, ttl_seconds, clock

    def get(self, key):
        try:
            with transaction(False, owner=OWNER) as db:
                stored = find(db, self.kind, OWNER, key)
        except Exception as exc:  # noqa: BLE001 - a cache miss, never a failure
            log.warning("Shared cache read failed kind=%s error=%s", self.kind, type(exc).__name__)
            return None
        if not isinstance(stored, dict) or "value" not in stored:
            return None
        if self.ttl_seconds is not None and self.clock() - stored.get("stored_at", 0) > self.ttl_seconds:
            return None
        return stored["value"]

    def put(self, key, value):
        try:
            with transaction(owner=OWNER) as db:
                put(db, self.kind, OWNER, key, {"stored_at": self.clock(), "value": value})
        except Exception as exc:  # noqa: BLE001
            log.warning("Shared cache write failed kind=%s error=%s", self.kind, type(exc).__name__)

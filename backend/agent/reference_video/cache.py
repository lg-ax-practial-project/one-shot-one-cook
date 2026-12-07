"""Local development JSON cache. Production must supply its own shared adapter."""
import json
import os
import re
from pathlib import Path
from time import time
from uuid import uuid4


class LocalVideoCache:
    def __init__(self, directory=None, *, ttl_seconds=604800, clock=time):
        self.directory = Path(directory) if directory is not None else Path(__file__).resolve().parents[2] / ".local/video_cache"
        self.ttl_seconds, self.clock = ttl_seconds, clock

    def path(self, key):
        if not re.fullmatch(r"[a-f0-9]{64}", key):
            raise ValueError("invalid cache key")
        return self.directory / (key + ".json")

    def get(self, key):
        try:
            payload = json.loads(self.path(key).read_text(encoding="utf-8"))
            if 0 <= self.clock() - payload["stored_at"] < self.ttl_seconds and payload["value"]["cache_key"] == key:
                return payload["value"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return None

    def put(self, key, value):
        self.directory.mkdir(parents=True, exist_ok=True)
        target = self.path(key)
        temporary = self.directory / (key + "." + uuid4().hex + ".tmp")
        try:
            temporary.write_text(json.dumps({"stored_at": self.clock(), "value": value}, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)

from datetime import datetime,timezone
from typing import Protocol


class Clock(Protocol):
    def now(self)->datetime: ...


class ServerClock:
    def now(self):return datetime.now(timezone.utc)


def server_now(clock):
    now=(clock or ServerClock()).now()
    if now.tzinfo is None or now.utcoffset() is None:raise ValueError('server clock must be timezone aware')
    return now

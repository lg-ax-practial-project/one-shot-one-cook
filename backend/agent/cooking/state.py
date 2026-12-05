from datetime import datetime
from typing import TypedDict,Any


class CookingGraphState(TypedDict,total=False):
    request: Any
    now: datetime
    allow_test_fixture: bool
    trusted_appliance_event: bool
    old_state: Any
    policies: dict
    proposed_state: Any
    commands: list
    code: str
    notices: list[str]
    rejected: bool
    duplicate: bool
    view: dict
    response: Any
    trace: list[dict]
    services: Any
    check: dict
    image: Any
    observation: Any
    provider_stats: Any
    check_result: Any
    external_calls: int
    node_calls: int
    retryable: bool

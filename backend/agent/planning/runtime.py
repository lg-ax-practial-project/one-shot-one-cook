"""Single-request budgets, safe errors and deduplication; no Worker-wide accounting."""
from dataclasses import dataclass, field
from typing import ClassVar
import hashlib
import json
from time import monotonic
from concurrent.futures import Future, TimeoutError as FutureTimeout
from threading import Thread

from pydantic import BaseModel, ConfigDict, Field


class BudgetLimits(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    llm_calls: int = Field(default=3, ge=0, le=3)
    recipe_calls: int = Field(default=1, ge=0, le=2)
    evidence_calls: int = Field(default=1, ge=0, le=1)
    retries: int = Field(default=1, ge=0, le=1)
    search_calls: int = Field(default=2, ge=0, le=2)
    extract_calls: int = Field(default=2, ge=0, le=2)
    documents: int = Field(default=3, ge=0, le=3)
    seconds: float = Field(default=60, gt=0, le=60)
    # v3 TASK 5: a Planning model call waits for the model's answer. There is no Planning-side
    # per-call cap (was 45 s) and the wait is not charged to `seconds`, which still bounds the
    # web/search work of the request. The only limit left is the OpenAI SDK's own default
    # timeout (provider passes none). Recognition limits keep the bounded behaviour.
    wait_for_llm: ClassVar[bool] = True


class ExternalFailure(RuntimeError):
    def __init__(self, code, *, transient=False):
        super().__init__(code)
        self.code, self.transient = code, transient


def cache_key(*parts):
    return hashlib.sha256(json.dumps(parts, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


@dataclass
class RequestRuntime:
    llm: object = None
    web: object = None
    limits: BudgetLimits = field(default_factory=BudgetLimits)
    clock: object = monotonic
    cache: dict = field(default_factory=dict)
    events: list = field(default_factory=list)
    counts: dict = field(default_factory=lambda: {"llm_calls": 0, "recipe_calls": 0, "evidence_calls": 0,
                                                  "search_calls": 0, "extract_calls": 0, "documents": 0,
                                                  "retries": 0, "input_tokens": 0, "output_tokens": 0})

    def __post_init__(self):
        self.started = self.clock()
        self.llm_wait = 0.0

    def remaining(self):
        return max(0, self.limits.seconds - (self.clock() - self.started - self.llm_wait))

    def waits_for(self, kind):
        return kind == "llm" and getattr(type(self.limits), "wait_for_llm", False)

    def call(self, kind, key, function, *, purpose=None, documents=0):
        full_key = (kind, key)
        if full_key in self.cache:
            self.events.append({"operation": kind, "status": "cache_hit"})
            value = self.cache[full_key]
            if isinstance(value, ExternalFailure):
                raise value
            return value
        retried = False
        while True:
            count_key = kind + "_calls"
            waits = self.waits_for(kind)
            if not waits and self.remaining() < 0.1:
                raise ExternalFailure("EXTERNAL_DEADLINE")
            if self.counts[count_key] >= getattr(self.limits, count_key):
                raise ExternalFailure("API_BUDGET_EXHAUSTED")
            if kind == "llm" and not retried and self.counts[purpose + "_calls"] >= getattr(self.limits, purpose + "_calls"):
                raise ExternalFailure("LLM_PURPOSE_BUDGET")
            if kind == "extract" and self.counts["documents"] + documents > self.limits.documents:
                raise ExternalFailure("DOCUMENT_BUDGET_EXHAUSTED")
            if retried:
                self.counts["retries"] += 1
            self.counts[count_key] += 1
            if kind == "llm":
                self.counts[purpose + "_calls"] += 1
            if kind == "extract":
                self.counts["documents"] += documents
            started = self.clock()
            try:
                if waits:
                    # Called in this thread, timeout=None: the provider applies no timeout of its own.
                    try:
                        value = function(None)
                    finally:
                        self.llm_wait += self.clock() - started
                    self.events.append({"operation": kind, "purpose": purpose, "status": "completed",
                                        "elapsed_ms": round((self.clock() - started) * 1000, 2)})
                    self.cache[full_key] = value
                    return value
                timeout = max(0.001, min(45, self.remaining()))
                future = Future()
                def invoke():
                    try:
                        future.set_result(function(timeout))
                    except BaseException as error:
                        future.set_exception(error)
                # The request deadline must not wait for a slow socket. An already
                # submitted remote call cannot be unbilled/cancelled reliably; it
                # is counted once and its late result is never applied to a plan.
                Thread(target=invoke, daemon=True).start()
                try:
                    value = future.result(timeout=max(0.001, self.remaining()))
                except FutureTimeout:
                    raise ExternalFailure("EXTERNAL_DEADLINE") from None
                if self.remaining() <= 0:
                    raise ExternalFailure("EXTERNAL_DEADLINE")
                self.events.append({"operation": kind, "purpose": purpose, "status": "completed",
                                    "elapsed_ms": round((self.clock() - started) * 1000, 2)})
                self.cache[full_key] = value
                return value
            except ExternalFailure as exc:
                if kind == "llm" and exc.code != "LLM_SCHEMA_INVALID":
                    self.counts["usage_unknown_calls"] = self.counts.get("usage_unknown_calls", 0) + 1
                self.events.append({"operation": kind, "status": "failed", "code": exc.code})
                if exc.transient and not retried and self.counts["retries"] < self.limits.retries and self.remaining() > 1:
                    retried = True
                    continue
                self.cache[full_key] = ExternalFailure(exc.code)
                raise

    def stats(self):
        return {**self.counts, "model": getattr(self.llm, "model", None),
                "token_usage_complete": self.counts.get("usage_unknown_calls", 0) == 0,
                "elapsed_sec": round(self.clock() - self.started, 3), "remaining_sec": round(self.remaining(), 3),
                "scope": "single_agent_invocation", "events": list(self.events)}

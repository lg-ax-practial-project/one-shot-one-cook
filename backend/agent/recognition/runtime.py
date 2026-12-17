"""Recognition uses the existing bounded Planning request runtime."""
from typing import ClassVar

from pydantic import Field

from agent.planning.runtime import BudgetLimits, ExternalFailure, RequestRuntime, cache_key
from .errors import RecognitionPermanentError, RecognitionTemporaryError


class RecognitionLimits(BudgetLimits):
    llm_calls: int = Field(default=2, ge=0, le=2)
    recipe_calls: int = Field(default=1, ge=0, le=1)
    evidence_calls: int = 0
    search_calls: int = 0
    extract_calls: int = 0
    documents: int = 0
    seconds: float = Field(default=30, gt=0, le=30)
    vision_calls: int = Field(default=2, ge=0, le=2)
    embedding_calls: int = Field(default=2, ge=0, le=2)
    wait_for_llm: ClassVar[bool] = False  # recognition stays inside its bounded request time


def recognition_runtime(*, llm=None, limits=None):
    runtime = RequestRuntime(llm=llm, limits=limits or RecognitionLimits())
    runtime.counts.update(vision_calls=0, embedding_calls=0)
    return runtime


def safe_external_call(runtime, kind, key, function):
    def invoke(timeout):
        try:
            return function(timeout)
        except RecognitionPermanentError as exc:
            # A malformed observation may be recovered once, within the shared budget.
            raise ExternalFailure(exc.code, transient=exc.retryable or exc.code == "PROVIDER_RESPONSE_INVALID") from None
    try:
        return runtime.call(kind, key, invoke)
    except ExternalFailure as exc:
        def fail(cls,code):
            error=cls(code)
            error.statistics=runtime.stats()
            raise error from None
        if exc.code == "EXTERNAL_DEADLINE":
            fail(RecognitionTemporaryError,"PROVIDER_TIMEOUT")
        if exc.code in {"API_BUDGET_EXHAUSTED", "LLM_PURPOSE_BUDGET"}:
            fail(RecognitionPermanentError,"CALL_BUDGET_EXHAUSTED")
        code = exc.code
        cls = RecognitionTemporaryError if code in {"PROVIDER_TIMEOUT", "PROVIDER_TEMPORARY", "PROVIDER_RATE_LIMIT"} else RecognitionPermanentError
        fail(cls,code)


def record_vision_usage(runtime, provider):
    """F11: add one real Vision call's reported tokens to the request statistics. A call whose response carried
    no usage is counted in usage_unknown_calls (token_usage_complete=False), never as 0 tokens. Mock: nothing."""
    if getattr(provider, "provider", None) == "mock":
        return
    usage = getattr(provider, "last_usage", None)
    if usage is None:
        return
    if usage.get("reported"):
        runtime.counts["input_tokens"] += usage.get("input_tokens", 0)
        runtime.counts["output_tokens"] += usage.get("output_tokens", 0)
        runtime.counts["vision_usage_reported_calls"] = runtime.counts.get("vision_usage_reported_calls", 0) + 1
    else:
        runtime.counts["usage_unknown_calls"] = runtime.counts.get("usage_unknown_calls", 0) + 1
    provider.last_usage = None

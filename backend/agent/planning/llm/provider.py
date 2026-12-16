import json
import os
from typing import Protocol

from ..runtime import ExternalFailure, cache_key

import re

MODEL_ID_INVALID = re.compile(r"\s")
PROMPT_VERSION = "planning-extraction-3.2"  # 3.2: G2 step title in the task proposal


class StructuredProvider(Protocol):
    model: str
    def ready(self): ...
    def structured(self, system: str, data: dict, schema: dict, timeout: float) -> tuple[dict, dict]: ...


def strict_schema(model):
    """Reuse Pydantic models; dynamic maps are deliberately empty in LLM output.

    Resource IDs, preference rules and safety flags are assigned/verified in Python.
    All properties are required for OpenAI strict JSON Schema, including nullables.
    """
    schema = model.model_json_schema()
    def visit(node):
        if isinstance(node, dict):
            node.pop("default", None)
            if any(branch.get("type") == "number" for branch in node.get("anyOf", [])):
                for branch in node["anyOf"]:
                    if branch.get("type") == "string":
                        branch["pattern"] = r"^-?[0-9]+(?:\.[0-9]+)?$"
            if "prefixItems" in node:
                items = node.pop("prefixItems")
                node["items"] = items[0] if all(item == items[0] for item in items) else {"anyOf": items}
            if node.get("type") == "object":
                node.setdefault("properties", {})
                node["additionalProperties"] = False
                node["required"] = list(node["properties"])
            for value in list(node.values()):
                visit(value)
        elif isinstance(node, list):
            for value in node:
                visit(value)
    visit(schema)
    return schema


class OpenAIProvider:
    # A validated proposal depends only on the recipe, prompt and model, so it may be reused across
    # requests in this process (TASK-3). Test doubles leave this unset and are never cached.
    reusable_analysis = True

    def __init__(self, client=None):
        self.model = os.getenv("PLANNING_LLM_MODEL", "").strip()
        self.client = client

    def ready(self):
        if not self.model:
            raise ExternalFailure("LLM_MODEL_NOT_CONFIGURED")
        if MODEL_ID_INVALID.search(self.model):
            # Phase 2 TASK-2: a display name ("GPT 6.1 Terra") is rejected by the API after a paid round trip
            # (1차 3회 거절). Model IDs never contain whitespace, so stop before calling.
            raise ExternalFailure("LLM_MODEL_ID_INVALID")
        if self.client is None and not os.getenv("OPENAI_API_KEY"):
            raise ExternalFailure("LLM_KEY_MISSING")

    def structured(self, system, data, schema, timeout):
        self.ready()
        from openai import OpenAI, APIConnectionError, APITimeoutError, AuthenticationError, RateLimitError, APIStatusError
        # v3 TASK 5: timeout=None means "no Planning timeout": the SDK's own default applies (not "no timeout").
        options = {"max_retries": 0, **({} if timeout is None else {"timeout": timeout})}
        client = self.client or OpenAI(api_key=os.environ["OPENAI_API_KEY"], **options)
        from agent.development_budget import reserve
        reserve('planning_llm')
        try:
            response = client.with_options(**options).chat.completions.create(
                model=self.model, messages=[{"role": "system", "content": system},
                                            {"role": "user", "content": json.dumps(data, ensure_ascii=False, default=str)}],
                response_format={"type": "json_schema", "json_schema": {"name": "planning_extract", "strict": True, "schema": schema}},
                max_completion_tokens=8000,
            )
            choice = response.choices[0]
            if choice.finish_reason != "stop" or choice.message.refusal:
                raise ExternalFailure("LLM_INCOMPLETE_OR_REFUSED")
            usage = response.usage
            return json.loads(choice.message.content), {"input_tokens": usage.prompt_tokens if usage else 0,
                                                         "output_tokens": usage.completion_tokens if usage else 0}
        except AuthenticationError:
            raise ExternalFailure("LLM_AUTHENTICATION") from None
        except RateLimitError:
            # Quota exhaustion is not automatically retried.
            raise ExternalFailure("LLM_RATE_LIMIT") from None
        except APITimeoutError:
            # The request may still be processed (and billed) by the provider: never retried automatically.
            raise ExternalFailure("LLM_PROVIDER_TIMEOUT") from None
        except APIConnectionError:
            raise ExternalFailure("LLM_TIMEOUT_OR_CONNECTION", transient=True) from None
        except APIStatusError as exc:
            raise ExternalFailure("LLM_SERVER_ERROR" if exc.status_code >= 500 else "LLM_REQUEST_REJECTED",
                                  transient=exc.status_code >= 500) from None
        except (ValueError, IndexError, TypeError):
            raise ExternalFailure("LLM_STRUCTURED_RESPONSE_INVALID") from None


def ask(runtime, purpose, system, data, model):
    provider = runtime.llm
    if provider is None:
        raise ExternalFailure("LLM_DISABLED")
    provider.ready()
    key = cache_key(PROMPT_VERSION, provider.model, system, data, model.model_json_schema())
    def execute(timeout):
        raw, usage = provider.structured(system, data, strict_schema(model), timeout)
        runtime.counts["input_tokens"] += usage.get("input_tokens", 0)
        runtime.counts["output_tokens"] += usage.get("output_tokens", 0)
        try:
            return model.model_validate(raw)
        except ValueError as exc:
            runtime.cache["schema_failure_payload"] = raw
            runtime.events.append({"operation": "llm_validation", "status": "rejected",
                                   "fields": [{"location": list(error["loc"]), "type": error["type"]} for error in exc.errors()] if hasattr(exc, "errors") else []})
            raise ExternalFailure("LLM_SCHEMA_INVALID") from None
    return runtime.call("llm", key, execute, purpose=purpose)

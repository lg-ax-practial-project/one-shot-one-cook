"""OpenAI Responses transport for structured text and image observations."""

import base64
import os
import re

import httpx

from agent.recognition.errors import RecognitionPermanentError, RecognitionTemporaryError

DEFAULT_MODEL = "gpt-4.1-mini"


def require_openai(model, client):
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,120}", model):
        raise RecognitionPermanentError("PROVIDER_MODEL_INVALID")
    if client is None and not os.getenv("OPENAI_API_KEY"):
        raise RecognitionPermanentError("CONFIGURATION_ERROR")


def strict_schema(schema):
    if isinstance(schema, list):
        return [strict_schema(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    result = {key: strict_schema(value) for key, value in schema.items() if key != "default"}
    if "properties" in result:
        result["required"] = list(result["properties"])
        result["additionalProperties"] = False
    return result


def record_usage(payload, usage):
    """F11: copy the provider's reported token usage into `usage`. reported=False means the response had no
    usage (counted as unknown, never as 0 tokens)."""
    if usage is None:
        return
    reported = payload.get("usage") if isinstance(payload, dict) else None
    values = {k: reported.get(k) for k in ("input_tokens", "output_tokens")} if isinstance(reported, dict) else {}
    ok = bool(values) and all(type(v) is int and v >= 0 for v in values.values())
    usage.clear()
    usage.update({**values, "reported": True} if ok else {"reported": False})


def generate_structured(model, prompt, schema, *, image=None, timeout=30, client=None, usage=None):
    content = [{"type": "input_text", "text": prompt}]
    if image is not None:
        encoded = base64.b64encode(image.data).decode("ascii")
        content.append({
            "type": "input_image",
            "image_url": f"data:{image.mime_type};base64,{encoded}",
            "detail": "auto",
        })
    body = {
        "model": model,
        "store": False,
        "input": [{"role": "user", "content": content}],
        "text": {"format": {
            "type": "json_schema", "name": "observation", "strict": True,
            "schema": strict_schema(schema),
        }},
        "max_output_tokens": 4096,
    }
    headers = {"Authorization": "Bearer " + os.getenv("OPENAI_API_KEY", "")}
    url = "https://api.openai.com/v1/responses"
    try:
        if client is None:
            with httpx.Client() as owned:
                response = owned.post(url, headers=headers, json=body, timeout=timeout)
        else:
            response = client.post(url, headers=headers, json=body, timeout=timeout)
        status = response.status_code
        if status in {401, 403}:
            raise RecognitionPermanentError("PROVIDER_AUTHENTICATION")
        if status == 402:
            raise RecognitionPermanentError("PROVIDER_QUOTA_EXHAUSTED")
        if status == 429:
            try:
                code = response.json().get("error", {}).get("code")
            except (ValueError, AttributeError):
                code = None
            if code == "rate_limit_exceeded":
                raise RecognitionTemporaryError("PROVIDER_RATE_LIMIT")
            raise RecognitionPermanentError("PROVIDER_QUOTA_EXHAUSTED")
        if status in {408, 409} or status >= 500:
            raise RecognitionTemporaryError("PROVIDER_TEMPORARY")
        if status >= 400:
            raise RecognitionPermanentError("PROVIDER_MODEL_INVALID")
        payload = response.json()
        record_usage(payload, usage)
        if payload.get("status") == "completed":
            text = "".join(
                part["text"]
                for item in payload["output"] if item["type"] == "message"
                for part in item["content"] if part["type"] == "output_text"
            )
            if text:
                return text
        raise RecognitionPermanentError("PROVIDER_RESPONSE_INVALID")
    except httpx.TimeoutException:
        raise RecognitionTemporaryError("PROVIDER_TIMEOUT") from None
    except httpx.TransportError:
        raise RecognitionTemporaryError("PROVIDER_TEMPORARY") from None
    except (ValueError, AttributeError, KeyError, TypeError):
        raise RecognitionPermanentError("PROVIDER_RESPONSE_INVALID") from None

"""Gemini transport for YouTube video analysis."""

import json
import os

import httpx

from agent.recognition.errors import RecognitionPermanentError, RecognitionTemporaryError


def generate_structured(model, body, *, timeout=30, client=None):
    """One Gemini generateContent call; used for video analysis.

    Returns the non-thought text. Maps HTTP/network failures to temporary/permanent codes;
    never converts a provider failure into a photo quality verdict.
    """
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    try:
        if client is None:
            with httpx.Client(transport=httpx.HTTPTransport(retries=0)) as owned:
                response = owned.post(url, headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"]}, json=body, timeout=timeout)
        else:
            response = client.post(url, headers={"x-goog-api-key": os.getenv("GEMINI_API_KEY", "")}, json=body, timeout=timeout)
        if response.status_code == 429:
            # Unknown quota errors are not assumed to be short-lived rate limits.
            try:
                error = response.json().get("error", {})
                details = json.dumps(error).lower()
            except ValueError:
                details = ""
            if "retryinfo" in details and not any(x in details for x in ["perday", "per_day", "billing", "credits", '"limitvalue": "0"']):
                raise RecognitionTemporaryError("PROVIDER_RATE_LIMIT")
            raise RecognitionPermanentError("PROVIDER_QUOTA_EXHAUSTED")
        if response.status_code in {401, 403}:
            raise RecognitionPermanentError("PROVIDER_AUTHENTICATION")
        if response.status_code == 402:
            raise RecognitionPermanentError("PROVIDER_QUOTA_EXHAUSTED")
        if response.status_code in {408, 500, 502, 503, 504}:
            raise RecognitionTemporaryError("PROVIDER_TEMPORARY")
        if response.status_code >= 400:
            raise RecognitionPermanentError("PROVIDER_MODEL_INVALID")
        payload = response.json()
        candidate = payload["candidates"][0]
        if candidate.get("finishReason") != "STOP":
            raise RecognitionPermanentError("PROVIDER_RESPONSE_INVALID")
        return "".join(p.get("text", "") for p in candidate["content"]["parts"] if not p.get("thought"))
    except (httpx.TimeoutException,):
        raise RecognitionTemporaryError("PROVIDER_TIMEOUT") from None
    except (httpx.NetworkError, httpx.RemoteProtocolError):
        raise RecognitionTemporaryError("PROVIDER_TEMPORARY") from None
    except (ValueError, KeyError, IndexError, TypeError):
        raise RecognitionPermanentError("PROVIDER_RESPONSE_INVALID") from None

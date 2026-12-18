import base64
import logging
import os

import httpx

from app.repositories.db import Failure

logger = logging.getLogger(__name__)


def synthesize(text: str) -> bytes:
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        raise Failure(503, "SPEECH_UNAVAILABLE", "Gemini 음성 서버 설정을 확인해 주세요.")

    try:
        response = httpx.post(
            "https://generativelanguage.googleapis.com/v1beta/interactions",
            headers={"x-goog-api-key": key},
            json={
                "model": "gemini-3.8-flash-tts",
                "store": False,
                "input": [{
                    "type": "user_input",
                    "content": [{
                        "type": "text",
                        "text": text,
                        "annotations": [{"type": "speech_metadata", "style": "friendly"}],
                    }],
                }],
                "response_format": {"type": "audio"},
                "generation_config": {"speech_config": [{"voice": "Enya"}]},
            },
            timeout=22,
        )
        response.raise_for_status()
        for step in response.json().get("steps", []):
            for part in step.get("content", []):
                if part.get("type") == "audio":
                    audio = base64.b64decode(part["data"], validate=True)
                    if len(audio) > 44 and audio[:4] == b"RIFF" and audio[8:12] == b"WAVE":
                        return audio
    except httpx.HTTPStatusError as error:
        logger.warning("Gemini TTS rejected request upstream_status=%d", error.response.status_code)
    except httpx.TimeoutException:
        logger.warning("Gemini TTS request timed out")
    except httpx.HTTPError:
        logger.warning("Gemini TTS transport failure")
    except (ValueError, AttributeError, KeyError, TypeError):
        logger.warning("Gemini TTS response could not be parsed")
    else:
        logger.warning("Gemini TTS response contained no usable WAV audio")
    raise Failure(502, "SPEECH_FAILED", "Gemini 음성을 생성하지 못했어요.")

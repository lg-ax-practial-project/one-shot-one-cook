import base64
import os

import httpx

from app.repositories.db import Failure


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
    except (httpx.HTTPError, ValueError, AttributeError, KeyError, TypeError):
        pass
    raise Failure(502, "SPEECH_FAILED", "Gemini 음성을 생성하지 못했어요.")

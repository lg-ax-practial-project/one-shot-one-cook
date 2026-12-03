import json
import math

import httpx

from app.core import config
from app.repositories.db import Failure

MODEL = "text-embedding-3-large"
DIMENSIONS = 1536


def query_vector(query: str) -> str:
    if not config.OPENAI_API_KEY:
        raise Failure(503, "EMBEDDING_UNAVAILABLE", "검색 모델 연결 설정을 확인해 주세요.")
    try:
        response = httpx.post(
            "https://api.openai.com/v1/embeddings",
            headers={"Authorization": f"Bearer {config.OPENAI_API_KEY}"},
            json={"model": MODEL, "dimensions": DIMENSIONS, "input": query},
            timeout=8.0,
        )
        response.raise_for_status()
        vector = response.json()["data"][0]["embedding"]
        if len(vector) != DIMENSIONS or not all(math.isfinite(x) for x in vector):
            raise ValueError("Unexpected embedding")
        return json.dumps(vector, separators=(",", ":"))
    except (httpx.HTTPError, ValueError, TypeError, KeyError, IndexError, OverflowError):
        raise Failure(503, "EMBEDDING_UNAVAILABLE", "검색어를 변환할 수 없어요.") from None

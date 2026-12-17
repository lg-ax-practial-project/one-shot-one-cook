from time import perf_counter
from pydantic import ValidationError

from .errors import RecognitionPermanentError
from .images import StoredImageResolver, preprocess_image
from .schemas import IngredientRecognitionInput, IngredientRecognitionOutput
from .vision import configured_provider
from .runtime import recognition_runtime, record_vision_usage, safe_external_call, cache_key


def recognize_ingredients(data, *, resolver=None, provider=None, detailed=False, runtime=None):
    started = perf_counter()
    try:
        request = IngredientRecognitionInput.model_validate(data)
    except (ValidationError, TypeError):
        raise RecognitionPermanentError("INVALID_INPUT") from None
    resolver = resolver or StoredImageResolver()
    # All entrypoints, including Mock, go through this boundary.
    image = preprocess_image(resolver.resolve(request.image_ref), getattr(resolver, "limits", None))
    provider = provider or configured_provider()
    if hasattr(provider, "ready"):
        provider.ready()  # Configuration errors cost zero provider attempts.
    runtime = runtime or recognition_runtime()
    def analyze(timeout):
        try:
            try:
                raw = provider.analyze(image, timeout=timeout)
            finally:
                record_vision_usage(runtime, provider)
            return IngredientRecognitionOutput.model_validate(raw)
        except (ValidationError, TypeError, ValueError):
            raise RecognitionPermanentError("PROVIDER_RESPONSE_INVALID") from None
        except RecognitionPermanentError:
            raise
        except Exception:
            raise RecognitionPermanentError("PROVIDER_RESPONSE_INVALID") from None
    result = safe_external_call(runtime, "vision", cache_key(image.content_hash, provider.provider, provider.model,
        getattr(provider, "scenario", None), "ingredient-recognition/v1"), analyze)
    output = result.model_dump(mode="json")
    if detailed:
        return {"result": output, "analysis": {"provider": provider.provider, "model": provider.model,
                "image_hash": image.content_hash, "width": image.width, "height": image.height,
                "calls": runtime.counts["vision_calls"], "elapsed_sec": round(perf_counter()-started, 3),
                "observation": getattr(provider, "observation", None), "statistics": runtime.stats(),
                "actual_api_calls": runtime.counts["vision_calls"] if provider.provider != "mock" else 0,
                "validation_issues": []}}
    return output

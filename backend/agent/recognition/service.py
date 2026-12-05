from time import perf_counter
from pydantic import ValidationError

from .errors import RecognitionPermanentError
from .images import StoredImageResolver, preprocess_image
from .schemas import IngredientRecognitionInput, IngredientRecognitionOutput
from .vision import configured_provider


def recognize_ingredients(data, *, resolver=None, provider=None, detailed=False):
    started = perf_counter()
    try:
        request = IngredientRecognitionInput.model_validate(data)
    except (ValidationError, TypeError):
        raise RecognitionPermanentError("INVALID_INPUT") from None
    resolver = resolver or StoredImageResolver()
    # All entrypoints, including Mock, go through this boundary.
    image = preprocess_image(resolver.resolve(request.image_ref), getattr(resolver, "limits", None))
    provider = provider or configured_provider()
    try:
        result = IngredientRecognitionOutput.model_validate(provider.analyze(image))
    except (ValidationError, TypeError, ValueError):
        raise RecognitionPermanentError("PROVIDER_RESPONSE_INVALID") from None
    output = result.model_dump(mode="json")
    if detailed:
        return {"result": output, "analysis": {"provider": provider.provider, "model": provider.model,
                "image_hash": image.content_hash, "width": image.width, "height": image.height,
                "calls": 1, "elapsed_sec": round(perf_counter()-started, 3), "validation_issues": []}}
    return output

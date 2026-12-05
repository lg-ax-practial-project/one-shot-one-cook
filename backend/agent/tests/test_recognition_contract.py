from io import BytesIO
import json
from pathlib import Path

import pytest
from PIL import Image
from pydantic import ValidationError

from agent.entrypoints import run_ingredient_recognition
from agent.recognition.errors import RecognitionPermanentError, RecognitionTemporaryError
from agent.recognition.images import ImageLimits, StoredImageResolver, preprocess_image
from agent.recognition.schemas import IngredientRecognitionInput, IngredientRecognitionOutput
from agent.recognition.vision import MockVisionProvider


REF = "photos/img_" + "a" * 32 + ".jpg"


def picture(fmt="JPEG", size=(120, 80), exif=None):
    output = BytesIO()
    Image.new("RGB", size, "green").save(output, fmt, **({"exif": exif} if exif else {}))
    return output.getvalue()


@pytest.fixture
def resolver(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_ENV", "test")
    p = tmp_path / REF
    p.parent.mkdir()
    p.write_bytes(picture())
    return StoredImageResolver(tmp_path)


@pytest.mark.parametrize("scenario,status", [("success", "SUCCESS"), ("retake_blur", "RETAKE_REQUIRED"),
                                            ("not_ingredient", "NOT_INGREDIENT")])
def test_actual_entrypoint_scenarios(resolver, scenario, status):
    output = run_ingredient_recognition({"image_ref": REF}, resolver=resolver, provider=MockVisionProvider(scenario))
    assert type(output) is dict
    assert IngredientRecognitionOutput.model_validate(output).status == status
    assert set(output) == {"schema_version", "status", "ingredients", "uncertain_ingredients", "retake"}
    assert output == run_ingredient_recognition({"image_ref": REF}, resolver=resolver, provider=MockVisionProvider(scenario))


def test_details_do_not_change_minimal_contract(resolver):
    output = run_ingredient_recognition({"image_ref": REF}, resolver=resolver, provider=MockVisionProvider(), detailed=True)
    assert output["analysis"]["provider"] == "mock"
    assert output["analysis"]["calls"] == 1
    assert "photos/" not in json.dumps(output)


@pytest.mark.parametrize("scenario,exc,code", [("temporary_error", RecognitionTemporaryError, "PROVIDER_TEMPORARY"),
                                             ("permanent_error", RecognitionPermanentError, "PROVIDER_AUTHENTICATION")])
def test_exception_contract(resolver, scenario, exc, code):
    with pytest.raises(exc) as e:
        run_ingredient_recognition({"image_ref": REF}, resolver=resolver, provider=MockVisionProvider(scenario))
    assert e.value.code == code
    assert e.value.retryable == (scenario == "temporary_error")
    if scenario == "temporary_error":
        assert isinstance(e.value, ConnectionError)


@pytest.mark.parametrize("provider,code", [("", "CONFIGURATION_ERROR"), ("gemini", "PROVIDER_NOT_IMPLEMENTED"),
                                         ("unsupported", "PROVIDER_NOT_IMPLEMENTED")])
def test_unimplemented_provider_never_falls_back(resolver, monkeypatch, provider, code):
    monkeypatch.setenv("RECOGNITION_VISION_PROVIDER", provider)
    with pytest.raises(RecognitionPermanentError, match=code):
        run_ingredient_recognition({"image_ref": REF}, resolver=resolver)


def test_configured_mock_is_explicit(resolver, monkeypatch):
    monkeypatch.setenv("RECOGNITION_VISION_PROVIDER", "mock")
    monkeypatch.setenv("RECOGNITION_MOCK_SCENARIO", "retake_blur")
    assert run_ingredient_recognition({"image_ref": REF}, resolver=resolver)["status"] == "RETAKE_REQUIRED"


def test_mock_rechecks_environment(resolver, monkeypatch):
    provider = MockVisionProvider()
    monkeypatch.setenv("APP_ENV", "production")
    with pytest.raises(RecognitionPermanentError, match="MOCK_NOT_ALLOWED"):
        run_ingredient_recognition({"image_ref": REF}, resolver=resolver, provider=provider)
    with pytest.raises(RecognitionPermanentError, match="MOCK_NOT_ALLOWED"):
        MockVisionProvider()


@pytest.mark.parametrize("ref", ["../secret", "/etc/passwd", "C:/secret.jpg", "https://example.com/a.jpg",
                               REF.replace("/", "\\"), "photos/../"+REF, "photos/IMG_"+"a"*32+".jpg"])
def test_restricted_refs(resolver, ref):
    with pytest.raises(RecognitionPermanentError, match="IMAGE_REF_INVALID"):
        run_ingredient_recognition({"image_ref": ref}, resolver=resolver, provider=MockVisionProvider())


def test_missing_file_is_permanent(resolver):
    with pytest.raises(RecognitionPermanentError, match="IMAGE_UNAVAILABLE"):
        resolver.resolve(REF.replace("a", "b"))


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP"])
def test_supported_actual_formats(fmt):
    image = preprocess_image(picture(fmt, (1800, 900)))
    assert (image.width, image.height) == (1600, 800)
    assert image.mime_type == "image/jpeg"
    with Image.open(BytesIO(image.data)) as cleaned:
        assert not cleaned.getexif()


def test_exif_orientation_is_applied_before_resize():
    exif = Image.Exif(); exif[274] = 6; exif[315] = "private author"
    image = preprocess_image(picture(size=(120, 80), exif=exif))
    assert (image.width, image.height) == (80, 120)
    with Image.open(BytesIO(image.data)) as cleaned:
        assert not cleaned.getexif()


@pytest.mark.parametrize("raw,limits,code", [(b"garbage", ImageLimits(), "IMAGE_CORRUPT"),
    (picture("GIF"), ImageLimits(), "IMAGE_UNSUPPORTED"),
    (picture(), ImageLimits(max_bytes=10), "IMAGE_TOO_LARGE"),
    (picture(), ImageLimits(max_pixels=10), "IMAGE_PIXELS_EXCEEDED")])
def test_invalid_images(raw, limits, code):
    with pytest.raises(RecognitionPermanentError, match=code):
        preprocess_image(raw, limits)


@pytest.mark.parametrize("data", [{}, {"image_ref": REF, "scenario": "success"}, {"image_ref": ""}])
def test_input_disallows_public_mock_scenario(data):
    with pytest.raises(ValidationError):
        IngredientRecognitionInput.model_validate(data)


@pytest.mark.parametrize("data", [
    {"status": "SUCCESS"},
    {"status": "RETAKE_REQUIRED"},
    {"status": "NOT_INGREDIENT", "ingredients": [{"name": "감자"}]},
    {"status": "SUCCESS", "ingredients": [{"name": "감자"}], "uncertain_ingredients": [{"name": "감자", "reason": "가림"}]},
])
def test_inconsistent_results_are_not_user_photo_errors(data):
    with pytest.raises(ValidationError):
        IngredientRecognitionOutput.model_validate(data)


def test_normalization_and_duplicate_removal():
    output = IngredientRecognitionOutput(status="SUCCESS", ingredients=[{"name": " 감자 "}, {"name": "감자"}])
    assert len(output.ingredients) == 1


def test_existing_operating_entrypoints_remain_fixture_functions():
    from agent import entrypoints
    from app.services import fixture_agent
    assert entrypoints.run_menu_recognition is fixture_agent.run_menu_recognition
    assert entrypoints.run_photo_check is fixture_agent.run_photo_check


def test_reference_containment_on_symlink(tmp_path):
    outside = tmp_path.parent / (tmp_path.name + "-outside")
    outside.mkdir(exist_ok=True)
    try:
        (tmp_path / "photos").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("OS requires symlink privilege")
    with pytest.raises(RecognitionPermanentError, match="IMAGE_REF_INVALID"):
        StoredImageResolver(tmp_path).resolve(REF)

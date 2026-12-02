from hashlib import sha256
from io import BytesIO
from pathlib import Path

from app.core import config
from app.repositories.db import Failure, demand, uid
from PIL import Image, ImageOps, UnidentifiedImageError

LIMIT = 5 * 1024 * 1024
FORMATS = {"image/jpeg": "JPEG", "image/png": "PNG", "image/webp": "WEBP"}


def clean_image(file):
    data = file.file.read(LIMIT + 1)
    demand(len(data) <= LIMIT, "FILE_TOO_LARGE", "5MB 이하의 사진을 보내 주세요.", 413)
    try:
        with Image.open(BytesIO(data)) as image:
            if (
                image.format != FORMATS.get(file.content_type)
                or image.width * image.height > 16_000_000
            ):
                raise ValueError("unsupported")
            image.thumbnail((1600, 1600))
            clean = ImageOps.exif_transpose(image).convert("RGB")
            result = BytesIO()
            clean.save(result, "JPEG", quality=85)
    except (ValueError, OSError, UnidentifiedImageError, Image.DecompressionBombError):
        raise Failure(
            415,
            "UNSUPPORTED_MEDIA_TYPE",
            "읽을 수 있는 JPEG, PNG, WebP 사진을 보내 주세요.",
        ) from None
    return result.getvalue(), sha256(data).hexdigest()


def save_photo(data):
    ref = Path("photos") / (uid("img") + ".jpg")
    path = config.DATA / ref
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return ref.as_posix()

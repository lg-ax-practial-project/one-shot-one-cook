"""One restricted image_ref boundary for Backend, CLI and Streamlit."""
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import re
from typing import Protocol
import warnings
from time import time
from uuid import uuid4

from PIL import Image, ImageOps, UnidentifiedImageError

from .errors import RecognitionPermanentError


@dataclass(frozen=True)
class ImageLimits:
    max_bytes: int = 10 * 1024 * 1024
    max_pixels: int = 40_000_000
    max_side: int = 1600

    def __post_init__(self):
        if not (1 <= self.max_bytes <= 20 * 1024 * 1024 and 1 <= self.max_pixels <= 40_000_000
                and 64 <= self.max_side <= 1600):
            raise RecognitionPermanentError("CONFIGURATION_ERROR")

    @classmethod
    def from_env(cls):
        try:
            return cls(int(os.getenv("RECOGNITION_IMAGE_MAX_BYTES", 10 * 1024 * 1024)),
                       int(os.getenv("RECOGNITION_IMAGE_MAX_PIXELS", 40_000_000)),
                       int(os.getenv("RECOGNITION_IMAGE_MAX_SIDE", 1600)))
        except (ValueError, TypeError):
            raise RecognitionPermanentError("CONFIGURATION_ERROR") from None


@dataclass(frozen=True)
class PreparedImage:
    data: bytes
    mime_type: str
    content_hash: str
    width: int
    height: int


class ImageResolver(Protocol):
    def resolve(self, image_ref: str) -> bytes: ...


class StoredImageResolver:
    """Backend has already checked owner/consent. Never accepts a URL or filename."""
    prefix = "photos"

    def __init__(self, root=None, *, limits=None):
        if root is None:
            from app.core import config
            root = config.DATA
        self.root = Path(root).resolve()
        self.limits = limits or ImageLimits.from_env()

    def path_for(self, image_ref):
        if not isinstance(image_ref, str) or not re.fullmatch(
                re.escape(self.prefix) + r"/img_[0-9a-f]{32}\.(?:jpg|png|webp)", image_ref):
            raise RecognitionPermanentError("IMAGE_REF_INVALID")
        try:
            path = (self.root / image_ref).resolve()
        except (OSError, RuntimeError):
            raise RecognitionPermanentError("IMAGE_REF_INVALID") from None
        if not path.is_relative_to(self.root) or not path.parent.is_relative_to(self.root / self.prefix):
            raise RecognitionPermanentError("IMAGE_REF_INVALID")
        return path

    def resolve(self, image_ref):
        path = self.path_for(image_ref)
        try:
            with path.open("rb") as source:
                raw = source.read(self.limits.max_bytes + 1)
        except (OSError, ValueError):
            raise RecognitionPermanentError("IMAGE_UNAVAILABLE") from None
        if len(raw) > self.limits.max_bytes:
            raise RecognitionPermanentError("IMAGE_TOO_LARGE")
        return raw


def preprocess_image(raw: bytes, limits=None) -> PreparedImage:
    limits = limits or ImageLimits.from_env()
    if not isinstance(raw, bytes) or not raw:
        raise RecognitionPermanentError("IMAGE_CORRUPT")
    if len(raw) > limits.max_bytes:
        raise RecognitionPermanentError("IMAGE_TOO_LARGE")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(raw)) as image:
                if image.format not in {"JPEG", "PNG", "WEBP"}:
                    raise RecognitionPermanentError("IMAGE_UNSUPPORTED")
                if image.width * image.height > limits.max_pixels:
                    raise RecognitionPermanentError("IMAGE_PIXELS_EXCEEDED")
                image.verify()
            with Image.open(BytesIO(raw)) as image:
                clean = ImageOps.exif_transpose(image).convert("RGB")
                clean.thumbnail((limits.max_side, limits.max_side))
                output = BytesIO()
                clean.save(output, "JPEG", quality=90, exif=b"")
                return PreparedImage(output.getvalue(), "image/jpeg", sha256(raw).hexdigest(), *clean.size)
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise RecognitionPermanentError("IMAGE_PIXELS_EXCEEDED") from None
    except UnidentifiedImageError:
        # Recognize HEIF family headers without attempting an unsupported decoder.
        code = "IMAGE_UNSUPPORTED" if b"ftyp" in raw[:16] else "IMAGE_CORRUPT"
        raise RecognitionPermanentError(code) from None
    except (OSError, ValueError, SyntaxError):
        raise RecognitionPermanentError("IMAGE_CORRUPT") from None


class DevelopmentImageStore(StoredImageResolver):
    """Private per-session store. CLI/UI save then pass image_ref, never bytes."""
    prefix = "recognition"

    def save(self, raw):
        preprocess_image(raw, self.limits)
        ref = f"recognition/img_{uuid4().hex}.jpg"
        path = self.path_for(ref)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('xb') as output:
            output.write(raw)
        return ref

    def cleanup(self, *, ttl_seconds=86400):
        if ttl_seconds < 1:
            raise RecognitionPermanentError('CONFIGURATION_ERROR')
        directory=self.root/self.prefix
        removed=0
        if directory.is_dir():
            for item in directory.glob('img_*.jpg'):
                try:
                    path=self.path_for(self.prefix+'/'+item.name)
                    if path.stat().st_mtime < time()-ttl_seconds:
                        path.unlink();removed+=1
                except (OSError,RecognitionPermanentError):
                    continue
        return removed

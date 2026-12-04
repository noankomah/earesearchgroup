"""Bounded, metadata-free WebP uploads for the private plant gallery."""
import io
import math
import warnings
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from PIL import Image, ImageOps, UnidentifiedImageError


MAX_PLANT_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_PLANT_IMAGE_PIXELS = 30_000_000
MAX_PLANT_IMAGE_EDGE = 1600
MAX_PLANT_IMAGE_BYTES = 1_000_000
PLANT_IMAGE_FORMATS = frozenset({"JPEG", "PNG", "WEBP", "GIF", "TIFF", "BMP"})


def _check_dimensions(image):
    if image.width < 1 or image.height < 1 or image.width * image.height > MAX_PLANT_IMAGE_PIXELS:
        raise ValidationError("Choose an image with no more than 30 million pixels.")


def _encode_bounded_webp(image):
    """Prefer detail, then reduce dimensions until the stored image fits."""
    working = image
    while True:
        for quality in (82, 74, 66, 58):
            output = io.BytesIO()
            working.save(output, format="WEBP", quality=quality, method=4)
            encoded = output.getvalue()
            if len(encoded) <= MAX_PLANT_IMAGE_BYTES:
                return encoded
        if working.size == (1, 1):
            raise ValidationError("This image could not be prepared. Please choose another image.")
        # Alpha channels may stay large even at lower photographic quality.
        # Estimate the required area, with a small margin for encoder overhead.
        scale = min(0.85, max(0.5, math.sqrt(MAX_PLANT_IMAGE_BYTES / len(encoded)) * 0.95))
        size = (max(1, int(working.width * scale)), max(1, int(working.height * scale)))
        # Always resample the original decoded image, avoiding repeated losses.
        working = image.resize(size, Image.Resampling.LANCZOS)


def prepare_plant_image(upload):
    """Validate an upload and return a small WebP ready for private storage.

    The original stream is left open and its position restored. No storage writes
    happen here, so callers can validate an entire gallery before saving records.
    """
    if getattr(upload, "size", 0) > MAX_PLANT_UPLOAD_BYTES:
        raise ValidationError("Maximum plant image upload size is 10 MB.")

    previous_position = None
    try:
        previous_position = upload.tell()
        upload.seek(0)
        source = upload.read(MAX_PLANT_UPLOAD_BYTES + 1)
    except (AttributeError, OSError, ValueError) as error:
        raise ValidationError("The image could not be read. Please choose it again.") from error
    finally:
        if previous_position is not None:
            try:
                upload.seek(previous_position)
            except (AttributeError, OSError, ValueError):
                pass
    if len(source) > MAX_PLANT_UPLOAD_BYTES:
        raise ValidationError("Maximum plant image upload size is 10 MB.")
    if getattr(upload, "_plant_image_prepared", False) and len(source) <= MAX_PLANT_IMAGE_BYTES:
        return upload

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(source)) as candidate:
                if candidate.format not in PLANT_IMAGE_FORMATS:
                    raise ValidationError("Choose a JPEG, PNG, WebP, GIF, TIFF or BMP image.")
                _check_dimensions(candidate)
                candidate.verify()
            # Reopen after verify(), which deliberately invalidates its decoder.
            with Image.open(io.BytesIO(source)) as original:
                _check_dimensions(original)
                original.seek(0)
                image = ImageOps.exif_transpose(original)
                has_alpha = image.mode in {"RGBA", "LA"} or "transparency" in image.info
                image = image.convert("RGBA" if has_alpha else "RGB")
                image.thumbnail((MAX_PLANT_IMAGE_EDGE, MAX_PLANT_IMAGE_EDGE), Image.Resampling.LANCZOS)
                image.info.clear()
                encoded = _encode_bounded_webp(image)
    except ValidationError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
        raise ValidationError("Choose a smaller image with no more than 30 million pixels.") from error
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, EOFError) as error:
        raise ValidationError("This image could not be processed. Choose a valid photograph or image.") from error

    prepared = ContentFile(encoded, name=f"{uuid4().hex}.webp")
    prepared.content_type = "image/webp"
    # The model save hook may receive an upload already prepared by a batch form.
    # Avoid another lossy encode in that case.
    prepared._plant_image_prepared = True
    return prepared

"""Content-verified screenshot uploads, normalized before private storage."""

from io import BytesIO
import secrets
import warnings

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from PIL import Image, UnidentifiedImageError


def validate_image(upload):
    """Decode PNG/JPEG and re-encode pixels, stripping filenames and metadata."""
    maximum = getattr(settings, "MAX_UPLOAD_BYTES", 10 * 1024 * 1024)
    pixel_limit = getattr(settings, "MAX_IMAGE_PIXELS", 24_000_000)
    if getattr(upload, "size", 0) > maximum:
        raise ValidationError(f"Screenshot exceeds the {maximum // (1024 * 1024)} MB upload limit.")
    try:
        upload.seek(0)
        content = upload.read(maximum + 1)
    except (AttributeError, OSError):
        raise ValidationError("Unable to read the uploaded screenshot.")
    if not content or len(content) > maximum:
        raise ValidationError("Screenshot is empty or exceeds the configured upload limit.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(content)) as original:
                if original.format not in {"PNG", "JPEG"}:
                    raise ValidationError("Only PNG and JPEG screenshots are accepted.")
                if original.width * original.height > pixel_limit:
                    raise ValidationError("Screenshot dimensions exceed the configured pixel limit.")
                if getattr(original, "n_frames", 1) != 1:
                    raise ValidationError("Animated screenshots are not accepted.")
                original.load()
                output = BytesIO()
                if original.format == "JPEG":
                    original.convert("RGB").save(output, format="JPEG", quality=90, optimize=True)
                    extension = "jpg"
                else:
                    mode = "RGBA" if "A" in original.getbands() or "transparency" in original.info else "RGB"
                    original.convert(mode).save(output, format="PNG", optimize=True)
                    extension = "png"
    except ValidationError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise ValidationError("The upload is not a valid, safely decodable PNG/JPEG screenshot.")
    normalized = output.getvalue()
    if len(normalized) > maximum:
        raise ValidationError("The decoded screenshot exceeds the configured upload limit.")
    return ContentFile(normalized, name=f"{secrets.token_hex(20)}.{extension}")

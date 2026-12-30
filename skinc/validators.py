import warnings

from django.core.exceptions import ValidationError
from PIL import Image, UnidentifiedImageError


MAX_IMAGE_SIZE = 5 * 1024 * 1024  # 5 MB
MAX_IMAGE_WIDTH = 4096
MAX_IMAGE_HEIGHT = 4096
ALLOWED_IMAGE_FORMATS = {"JPEG", "PNG", "WEBP"}


def validate_uploaded_image(uploaded_file):
    if uploaded_file.size > MAX_IMAGE_SIZE:
        raise ValidationError("Image size cannot exceed 5 MB.")

    try:
        uploaded_file.seek(0)

        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)

            with Image.open(uploaded_file) as image:
                if image.format not in ALLOWED_IMAGE_FORMATS:
                    raise ValidationError(
                        "Only JPEG, PNG and WebP images are allowed."
                    )

                image.verify()

            uploaded_file.seek(0)

            with Image.open(uploaded_file) as image:
                width, height = image.size

                if width > MAX_IMAGE_WIDTH or height > MAX_IMAGE_HEIGHT:
                    raise ValidationError(
                        "Image dimensions cannot exceed 4096x4096 pixels."
                    )

    except ValidationError:
        raise

    except (
        UnidentifiedImageError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
        OSError,
        ValueError,
        SyntaxError,
    ):
        raise ValidationError("The uploaded file is not a valid image.")

    finally:
        uploaded_file.seek(0)

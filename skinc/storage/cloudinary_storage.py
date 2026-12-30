from pathlib import Path
from io import BytesIO
import warnings

import cloudinary.api
import cloudinary.uploader
from cloudinary.utils import cloudinary_url
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.storage import Storage
from PIL import Image, ImageOps, UnidentifiedImageError

from skinc.validators import MAX_IMAGE_SIZE, MAX_IMAGE_WIDTH, MAX_IMAGE_HEIGHT, ALLOWED_IMAGE_FORMATS


class CloudinaryMediaStorage(Storage):
    """Django storage backend for Cloudinary image uploads."""

    def _public_id(self, name):
        return Path(name).with_suffix("").as_posix()
    
    def _validate_image(self, content):
        if content.size > MAX_IMAGE_SIZE:
            raise ValidationError("Image size cannot exceed 5 MB.")

        try:
            content.seek(0)

            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)

                with Image.open(content) as image:
                    image_format = image.format
                    if image_format not in ALLOWED_IMAGE_FORMATS:
                        raise ValidationError(
                            "Only JPEG, PNG and WebP images are allowed."
                        )
                    
                    extension = Path(content.name).suffix.lower().lstrip(".")
                    expected_extensions = {
                        "JPEG": ["jpg", "jpeg"],
                        "PNG": ["png"],
                        "WEBP": ["webp"],
                    }
                    
                    if extension not in expected_extensions[image_format]:
                        raise ValidationError(
                            f"File extension '{extension}' does not match image format '{image_format}'."
                        )
                    
                    image.verify()

                content.seek(0)

                with Image.open(content) as image:
                    width, height = image.size

                    if width > MAX_IMAGE_WIDTH or height > MAX_IMAGE_HEIGHT:
                        raise ValidationError(
                            "Image dimensions cannot exceed 4096x4096 pixels."
                        )
                    
                    image.load()  # Ensure the image is fully loaded to catch any potential errors
                    image = ImageOps.exif_transpose(image)  # Correct orientation based on EXIF data
                    output = BytesIO()
                    
                    if image_format == "JPEG":
                        if image.mode not in ("RGB", "L"):
                            has_transparency = "A" in image.getbands() or "transparency" in image.info
                            if has_transparency:
                                rgba_image = image.convert("RGBA")
                                background = Image.new("RGB", rgba_image.size, (255, 255, 255))
                                background.paste(rgba_image, mask=rgba_image.getchannel("A"))
                                image = background
                            else:
                                image = image.convert("RGB")
                        image.save(output, format="JPEG", quality=90, optimize=True)
                    
                    elif image_format == "PNG":
                        image.save(output, format="PNG", optimize=True)
                    
                    else:  # For WEBP
                        image.save(output, format="WEBP", quality=90, method=6)
                    
                    if output.tell() > MAX_IMAGE_SIZE:
                        raise ValidationError("Image size cannot exceed 5 MB after processing.")
                    
                    output.seek(0)
                    return ContentFile(output.read(), name=content.name)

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
            content.seek(0)

    def _save(self, name, content):
        path = Path(name)
        public_id = self._public_id(name)

        processed_content = self._validate_image(content)
            
        upload_options = {
            "public_id": public_id,
            "overwrite": True,
            "resource_type": "image",
        }
        
        asset_folder = path.parent.as_posix()
        
        if asset_folder != ".":
            upload_options["asset_folder"] = asset_folder

        cloudinary.uploader.upload(processed_content, **upload_options)

        return name

    def _open(self, name, mode="rb"):
        raise NotImplementedError(
            "CloudinaryMediaStorage does not support opening remote files."
        )

    def url(self, name):
        public_id = self._public_id(name)
        extension = Path(name).suffix.lower().lstrip(".")

        # The existing default_profile.png file is actually a JPEG.
        if name == "default_profile.png":
            extension = "jpg"
        elif extension == "jpeg":
            extension = "jpg"

        url, _ = cloudinary_url(
            public_id,
            format=extension or None,
            resource_type="image",
            secure=True,
        )

        return url

    def exists(self, name):
        from cloudinary.exceptions import NotFound

        try:
            cloudinary.api.resource(
                self._public_id(name),
                resource_type="image",
            )
            return True
        except NotFound:
            return False

    def delete(self, name):
        cloudinary.uploader.destroy(
            self._public_id(name),
            resource_type="image",
        )

    def size(self, name):
        resource = cloudinary.api.resource(
            self._public_id(name),
            resource_type="image",
        )
        return resource["bytes"]

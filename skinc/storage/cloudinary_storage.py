from pathlib import Path

import cloudinary.api
import cloudinary.uploader
from cloudinary.utils import cloudinary_url
from django.core.files.storage import Storage


class CloudinaryMediaStorage(Storage):
    """Django storage backend for Cloudinary image uploads."""

    def _public_id(self, name):
        return Path(name).with_suffix("").as_posix()

    def _save(self, name, content):
        path = Path(name)
        public_id = self._public_id(name)

        if hasattr(content, "seek"):
            content.seek(0)
            
        upload_options = {
            "public_id": public_id,
            "overwrite": True,
            "resource_type": "image",
        }
        
        asset_folder = path.parent.as_posix()
        
        if asset_folder != ".":
            upload_options["asset_folder"] = asset_folder

        cloudinary.uploader.upload(content, **upload_options)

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

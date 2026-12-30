import io
from unittest.mock import patch

from PIL import Image

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase

from skinc.storage.cloudinary_storage import CloudinaryMediaStorage


class CloudinaryMediaStorageTests(SimpleTestCase):

    @staticmethod
    def create_image(format="JPEG", size=(100, 100), mode="RGB"):
        image = Image.new(mode, size, color="red")
        image_io = io.BytesIO()
        image.save(image_io, format=format)

        return SimpleUploadedFile(
            name=f"test.{format.lower()}",
            content=image_io.getvalue(),
            content_type=f"image/{format.lower()}",
        )

    def setUp(self):
        self.storage = CloudinaryMediaStorage()

    def test_valid_jpeg_is_processed(self):
        uploaded_file = self.create_image("JPEG")

        processed = self.storage._validate_image(uploaded_file)

        with Image.open(processed) as image:
            self.assertEqual(image.format, "JPEG")
            self.assertEqual(image.mode, "RGB")

    def test_valid_png_is_processed(self):
        uploaded_file = self.create_image("PNG")

        processed = self.storage._validate_image(uploaded_file)

        with Image.open(processed) as image:
            self.assertEqual(image.format, "PNG")

    def test_valid_webp_is_processed(self):
        uploaded_file = self.create_image("WEBP")

        processed = self.storage._validate_image(uploaded_file)

        with Image.open(processed) as image:
            self.assertEqual(image.format, "WEBP")

    def test_unsupported_format_is_rejected(self):
        uploaded_file = self.create_image("BMP")

        with self.assertRaises(ValidationError):
            self.storage._validate_image(uploaded_file)

    def test_oversized_image_is_rejected(self):
        uploaded_file = SimpleUploadedFile(
            "large.jpg",
            b"x" * (5 * 1024 * 1024 + 1),
            content_type="image/jpeg",
        )

        with self.assertRaises(ValidationError):
            self.storage._validate_image(uploaded_file)

    def test_oversized_dimensions_are_rejected(self):
        uploaded_file = self.create_image(
            "JPEG",
            size=(4097, 100),
        )

        with self.assertRaises(ValidationError):
            self.storage._validate_image(uploaded_file)

    def test_invalid_image_is_rejected(self):
        uploaded_file = SimpleUploadedFile(
            "invalid.jpg",
            b"not an image",
            content_type="image/jpeg",
        )

        with self.assertRaises(ValidationError):
            self.storage._validate_image(uploaded_file)

    @patch("skinc.storage.cloudinary_storage.cloudinary.uploader.upload")
    def test_save_uploads_processed_image_to_cloudinary(self, mock_upload):
        uploaded_file = self.create_image("JPEG")

        saved_name = self.storage._save(
            "profile_pics/test.jpg",
            uploaded_file,
        )

        self.assertEqual(saved_name, "profile_pics/test.jpg")
        mock_upload.assert_called_once()

        uploaded_content = mock_upload.call_args.args[0]

        with Image.open(uploaded_content) as image:
            self.assertEqual(image.format, "JPEG")

        upload_options = mock_upload.call_args.kwargs

        self.assertEqual(
            upload_options["public_id"],
            "profile_pics/test",
        )
        self.assertTrue(upload_options["overwrite"])
        self.assertEqual(upload_options["resource_type"], "image")
        self.assertEqual(
            upload_options["asset_folder"],
            "profile_pics",
        )
    
    def test_rgba_image_is_processed(self):
        uploaded_file = self.create_image(
            "PNG",
            mode="RGBA",
        )

        processed = self.storage._validate_image(uploaded_file)

        with Image.open(processed) as image:
            self.assertEqual(image.format, "PNG")
            self.assertEqual(image.mode, "RGBA")

    def test_palette_image_is_processed(self):
        image = Image.new("P", (100, 100))
        image.putpalette([255, 0, 0] * 256)

        image_io = io.BytesIO()
        image.save(image_io, format="PNG")

        uploaded_file = SimpleUploadedFile(
            "palette.png",
            image_io.getvalue(),
            content_type="image/png",
        )

        processed = self.storage._validate_image(uploaded_file)

        with Image.open(processed) as image:
            self.assertEqual(image.format, "PNG")
    
    def test_exif_orientation_is_applied(self):
        image = Image.new("RGB", (100, 200), color="red")
        exif = image.getexif()
        exif[274] = 6  # Rotate 90 degrees clockwise

        image_io = io.BytesIO()
        image.save(image_io, format="JPEG", exif=exif)

        uploaded_file = SimpleUploadedFile(
            "rotated.jpg",
            image_io.getvalue(),
            content_type="image/jpeg",
        )

        processed = self.storage._validate_image(uploaded_file)

        with Image.open(processed) as result:
            self.assertEqual(result.size, (200, 100))
            self.assertNotIn(274, result.getexif())
    
    def test_jpeg_with_png_extension_is_rejected(self):
        uploaded_file = self.create_image("JPEG")
        uploaded_file.name = "test.png"

        with self.assertRaises(ValidationError):
            self.storage._validate_image(uploaded_file)


    def test_png_with_jpeg_extension_is_rejected(self):
        uploaded_file = self.create_image("PNG")
        uploaded_file.name = "test.jpg"

        with self.assertRaises(ValidationError):
            self.storage._validate_image(uploaded_file)
    
    def test_transparent_palette_image_is_processed_as_jpeg(self):
        image = Image.new("P", (100, 100))
        image.putpalette([255, 0, 0] * 256)
        image.info["transparency"] = 0

        image_io = io.BytesIO()
        image.save(image_io, format="PNG")

        uploaded_file = SimpleUploadedFile(
            "transparent.jpg",
            image_io.getvalue(),
            content_type="image/jpeg",
        )

        with self.assertRaises(ValidationError):
            self.storage._validate_image(uploaded_file)

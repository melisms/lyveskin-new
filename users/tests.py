import io
import tempfile

from PIL import Image

from django.contrib.auth import get_user_model
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from users.models import UserProfile
from item.models import Item, Category

class ProfilePictureUploadTests(TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()

        self.settings_override = override_settings(
            MEDIA_ROOT=self.temp_dir.name,
            STORAGES={
                "default": {
                    "BACKEND": "django.core.files.storage.FileSystemStorage",
                },
                "staticfiles": {
                    "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
                },
            },
        )
        self.settings_override.enable()

        self.user = User.objects.create_user(
            username="testuser",
            password="TestPassword123!",
        )

        self.profile, _ = UserProfile.objects.get_or_create(user=self.user)

        self.client.login(
            username="testuser",
            password="TestPassword123!",
        )

        self.url = reverse("update_settings")

    def tearDown(self):
        self.settings_override.disable()
        self.temp_dir.cleanup()
        super().tearDown()

    @staticmethod
    def create_image(format="JPEG", size=(100, 100)):
        image = Image.new("RGB", size, color="red")
        image_io = io.BytesIO()
        image.save(image_io, format=format)

        return SimpleUploadedFile(
            name=f"test.{format.lower()}",
            content=image_io.getvalue(),
            content_type=f"image/{format.lower()}",
        )

    def upload(self, uploaded_file):
        return self.client.post(
            self.url,
            {
                "form_type": "profile_picture",
                "profile_picture": uploaded_file,
            },
        )

    def test_valid_jpeg_upload(self):
        response = self.upload(self.create_image("JPEG"))

        self.profile.refresh_from_db()

        self.assertEqual(response.status_code, 302)
        self.assertTrue(self.profile.profile_picture.name)
        self.assertNotEqual(
            self.profile.profile_picture.name,
            "default_profile.png",
        )

    def test_valid_png_upload(self):
        response = self.upload(self.create_image("PNG"))

        self.profile.refresh_from_db()

        self.assertEqual(response.status_code, 302)
        self.assertNotEqual(
            self.profile.profile_picture.name,
            "default_profile.png",
        )

    def test_valid_webp_upload(self):
        response = self.upload(self.create_image("WEBP"))

        self.profile.refresh_from_db()

        self.assertEqual(response.status_code, 302)
        self.assertNotEqual(
            self.profile.profile_picture.name,
            "default_profile.png",
        )

    def test_invalid_image_is_rejected(self):
        invalid_file = SimpleUploadedFile(
            "malicious.jpg",
            b"This is not a real image.",
            content_type="image/jpeg",
        )

        response = self.upload(invalid_file)

        self.profile.refresh_from_db()

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            self.profile.profile_picture.name,
            "default_profile.png",
        )

    def test_unsupported_format_is_rejected(self):
        response = self.upload(self.create_image("GIF"))

        self.profile.refresh_from_db()

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            self.profile.profile_picture.name,
            "default_profile.png",
        )

    def test_file_larger_than_5mb_is_rejected(self):
        large_file = SimpleUploadedFile(
            "large.jpg",
            b"x" * (5 * 1024 * 1024 + 1),
            content_type="image/jpeg",
        )

        response = self.upload(large_file)

        self.profile.refresh_from_db()

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            self.profile.profile_picture.name,
            "default_profile.png",
        )

    def test_image_exceeding_dimension_limit_is_rejected(self):
        oversized_image = self.create_image(
            "JPEG",
            size=(4097, 100),
        )

        response = self.upload(oversized_image)

        self.profile.refresh_from_db()

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            self.profile.profile_picture.name,
            "default_profile.png",
        )

    def test_invalid_upload_does_not_replace_existing_picture(self):
        self.profile.profile_picture.name = "existing-picture.jpg"
        self.profile.save(update_fields=["profile_picture"])

        invalid_file = SimpleUploadedFile(
            "invalid.jpg",
            b"Not an image",
            content_type="image/jpeg",
        )

        response = self.upload(invalid_file)

        self.profile.refresh_from_db()

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            self.profile.profile_picture.name,
            "existing-picture.jpg",
        )


class ItemImageUploadTests(TestCase):

    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="image_test_user",
            password="TestPassword123!",
        )

        self.category = Category.objects.create(
            name="Image Test Category"
        )

        self.client.force_login(self.user)

        self.url = reverse("item:new")

    @staticmethod
    def create_image(format="JPEG", size=(100, 100)):
        image = Image.new("RGB", size, color="red")
        image_io = io.BytesIO()
        image.save(image_io, format=format)

        return SimpleUploadedFile(
            name=f"test.{format.lower()}",
            content=image_io.getvalue(),
            content_type=f"image/{format.lower()}",
        )

    def upload(self, uploaded_file):
        return self.client.post(
            self.url,
            {
                "category": self.category.pk,
                "name": "Image Upload Test Item",
                "brands": "Test Brand",
                "ingredients_text": "",
                "description": "Test description",
                "skintype": "All skin types",
                "image": uploaded_file,
            },
        )

    def test_valid_jpeg_upload(self):
        response = self.upload(self.create_image("JPEG"))

        self.assertEqual(response.status_code, 302)

        item = Item.objects.get(name="Image Upload Test Item")
        self.assertTrue(item.image.name)

    def test_valid_png_upload(self):
        response = self.upload(self.create_image("PNG"))

        self.assertEqual(response.status_code, 302)

        item = Item.objects.get(name="Image Upload Test Item")
        self.assertTrue(item.image.name)

    def test_valid_webp_upload(self):
        response = self.upload(self.create_image("WEBP"))

        self.assertEqual(response.status_code, 302)

        item = Item.objects.get(name="Image Upload Test Item")
        self.assertTrue(item.image.name)

    def test_invalid_image_is_rejected(self):
        invalid_file = SimpleUploadedFile(
            "invalid.jpg",
            b"This is not an image.",
            content_type="image/jpeg",
        )

        response = self.upload(invalid_file)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            Item.objects.filter(name="Image Upload Test Item").exists()
        )

    def test_unsupported_format_is_rejected(self):
        response = self.upload(self.create_image("GIF"))

        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            Item.objects.filter(name="Image Upload Test Item").exists()
        )

    def test_file_larger_than_5mb_is_rejected(self):
        large_file = SimpleUploadedFile(
            "large.jpg",
            b"x" * (5 * 1024 * 1024 + 1),
            content_type="image/jpeg",
        )

        response = self.upload(large_file)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            Item.objects.filter(name="Image Upload Test Item").exists()
        )

    def test_image_exceeding_dimension_limit_is_rejected(self):
        oversized_image = self.create_image(
            "JPEG",
            size=(4097, 100),
        )

        response = self.upload(oversized_image)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            Item.objects.filter(name="Image Upload Test Item").exists()
        )
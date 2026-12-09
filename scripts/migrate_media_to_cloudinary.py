import os
import sys
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

load_dotenv(BASE_DIR / ".env")

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "skinc.settings")

import django
django.setup()

import cloudinary.uploader

from django.conf import settings
from item.models import Item
from users.models import UserProfile


def main():
    if not os.getenv("CLOUDINARY_URL"):
        raise RuntimeError("CLOUDINARY_URL bulunamadı.")

    files = []

    for item in Item.objects.exclude(image="").iterator():
        files.append(item.image.name)

    for profile in UserProfile.objects.exclude(profile_picture="").iterator():
        files.append(profile.profile_picture.name)

    unique_files = sorted(set(files))

    print(f"Database references: {len(files)}")
    print(f"Unique files: {len(unique_files)}")
    print("-" * 50)

    uploaded = 0
    failed = 0

    for relative_name in unique_files:
        source = (Path(settings.MEDIA_ROOT) / relative_name).resolve()

        if not source.is_file():
            print(f"MISSING: {relative_name}")
            failed += 1
            continue

        public_id = Path(relative_name).with_suffix("").as_posix()

        try:
            result = cloudinary.uploader.upload(
                str(source),
                public_id=public_id,
                overwrite=True,
                resource_type="image",
            )

            uploaded += 1
            print(f"UPLOADED: {relative_name}")
            print(f"URL: {result['secure_url']}")

        except Exception as error:
            failed += 1
            print(f"FAILED: {relative_name}")
            print(f"ERROR: {error}")

    print("\n" + "=" * 50)
    print("MIGRATION SUMMARY")
    print(f"Uploaded: {uploaded}")
    print(f"Failed: {failed}")
    print("Database records modified: 0")

    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()

import io
import random
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from PIL import Image

from .plant_images import MAX_PLANT_IMAGE_BYTES, MAX_PLANT_UPLOAD_BYTES, prepare_plant_image
from .program_models import Plant, PlantImage, Program, ResearchProject


def image_bytes(mode="RGB", size=(40, 20), color="green", image_format="PNG", **options):
    output = io.BytesIO()
    Image.new(mode, size, color).save(output, image_format, **options)
    return output.getvalue()


def noisy_image(mode, size):
    channels = len(mode)
    return Image.frombytes(mode, size, random.Random(4729).randbytes(size[0] * size[1] * channels))


class PlantImagePreparationTests(SimpleTestCase):
    def test_photo_is_webp_with_bounded_dimensions_and_aspect_ratio(self):
        source = image_bytes(size=(3200, 1600), image_format="JPEG", quality=98)
        prepared = prepare_plant_image(SimpleUploadedFile("camera.jpg", source))
        self.assertTrue(prepared.name.endswith(".webp"))
        self.assertEqual(prepared.content_type, "image/webp")
        with Image.open(prepared) as result:
            self.assertEqual(result.format, "WEBP")
            self.assertEqual(result.size, (1600, 800))
        self.assertLess(prepared.size, len(source))
        self.assertLessEqual(prepared.size, MAX_PLANT_IMAGE_BYTES)

    def test_noisy_rgb_uses_lower_quality_to_fit_without_resizing(self):
        image = noisy_image("RGB", (1600, 1000))
        initial = io.BytesIO()
        image.save(initial, "WEBP", quality=82, method=4)
        self.assertGreater(len(initial.getvalue()), MAX_PLANT_IMAGE_BYTES)
        source = io.BytesIO()
        image.save(source, "PNG")
        prepared = prepare_plant_image(SimpleUploadedFile("noisy-rgb.png", source.getvalue()))
        self.assertLessEqual(prepared.size, 1_000_000)
        with Image.open(prepared) as result:
            self.assertEqual(result.format, "WEBP")
            self.assertEqual(result.size, image.size)

    def test_noisy_alpha_image_resizes_further_when_quality_alone_cannot_fit(self):
        image = noisy_image("RGBA", (1100, 1100))
        initial = io.BytesIO()
        image.save(initial, "WEBP", quality=58, method=4)
        self.assertGreater(len(initial.getvalue()), MAX_PLANT_IMAGE_BYTES)
        source = io.BytesIO()
        image.save(source, "PNG")
        self.assertLess(len(source.getvalue()), MAX_PLANT_UPLOAD_BYTES)
        prepared = prepare_plant_image(SimpleUploadedFile("noisy-alpha.png", source.getvalue()))
        self.assertLessEqual(prepared.size, 1_000_000)
        with Image.open(prepared) as result:
            self.assertEqual(result.mode, "RGBA")
            self.assertLess(result.width, image.width)
            self.assertEqual(result.width, result.height)
            minimum_alpha, maximum_alpha = result.getchannel("A").getextrema()
            self.assertLess(minimum_alpha, 255)
            self.assertGreater(maximum_alpha, 0)

    def test_prepared_marker_and_stale_size_cannot_bypass_output_limit(self):
        prepared = prepare_plant_image(SimpleUploadedFile("plant.png", image_bytes()))
        prepared.seek(0, io.SEEK_END)
        prepared.write(b"\0" * 1_000_000)
        prepared.size = 1
        recompressed = prepare_plant_image(prepared)
        self.assertIsNot(recompressed, prepared)
        self.assertLessEqual(recompressed.size, 1_000_000)
        with Image.open(recompressed) as result:
            self.assertEqual(result.format, "WEBP")

    def test_camera_orientation_is_applied_and_metadata_removed(self):
        metadata = Image.Exif()
        metadata[274] = 6
        metadata[315] = "Private camera owner"
        source = image_bytes(size=(2400, 1200), image_format="JPEG", exif=metadata)
        prepared = prepare_plant_image(SimpleUploadedFile("camera.jpg", source))
        with Image.open(prepared) as result:
            self.assertEqual(result.size, (800, 1600))
            self.assertFalse(result.getexif())
            self.assertNotIn("icc_profile", result.info)
            self.assertNotIn("xmp", result.info)

    def test_png_transparency_survives_conversion_without_upscaling(self):
        source = image_bytes(mode="RGBA", size=(40, 20), color=(0, 128, 0, 83))
        prepared = prepare_plant_image(SimpleUploadedFile("transparent.png", source))
        with Image.open(prepared) as result:
            self.assertEqual(result.size, (40, 20))
            self.assertEqual(result.mode, "RGBA")
            self.assertEqual(result.getpixel((10, 10))[3], 83)

    def test_palette_transparency_is_preserved(self):
        output = io.BytesIO()
        image = Image.new("P", (8, 8), 0)
        image.putpalette([0, 128, 0] + [0] * 765)
        image.save(output, "PNG", transparency=0)
        prepared = prepare_plant_image(SimpleUploadedFile("palette.png", output.getvalue()))
        with Image.open(prepared) as result:
            self.assertEqual(result.getpixel((3, 3))[3], 0)

    def test_stream_position_is_restored_and_prepared_files_are_not_reencoded(self):
        upload = SimpleUploadedFile("plant.png", image_bytes())
        upload.seek(7)
        prepared = prepare_plant_image(upload)
        self.assertEqual(upload.tell(), 7)
        self.assertIs(prepare_plant_image(prepared), prepared)

    def test_sources_between_three_and_ten_megabytes_can_be_compressed(self):
        # Extra data after a valid JPEG is common with camera metadata/app data.
        source = image_bytes(image_format="JPEG") + b"\0" * (3 * 1024 * 1024)
        prepared = prepare_plant_image(SimpleUploadedFile("large-camera.jpg", source))
        self.assertLess(prepared.size, 3 * 1024 * 1024)

    def test_oversize_source_is_rejected_before_decoding(self):
        upload = SimpleUploadedFile("huge.png", b"x")
        upload.size = MAX_PLANT_UPLOAD_BYTES + 1
        with self.assertRaisesMessage(ValidationError, "10 MB"):
            prepare_plant_image(upload)

    def test_declared_file_size_cannot_bypass_read_limit(self):
        upload = SimpleUploadedFile("huge.png", b"x" * (MAX_PLANT_UPLOAD_BYTES + 1))
        upload.size = 1
        with self.assertRaisesMessage(ValidationError, "10 MB"):
            prepare_plant_image(upload)

    def test_invalid_or_unsupported_image_is_rejected(self):
        output = io.BytesIO()
        Image.new("RGB", (32, 32), "green").save(output, "ICO")
        for name, content in [("bad.png", b"invalid"), ("vector.svg", b"<svg/>"), ("icon.ico", output.getvalue())]:
            with self.subTest(name=name), self.assertRaises(ValidationError):
                prepare_plant_image(SimpleUploadedFile(name, content))

    def test_pixel_limit_and_pillow_decompression_bombs_are_rejected(self):
        upload = SimpleUploadedFile("photo.png", image_bytes(size=(20, 20)))
        with patch("website.plant_images.MAX_PLANT_IMAGE_PIXELS", 300):
            with self.assertRaisesMessage(ValidationError, "30 million pixels"):
                prepare_plant_image(upload)
        with patch("PIL.Image.MAX_IMAGE_PIXELS", 100):
            with self.assertRaisesMessage(ValidationError, "smaller image"):
                prepare_plant_image(upload)


class PlantImageStorageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        program = Program.objects.create(title="Community Research", slug="community-research")
        project = ResearchProject.objects.create(program=program, title="Plants", slug="plants", kind="plant_repository")
        cls.plant = Plant.objects.create(project=project, slug="plant", common_name="Plant")

    def setUp(self):
        self.media = tempfile.TemporaryDirectory()
        self.addCleanup(self.media.cleanup)
        setting = override_settings(MEDIA_ROOT=self.media.name)
        setting.enable()
        self.addCleanup(setting.disable)

    def test_new_and_replacement_images_use_private_uuid_webp_paths(self):
        record = PlantImage.objects.create(plant=self.plant, image=SimpleUploadedFile("original.png", image_bytes()))
        first_path = record.image.name
        self.assertRegex(first_path, r"^research/plants/[0-9a-f]{32}\.webp$")
        with Image.open(record.image.path) as stored:
            self.assertEqual(stored.format, "WEBP")
        record.image = SimpleUploadedFile("replacement.jpg", image_bytes(image_format="JPEG"))
        record.save()
        self.assertNotEqual(record.image.name, first_path)
        self.assertTrue(Path(self.media.name, first_path).exists())
        with Image.open(record.image.path) as stored:
            self.assertEqual(stored.format, "WEBP")

    def test_saving_metadata_does_not_change_existing_committed_file(self):
        source = image_bytes()
        record = PlantImage(plant=self.plant)
        record.image.save("existing.png", ContentFile(source), save=False)
        record.save()
        original_name = record.image.name
        original_bytes = Path(record.image.path).read_bytes()
        record.caption = "An updated caption"
        record.save(update_fields=["caption"])
        record.refresh_from_db()
        self.assertEqual(record.image.name, original_name)
        self.assertEqual(Path(record.image.path).read_bytes(), original_bytes)
        self.assertEqual(original_bytes, source)

    def test_invalid_upload_does_not_write_a_record_or_file(self):
        with self.assertRaises(ValidationError):
            PlantImage.objects.create(plant=self.plant, image=SimpleUploadedFile("not-image.png", b"invalid"))
        self.assertFalse(PlantImage.objects.exists())
        self.assertFalse(list(Path(self.media.name).rglob("*")))

    def test_unachievable_output_limit_fails_without_record_or_storage_write(self):
        with patch("website.plant_images.MAX_PLANT_IMAGE_BYTES", 1):
            with self.assertRaisesMessage(ValidationError, "could not be prepared"):
                PlantImage.objects.create(plant=self.plant, image=SimpleUploadedFile("photo.png", image_bytes()))
        self.assertFalse(PlantImage.objects.exists())
        self.assertFalse(list(Path(self.media.name).rglob("*")))

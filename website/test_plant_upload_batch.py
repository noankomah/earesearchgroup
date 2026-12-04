import io
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from PIL import Image

from .program_models import Plant, PlantImage, PlantRevision, Program, ResearchProject


@override_settings(SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False)
class PlantUploadBatchTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.administrator = get_user_model().objects.create_superuser("plant-batch-editor", "batch@example.org", password=None)
        program = Program.objects.create(title="Community Research", slug="community-research", is_published=True)
        cls.project = ResearchProject.objects.create(program=program, title="Plant repository", slug="plants", kind="plant_repository", is_published=True)

    def setUp(self):
        self.media = tempfile.TemporaryDirectory()
        self.addCleanup(self.media.cleanup)
        setting = override_settings(MEDIA_ROOT=self.media.name)
        setting.enable()
        self.addCleanup(setting.disable)
        self.client.force_login(self.administrator)

    def image(self, name="plant.png"):
        output = io.BytesIO()
        Image.new("RGB", (20, 10), "green").save(output, "PNG")
        return SimpleUploadedFile(name, output.getvalue(), content_type="image/png")

    def data(self, **extra):
        result = {"project": self.project.pk, "common_name": "New batch plant", "order": 0,
                  "images-TOTAL_FORMS": 0, "images-INITIAL_FORMS": 0,
                  "images-MIN_NUM_FORMS": 0, "images-MAX_NUM_FORMS": 1000}
        result.update(extra)
        return result

    def create_url(self):
        return reverse("team-plant-create", args=[self.project.pk])

    def assert_no_stored_changes(self):
        self.assertFalse(PlantRevision.objects.exists())
        self.assertFalse(PlantImage.objects.exists())
        self.assertFalse([path for path in Path(self.media.name).rglob("*") if path.is_file()])

    def assert_rejected_before_decoding(self, data, expected_message):
        # Both the public batch field and older inline image fields must be
        # bounded before either form validation or template rendering decodes.
        with patch("website.program_views.prepare_plant_image", side_effect=AssertionError("Batch decoded before limits")) as batch_prepare, \
                patch("website.program_forms.prepare_plant_image", side_effect=AssertionError("Inline decoded before limits")) as inline_prepare, \
                patch("PIL.Image.open", side_effect=AssertionError("Image decoded before limits")) as decoder:
            response = self.client.post(self.create_url(), data)
            self.assertEqual(response.status_code, 200)
            errors = response.context["upload_errors"]
            self.assertTrue(any(expected_message in error for error in errors), errors)
            batch_prepare.assert_not_called()
            inline_prepare.assert_not_called()
            decoder.assert_not_called()
        self.assertFalse(Plant.objects.exists())
        self.assert_no_stored_changes()

    def test_count_limit_includes_multiple_uploads_and_legacy_inline_fields(self):
        data = self.data(**{"images-TOTAL_FORMS": 1, "images-0-image": self.image("legacy.png"),
                            "images-0-order": 0,
                            "plant_images": [self.image(f"new-{index}.png") for index in range(20)]})
        self.assert_rejected_before_decoding(data, "20 new images")

    def test_count_limit_also_covers_legacy_only_and_repeated_legacy_field_uploads(self):
        for repeated_field in [False, True]:
            with self.subTest(repeated_field=repeated_field):
                data = self.data(**{"images-TOTAL_FORMS": 1 if repeated_field else 21})
                if repeated_field:
                    data["images-0-image"] = [self.image(f"legacy-{index}.png") for index in range(21)]
                    data["images-0-order"] = 0
                else:
                    for index in range(21):
                        data[f"images-{index}-image"] = self.image(f"legacy-{index}.png")
                        data[f"images-{index}-order"] = index
                self.assert_rejected_before_decoding(data, "20 new images")

    def test_combined_25mb_limit_counts_both_batch_and_legacy_fields_before_decoding(self):
        # Each source is below the individual 10 MB cap; together they exceed
        # the per-request bound. Real bytes exercise multipart upload sizes.
        payload = b"x" * (9 * 1024 * 1024)
        uploads = [SimpleUploadedFile(f"large-{index}.png", payload, content_type="image/png") for index in range(3)]
        data = self.data(**{"images-TOTAL_FORMS": 1, "images-0-image": uploads[0], "images-0-order": 0,
                            "plant_images": uploads[1:]})
        self.assert_rejected_before_decoding(data, "25 MB")

    def test_malformed_last_image_rejects_complete_mixed_batch_without_writing(self):
        data = self.data(**{"images-TOTAL_FORMS": 1, "images-0-image": self.image("legacy-valid.png"), "images-0-order": 0,
                            "plant_images": [self.image("first-valid.png"), self.image("second-valid.png"),
                                             SimpleUploadedFile("last-invalid.png", b"not an image", content_type="image/png")]})
        response = self.client.post(self.create_url(), data)
        self.assertContains(response, "last-invalid.png")
        self.assertFalse(Plant.objects.exists())
        self.assert_no_stored_changes()

    def test_invalid_image_batch_does_not_change_existing_live_plant_or_create_revision(self):
        plant = Plant.objects.create(project=self.project, common_name="Existing live plant", slug="existing", is_published=True)
        response = self.client.post(reverse("team-plant-edit", args=[plant.pk]), self.data(
            common_name="Unwanted update", plant_images=[self.image(), SimpleUploadedFile("broken.png", b"invalid")]))
        self.assertContains(response, "broken.png")
        plant.refresh_from_db()
        self.assertEqual(plant.common_name, "Existing live plant")
        self.assertTrue(plant.is_published)
        self.assert_no_stored_changes()

    def test_valid_multiple_files_save_together_as_private_pending_webp_images(self):
        response = self.client.post(self.create_url(), self.data(plant_images=[self.image("first.png"), self.image("second.png")]))
        self.assertEqual(response.status_code, 302)
        plant = Plant.objects.get(common_name="New batch plant")
        revision = PlantRevision.objects.get(plant=plant)
        self.assertFalse(plant.is_published)
        photos = list(plant.images.all())
        self.assertEqual(len(photos), 2)
        for photo in photos:
            self.assertEqual(photo.revision_id, revision.pk)
            self.assertTrue(photo.image.name.endswith(".webp"))
            with Image.open(photo.image.path) as stored:
                self.assertEqual(stored.format, "WEBP")
            self.assertEqual(Client().get(photo.get_absolute_url()).status_code, 404)

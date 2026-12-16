"""Plant details and total gallery limits survive saving and publication."""
import io
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from .plant_images import prepare_plant_image
from .program_forms import PlantForm
from .program_models import Plant, PlantImage, PlantRevision, Program, ResearchProject
from .program_views import pending_gallery, staged_plant


@override_settings(SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False)
class PlantDetailsAndGalleryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_superuser("plant-details-admin", "admin@example.org", password=None)
        cls.program = Program.objects.create(title="Community Research", slug="community-research", is_published=True)
        cls.project = ResearchProject.objects.create(program=cls.program, title="Plant repository", slug="plants", kind="plant_repository", is_published=True)

    def setUp(self):
        self.media = tempfile.TemporaryDirectory()
        self.addCleanup(self.media.cleanup)
        setting = override_settings(MEDIA_ROOT=self.media.name)
        setting.enable()
        self.addCleanup(setting.disable)
        self.client.force_login(self.user)

    def plant(self, **extra):
        return Plant.objects.create(project=self.project, common_name="Plant", slug="plant", **extra)

    def image(self, name="plant.png"):
        output = io.BytesIO()
        Image.new("RGB", (20, 40), "green").save(output, "PNG")
        return SimpleUploadedFile(name, output.getvalue(), content_type="image/png")

    def data(self, **extra):
        result = {"project": self.project.pk, "common_name": "Revised plant", "botanical_name": "Example specimen", "order": 0,
                  "images-TOTAL_FORMS": 0, "images-INITIAL_FORMS": 0,
                  "images-MIN_NUM_FORMS": 0, "images-MAX_NUM_FORMS": 1000}
        result.update(extra)
        return result

    def edit(self, plant, **data):
        return self.client.post(reverse("team-plant-edit", args=[plant.pk]), self.data(**data))

    def publish(self):
        return self.client.post(reverse("team-project-publish-all", args=[self.project.pk]))

    def gallery(self, plant, count=3, revision=None):
        return [PlantImage.objects.create(plant=plant, revision=revision, image_path=f"/static/plant-{index}.png", order=index) for index in range(count)]

    def test_input_labels_meanings_and_order_hide_historical_safety_field(self):
        form = PlantForm(instance=Plant(project=self.project), projects=ResearchProject.objects.all())
        fields = list(form.fields)
        self.assertEqual(form.fields["description"].label, "Physical description")
        self.assertEqual(form.fields["documented_uses"].label, "Medicinal uses")
        self.assertIn("verify", form.fields["references"].help_text)
        self.assertNotIn("safety_notes", fields)
        self.assertEqual(fields[fields.index("family"):fields.index("references") + 1], ["family", "habitat", "description", "documented_uses", "cultivation", "preparation", "references"])

    def test_new_fields_stay_pending_until_publish_and_historical_safety_is_retained(self):
        plant = self.plant(is_published=True, cultivation="Approved cultivation", preparation="Approved preparation", safety_notes="Historical safety information")
        revision = PlantRevision.objects.create(plant=plant, data={"safety_notes": "Saved historical safety revision"})
        response = self.edit(plant, description="Leaves and yellow flowers", documented_uses="A documented medicinal use", habitat="Coastal woodland", cultivation="<p>Updated cultivation</p>", preparation="<p>Updated preparation</p>", references="https://example.org/verified-source", safety_notes="Forged replacement")
        self.assertEqual(response.status_code, 302)
        plant.refresh_from_db()
        self.assertEqual(plant.cultivation, "Approved cultivation")
        self.assertEqual(plant.preparation, "Approved preparation")
        self.assertEqual(plant.safety_notes, "Historical safety information")
        revision.refresh_from_db()
        preview = staged_plant(plant, revision)
        self.assertEqual(preview.cultivation, "<p>Updated cultivation</p>")
        self.assertEqual(preview.preparation, "<p>Updated preparation</p>")
        self.assertEqual(preview.safety_notes, "Saved historical safety revision")
        self.assertEqual(self.publish().status_code, 302)
        plant.refresh_from_db()
        self.assertEqual(plant.cultivation, "<p>Updated cultivation</p>")
        self.assertEqual(plant.preparation, "<p>Updated preparation</p>")
        self.assertEqual(plant.safety_notes, "Saved historical safety revision")
        self.assertFalse(PlantRevision.objects.filter(plant=plant).exists())

    def test_new_plant_accepts_three_images_and_rejects_four_before_storage(self):
        create = reverse("team-plant-create", args=[self.project.pk])
        response = self.client.post(create, self.data(plant_images=[self.image(f"photo-{index}.png") for index in range(4)]))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(any("up to 3 images" in error for error in response.context["upload_errors"]))
        self.assertFalse(Plant.objects.exists())
        self.assertFalse(list(Path(self.media.name).rglob("*.webp")))
        response = self.client.post(create, self.data(plant_images=[self.image(f"photo-{index}.png") for index in range(3)], cultivation="Cultivation", preparation="Preparation"))
        self.assertEqual(response.status_code, 302)
        plant = Plant.objects.get()
        revision = plant.pending_revision
        self.assertEqual(pending_gallery(plant, revision).count(), 3)
        self.assertEqual(revision.data["cultivation"], "Cultivation")
        self.assertEqual(revision.data["preparation"], "Preparation")

    def test_omitting_existing_image_forms_does_not_bypass_total_limit(self):
        plant = self.plant(is_published=True)
        photos = self.gallery(plant)
        response = self.edit(plant, plant_images=[self.image()])
        self.assertEqual(response.status_code, 200)
        self.assertTrue(any("up to 3 images" in error for error in response.context["upload_errors"]))
        self.assertEqual(set(plant.images.values_list("pk", flat=True)), {photo.pk for photo in photos})
        self.assertFalse(PlantRevision.objects.exists())
        self.assertFalse(list(Path(self.media.name).rglob("*.webp")))

    def test_limit_counts_pending_photos_and_deletions_across_repeated_saves(self):
        plant = self.plant(is_published=True)
        photos = self.gallery(plant, 2)
        revision = PlantRevision.objects.create(plant=plant, data={"_delete_image_ids": [photos[0].pk]})
        self.gallery(plant, 1, revision)
        response = self.edit(plant, plant_images=[self.image("third.png")])
        self.assertEqual(response.status_code, 302)
        revision.refresh_from_db()
        self.assertEqual(pending_gallery(plant, revision).count(), 3)
        before = set(plant.images.values_list("pk", flat=True))
        response = self.edit(plant, plant_images=[self.image("fourth.png")])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(plant.images.values_list("pk", flat=True)), before)
        self.assertTrue(PlantImage.objects.filter(pk=photos[0].pk).exists())
        self.assertEqual(self.publish().status_code, 302)
        self.assertEqual(plant.images.filter(revision__isnull=True).count(), 3)
        self.assertFalse(PlantImage.objects.filter(pk=photos[0].pk).exists())

    def test_explicit_removal_makes_room_without_altering_live_gallery_until_publication(self):
        plant = self.plant(is_published=True)
        photos = self.gallery(plant)
        response = self.edit(plant, **{"images-TOTAL_FORMS": 1, "images-INITIAL_FORMS": 1,
            "images-0-id": photos[0].pk, "images-0-order": 0, "images-0-DELETE": "on", "plant_images": [self.image()]})
        self.assertEqual(response.status_code, 302)
        revision = plant.pending_revision
        self.assertEqual(pending_gallery(plant, revision).count(), 3)
        self.assertEqual(plant.images.filter(revision__isnull=True).count(), 3)
        self.assertTrue(PlantImage.objects.filter(pk=photos[0].pk).exists())

    def test_replacement_uses_existing_slot(self):
        plant = self.plant(is_published=True)
        photos = self.gallery(plant)
        response = self.edit(plant, **{"images-TOTAL_FORMS": 1, "images-INITIAL_FORMS": 1,
            "images-0-id": photos[0].pk, "images-0-order": 0, "images-0-image": self.image()})
        self.assertEqual(response.status_code, 302)
        revision = plant.pending_revision
        self.assertEqual(pending_gallery(plant, revision).count(), 3)
        self.assertTrue(PlantImage.objects.filter(pk=photos[0].pk, revision__isnull=True).exists())

    def test_duplicate_deletion_ids_cannot_release_the_same_gallery_slot_twice(self):
        plant = self.plant(is_published=True)
        photos = self.gallery(plant)
        response = self.edit(plant, **{"images-TOTAL_FORMS": 2, "images-INITIAL_FORMS": 2,
            "images-0-id": photos[0].pk, "images-0-order": 0, "images-0-DELETE": "on",
            "images-1-id": photos[0].pk, "images-1-order": 0, "images-1-DELETE": "on",
            "plant_images": [self.image("one.png"), self.image("two.png")]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(plant.images.values_list("pk", flat=True)), {photo.pk for photo in photos})
        self.assertFalse(PlantRevision.objects.exists())
        self.assertFalse(list(Path(self.media.name).rglob("*.webp")))

    def test_stale_form_cannot_restore_a_photo_removed_by_another_saved_revision(self):
        plant = self.plant(is_published=True)
        photos = self.gallery(plant, 2)
        revision = PlantRevision.objects.create(plant=plant, data={})
        def concurrent_remove(upload):
            revision.data = {"_delete_image_ids": [photos[0].pk]}
            revision.save(update_fields=["data"])
            return prepare_plant_image(upload)
        with patch("website.program_views.prepare_plant_image", side_effect=concurrent_remove):
            response = self.edit(plant, **{"images-TOTAL_FORMS": 1, "images-INITIAL_FORMS": 1,
                "images-0-id": photos[0].pk, "images-0-order": 0, "images-0-image_path": photos[0].image_path,
                "plant_images": [self.image()]})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(any("photos have changed" in error for error in response.context["upload_errors"]))
        revision.refresh_from_db()
        self.assertEqual(revision.data["_delete_image_ids"], [photos[0].pk])
        self.assertEqual(plant.images.count(), 2)
        self.assertFalse(list(Path(self.media.name).rglob("*.webp")))

    def test_gallery_is_rechecked_if_another_editor_adds_a_photo_during_validation(self):
        plant = self.plant(is_published=True)
        self.gallery(plant, 2)
        revision = PlantRevision.objects.create(plant=plant, data={})
        def concurrent_add(upload):
            PlantImage.objects.create(plant=plant, revision=revision, image_path="/static/concurrently-added.png")
            return prepare_plant_image(upload)
        with patch("website.program_views.prepare_plant_image", side_effect=concurrent_add):
            response = self.edit(plant, plant_images=[self.image()])
        self.assertEqual(response.status_code, 200)
        self.assertTrue(any("up to 3 images" in error for error in response.context["upload_errors"]))
        self.assertEqual(pending_gallery(plant, revision).count(), 3)
        self.assertFalse(list(Path(self.media.name).rglob("*.webp")))

    def test_historical_gallery_over_three_is_preserved_and_can_be_reduced_explicitly(self):
        plant = self.plant(is_published=True)
        photos = self.gallery(plant, 4)
        response = self.edit(plant)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(plant.images.count(), 4)
        self.assertFalse(PlantRevision.objects.exists())
        response = self.edit(plant, **{"images-TOTAL_FORMS": 1, "images-INITIAL_FORMS": 1,
            "images-0-id": photos[0].pk, "images-0-order": 0, "images-0-DELETE": "on"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(pending_gallery(plant, plant.pending_revision).count(), 3)
        self.assertEqual(plant.images.count(), 4)

    def test_publish_all_refuses_over_limit_legacy_revision_and_preserves_every_record(self):
        first = self.plant()
        first_revision = PlantRevision.objects.create(plant=first, data={"cultivation": "First pending"})
        second = Plant.objects.create(project=self.project, common_name="Second", slug="second")
        second_revision = PlantRevision.objects.create(plant=second, data={"preparation": "Second pending"})
        self.gallery(second, 4, second_revision)
        self.assertEqual(self.publish().status_code, 302)
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertFalse(first.is_published)
        self.assertFalse(second.is_published)
        self.assertEqual(first.cultivation, "")
        self.assertEqual(PlantRevision.objects.count(), 2)
        self.assertTrue(PlantRevision.objects.filter(pk=first_revision.pk).exists())
        self.assertEqual(second.images.filter(revision=second_revision).count(), 4)

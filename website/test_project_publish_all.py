import io
import tempfile

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from PIL import Image

from .program_models import Plant, PlantImage, PlantRevision, Program, ResearchProject
from .workspace_models import ProgramWorkspaceAccess


@override_settings(SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False)
class ProjectPublishAllTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.publisher = get_user_model().objects.create_user("repository-publisher")
        cls.publisher.user_permissions.set(Permission.objects.filter(
            content_type__app_label="website",
            codename__in=["view_plant", "change_plant", "add_plant", "publish_plant", "view_researchproject"],
        ))
        cls.program = Program.objects.create(title="Community Research", slug="community-research", is_published=True)
        cls.project = ResearchProject.objects.create(
            program=cls.program, title="Plant repository", slug="plants", kind="plant_repository",
            owner=cls.publisher, is_published=True,
        )

    def setUp(self):
        self.media = tempfile.TemporaryDirectory()
        self.addCleanup(self.media.cleanup)
        setting = override_settings(MEDIA_ROOT=self.media.name)
        setting.enable()
        self.addCleanup(setting.disable)
        self.client.force_login(self.publisher)

    def upload(self, filename="plant.png"):
        output = io.BytesIO()
        Image.new("RGB", (16, 12), "green").save(output, "PNG")
        return SimpleUploadedFile(filename, output.getvalue(), content_type="image/png")

    def plant(self, name, **extra):
        return Plant.objects.create(project=self.project, common_name=name, slug=name.lower().replace(" ", "-"), **extra)

    def revision(self, plant, **extra):
        data = {"common_name": f"Revised {plant.common_name}", "slug": plant.slug}
        data.update(extra)
        return PlantRevision.objects.create(plant=plant, submitted_by=self.publisher, data=data)

    def publish_url(self):
        return reverse("team-project-publish-all", args=[self.project.pk])

    def test_validation_failure_rolls_back_every_record_gallery_and_revision(self):
        first = self.plant("First live", is_published=True)
        second = self.plant("Second live", is_published=True)
        original = PlantImage.objects.create(plant=first, image=self.upload(), caption="Original gallery")
        first_revision = self.revision(first, _delete_image_ids=[original.pk])
        pending = PlantImage.objects.create(plant=first, revision=first_revision, image=self.upload(), caption="Pending gallery")
        # A legacy draft with a conflicting URL must fail after the first record
        # has been processed, exercising rollback of earlier text/gallery edits.
        second_revision = self.revision(second, slug=first.slug)
        response = self.client.post(self.publish_url(), follow=True)
        self.assertContains(response, "Nothing was published.")
        first.refresh_from_db()
        second.refresh_from_db()
        pending.refresh_from_db()
        self.assertEqual(first.common_name, "First live")
        self.assertEqual(second.common_name, "Second live")
        self.assertTrue(first.is_published)
        self.assertTrue(second.is_published)
        self.assertTrue(PlantImage.objects.filter(pk=original.pk, revision__isnull=True).exists())
        self.assertEqual(pending.revision_id, first_revision.pk)
        self.assertEqual(set(PlantRevision.objects.values_list("pk", flat=True)), {first_revision.pk, second_revision.pk})

    def test_one_operation_publishes_multiple_drafts_and_pending_galleries(self):
        first = self.plant("First draft")
        second = self.plant("Second draft")
        third = self.plant("Saved draft without revision")
        revisions = [self.revision(first), self.revision(second)]
        photos = [PlantImage.objects.create(plant=plant, revision=revision, image=self.upload())
                  for plant, revision in zip([first, second], revisions)]
        anonymous = Client()
        self.assertEqual(anonymous.get(photos[0].get_absolute_url()).status_code, 404)
        response = self.client.post(self.publish_url())
        self.assertRedirects(response, reverse("team-project-home", args=[self.project.pk]))
        for plant in [first, second, third]:
            plant.refresh_from_db()
            self.assertTrue(plant.is_published)
            self.assertEqual(anonymous.get(plant.get_absolute_url()).status_code, 200)
        self.assertFalse(PlantRevision.objects.exists())
        for photo in photos:
            photo.refresh_from_db()
            self.assertIsNone(photo.revision_id)
            self.assertTrue(photo.image.name.endswith(".webp"))
            self.assertEqual(anonymous.get(photo.get_absolute_url()).status_code, 200)

    def test_direct_plant_assignment_does_not_publish_unassigned_sibling(self):
        self.project.owner = None
        self.project.save(update_fields=["owner"])
        assigned = self.plant("Assigned draft", owner=self.publisher)
        sibling = self.plant("Unassigned sibling")
        self.revision(assigned)
        sibling_revision = self.revision(sibling)
        self.assertRedirects(self.client.post(self.publish_url()), reverse("team-project-home", args=[self.project.pk]))
        assigned.refresh_from_db()
        sibling.refresh_from_db()
        self.assertTrue(assigned.is_published)
        self.assertEqual(assigned.common_name, "Revised Assigned draft")
        self.assertFalse(sibling.is_published)
        self.assertEqual(sibling.common_name, "Unassigned sibling")
        self.assertTrue(PlantRevision.objects.filter(pk=sibling_revision.pk).exists())

    def test_restricted_student_cannot_publish_with_accidentally_broad_permissions(self):
        student = get_user_model().objects.create_user("restricted-repository-student")
        access = ProgramWorkspaceAccess.objects.create(user=student, restricted_to_programs=True, can_edit_plants=True)
        access.programs.add(self.program)
        group = Group.objects.create(name="Accidentally broad repository grants")
        group.permissions.set(Permission.objects.filter(content_type__app_label="website"))
        student.groups.add(group)
        plant = self.plant("Student draft")
        revision = self.revision(plant)
        self.client.force_login(student)
        self.assertEqual(self.client.post(self.publish_url()).status_code, 403)
        plant.refresh_from_db()
        self.assertFalse(plant.is_published)
        self.assertTrue(PlantRevision.objects.filter(pk=revision.pk).exists())

    def test_publish_all_requires_post_and_csrf(self):
        plant = self.plant("Protected draft")
        self.assertEqual(self.client.get(self.publish_url()).status_code, 405)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.publisher)
        self.assertEqual(csrf_client.post(self.publish_url()).status_code, 403)
        plant.refresh_from_db()
        self.assertFalse(plant.is_published)
        csrf_client.get(reverse("team-project-home", args=[self.project.pk]))
        csrf_token = csrf_client.cookies["csrftoken"].value
        response = csrf_client.post(self.publish_url(), {"csrfmiddlewaretoken": csrf_token})
        self.assertEqual(response.status_code, 302)
        plant.refresh_from_db()
        self.assertTrue(plant.is_published)

    def test_superuser_saves_new_plant_as_draft_and_existing_changes_as_pending(self):
        administrator = get_user_model().objects.create_superuser("repository-admin", "admin@example.org", password=None)
        self.client.force_login(administrator)
        live = self.plant("Existing public plant", is_published=True)
        data = {"project": self.project.pk, "common_name": "Updated public plant", "botanical_name": "Example name",
                "order": 0, "is_published": "on", "images-TOTAL_FORMS": 0, "images-INITIAL_FORMS": 0,
                "images-MIN_NUM_FORMS": 0, "images-MAX_NUM_FORMS": 1000}
        response = self.client.post(reverse("team-plant-edit", args=[live.pk]), data)
        self.assertEqual(response.status_code, 302)
        live.refresh_from_db()
        self.assertEqual(live.common_name, "Existing public plant")
        self.assertTrue(live.is_published)
        self.assertTrue(PlantRevision.objects.filter(plant=live).exists())
        data["common_name"] = "New administrator draft"
        self.assertEqual(self.client.post(reverse("team-plant-create", args=[self.project.pk]), data).status_code, 302)
        new = Plant.objects.get(common_name="New administrator draft")
        self.assertFalse(new.is_published)
        self.assertTrue(PlantRevision.objects.filter(plant=new).exists())
        self.assertEqual(Client().get(new.get_absolute_url()).status_code, 404)

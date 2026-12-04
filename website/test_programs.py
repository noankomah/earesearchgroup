import io
import tempfile
from pathlib import Path
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from PIL import Image
from .program_models import Program, ResearchProject, Plant, PlantImage, PlantRevision
from .program_seed import seed_programs


@override_settings(SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False)
class ProgramsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.program = Program.objects.create(title="Community Research", slug="community-research", summary="Community projects", is_published=True)
        cls.project = ResearchProject.objects.create(program=cls.program, title="Medicinal Plant Repository", slug="medicinal-plant-repository", kind="plant_repository", summary="A reference collection", is_published=True)
        cls.plant = Plant.objects.create(project=cls.project, common_name="Published plant", botanical_name="Botanical specimen", local_names="Local example (test language)", slug="published-plant", description="<p>Approved description</p>", references="https://example.org/source", is_published=True)
        cls.other_program = Program.objects.create(title="Another programme", slug="other", is_published=True)
        cls.other_project = ResearchProject.objects.create(program=cls.other_program, title="Other repository", slug="other-repository", kind="plant_repository", is_published=True)

    def setUp(self):
        self.media = tempfile.TemporaryDirectory()
        self.addCleanup(self.media.cleanup)
        self.override = override_settings(MEDIA_ROOT=self.media.name)
        self.override.enable()
        self.addCleanup(self.override.disable)

    def user(self, name="editor", permissions=()):
        user = get_user_model().objects.create_user(name, password="Test-password-4729")
        user.user_permissions.set(Permission.objects.filter(content_type__app_label="website", codename__in=permissions))
        return user

    def editor(self, name="editor", publish=False):
        permissions = ["view_plant", "add_plant", "change_plant", "view_program", "view_researchproject"]
        if publish:
            permissions.append("publish_plant")
        user = self.user(name, permissions)
        self.project.owner = user
        self.project.save()
        return user

    def plant_data(self, **extra):
        data = {"project": self.project.pk, "slug": self.plant.slug, "common_name": "Proposed name", "botanical_name": "Proposed botanical name", "local_names": "Local proposed name", "description": "<p>Pending description</p>", "documented_uses": "<p>Documented traditional use, with a source.</p>", "references": "https://example.org/reference", "order": 0, "images-TOTAL_FORMS": 0, "images-INITIAL_FORMS": 0, "images-MIN_NUM_FORMS": 0, "images-MAX_NUM_FORMS": 1000}
        data.update(extra)
        return data

    def upload(self, name="plant.png"):
        file = io.BytesIO()
        Image.new("RGB", (4, 4), "green").save(file, "PNG")
        return SimpleUploadedFile(name, file.getvalue(), content_type="image/png")

    def test_seed_creates_four_programs_and_a_real_empty_repository_without_fake_plants(self):
        seed_programs()
        first_count = (Program.objects.count(), ResearchProject.objects.count(), Plant.objects.count())
        program = Program.objects.get(slug="research-capacity")
        program.summary = "Edited programme description"
        program.save()
        seed_programs()
        program.refresh_from_db()
        self.assertEqual(program.summary, "Edited programme description")
        self.assertEqual(first_count, (Program.objects.count(), ResearchProject.objects.count(), Plant.objects.count()))
        self.assertEqual(Program.objects.filter(slug__in=["mentorship-and-fellowship", "research-capacity", "community-research", "consultancy-and-partnerships"]).count(), 4)
        self.assertEqual(Plant.objects.count(), 1)  # Only this test's explicit fixture.

    def test_public_hierarchy_search_and_plant_details(self):
        for path in [reverse("programs-home"), "/programs.php", self.program.get_absolute_url(), self.project.get_absolute_url(), self.plant.get_absolute_url()]:
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)
        for word in ["Published", "botanical", "Local example"]:
            self.assertContains(self.client.get(self.project.get_absolute_url(), {"q": word}), "Published plant")
        self.assertNotContains(self.client.get(self.project.get_absolute_url(), {"q": "missing-name"}), "Published plant")
        page = self.client.get(self.plant.get_absolute_url())
        for text in ["Botanical specimen", "Local example", "Approved description", "https://example.org/source"]:
            self.assertContains(page, text)

    def test_drafts_and_unpublished_parents_do_not_leak_in_public_search_details_or_images(self):
        draft = Plant.objects.create(project=self.project, common_name="Secret draft", slug="secret-draft")
        image = PlantImage.objects.create(plant=draft, image=self.upload())
        self.assertNotContains(self.client.get(self.project.get_absolute_url(), {"q": "Secret"}), "Secret draft")
        self.assertEqual(self.client.get(draft.get_absolute_url()).status_code, 404)
        self.assertEqual(self.client.get(image.get_absolute_url()).status_code, 404)
        self.project.is_published = False
        self.project.save()
        self.assertEqual(self.client.get(self.project.get_absolute_url()).status_code, 404)
        self.assertEqual(self.client.get(self.plant.get_absolute_url()).status_code, 404)
        self.project.is_published = True
        self.project.save()
        self.program.is_published = False
        self.program.save()
        self.assertNotContains(self.client.get(reverse("programs-home")), "Community Research")
        self.assertEqual(self.client.get(self.project.get_absolute_url()).status_code, 404)
        self.assertEqual(self.client.get(self.plant.get_absolute_url()).status_code, 404)

    def test_project_assignment_opens_collection_but_not_other_programmes(self):
        user = self.editor()
        self.client.force_login(user)
        response = self.client.get(reverse("team-programs"))
        self.assertContains(response, "Community Research")
        self.assertNotContains(response, "Another programme")
        self.assertEqual(self.client.get(reverse("team-plants", args=[self.project.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("team-plants", args=[self.other_project.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("team-program-edit", args=[self.program.pk])).status_code, 403)

    def test_direct_plant_assignment_provides_parent_navigation_without_editing_other_plants(self):
        user = self.user(permissions=["view_plant", "change_plant"])
        self.plant.owner = user
        self.plant.save()
        unrelated = Plant.objects.create(project=self.project, common_name="Unassigned sibling", slug="unassigned-sibling")
        self.client.force_login(user)
        self.assertContains(self.client.get(reverse("team-programs")), "Community Research")
        self.assertContains(self.client.get(reverse("team-plants", args=[self.project.pk])), "Published plant")
        self.assertNotContains(self.client.get(reverse("team-plants", args=[self.project.pk])), "Unassigned sibling")
        self.assertEqual(self.client.get(reverse("team-plant-edit", args=[unrelated.pk])).status_code, 404)

    def test_editor_changes_are_staged_and_live_text_remains_until_publisher_review(self):
        user = self.editor()
        self.client.force_login(user)
        result = self.client.post(reverse("team-plant-edit", args=[self.plant.pk]), self.plant_data(is_published="on", owner=user.pk, editor_group=999))
        self.assertRedirects(result, reverse("team-plants", args=[self.project.pk]))
        self.plant.refresh_from_db()
        self.assertTrue(self.plant.is_published)
        self.assertEqual(self.plant.common_name, "Published plant")
        self.assertIsNone(self.plant.owner)
        self.assertIsNone(self.plant.editor_group)
        self.assertContains(self.client.get(self.plant.get_absolute_url()), "Approved description")
        self.assertNotContains(self.client.get(self.plant.get_absolute_url()), "Pending description")
        self.assertContains(self.client.get(reverse("team-plant-preview", args=[self.plant.pk])), "Pending description")
        revision = PlantRevision.objects.get(plant=self.plant)
        self.assertEqual(revision.submitted_by, user)
        self.assertNotIn("_owner_id", revision.data)
        self.assertEqual(self.client.post(reverse("team-plant-review", args=[self.plant.pk]), {"action": "publish"}).status_code, 403)
        reviewer = self.editor("reviewer", publish=True)
        self.client.force_login(reviewer)
        response = self.client.post(reverse("team-plant-review", args=[self.plant.pk]), {"action": "publish"})
        self.assertRedirects(response, reverse("team-plants", args=[self.project.pk]))
        self.plant.refresh_from_db()
        self.assertEqual(self.plant.common_name, "Proposed name")
        self.assertTrue(self.plant.is_published)
        self.assertFalse(PlantRevision.objects.filter(plant=self.plant).exists())
        self.assertContains(self.client.get(self.plant.get_absolute_url()), "Pending description")

    def test_pending_gallery_additions_and_removals_only_apply_at_approval(self):
        live_image = PlantImage.objects.create(plant=self.plant, image=self.upload("approved.png"), caption="Approved photo")
        user = self.editor()
        self.client.force_login(user)
        data = self.plant_data(**{"images-TOTAL_FORMS": 2, "images-INITIAL_FORMS": 1, "images-0-id": live_image.pk, "images-0-DELETE": "on", "images-1-image": self.upload("pending.png"), "images-1-caption": "Pending photo", "images-1-order": 1})
        response = self.client.post(reverse("team-plant-edit", args=[self.plant.pk]), data)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(PlantImage.objects.filter(pk=live_image.pk, revision__isnull=True).exists())
        pending_image = PlantImage.objects.get(revision__isnull=False)
        anonymous = Client()
        public_page = anonymous.get(self.plant.get_absolute_url())
        self.assertContains(public_page, "Approved photo")
        self.assertNotContains(public_page, "Pending photo")
        self.assertEqual(anonymous.get(pending_image.get_absolute_url()).status_code, 404)
        self.assertEqual(self.client.get(pending_image.get_absolute_url()).status_code, 200)
        reviewer = self.editor("reviewer", publish=True)
        self.client.force_login(reviewer)
        self.client.post(reverse("team-plant-review", args=[self.plant.pk]), {"action": "publish"})
        self.assertFalse(PlantImage.objects.filter(pk=live_image.pk).exists())
        pending_image.refresh_from_db()
        self.assertIsNone(pending_image.revision)
        self.assertEqual(anonymous.get(pending_image.get_absolute_url()).status_code, 200)
        self.assertContains(anonymous.get(self.plant.get_absolute_url()), "Pending photo")

    def test_discarding_a_pending_revision_keeps_the_live_record(self):
        editor = self.editor()
        self.client.force_login(editor)
        self.client.post(reverse("team-plant-edit", args=[self.plant.pk]), self.plant_data())
        reviewer = self.editor("reviewer", publish=True)
        self.client.force_login(reviewer)
        self.client.post(reverse("team-plant-review", args=[self.plant.pk]), {"action": "reject"})
        self.plant.refresh_from_db()
        self.assertEqual(self.plant.common_name, "Published plant")
        self.assertTrue(self.plant.is_published)
        self.assertFalse(PlantRevision.objects.filter(plant=self.plant).exists())

    def test_preview_is_private_and_requires_the_assigned_scope(self):
        editor = self.editor()
        draft = Plant.objects.create(project=self.project, common_name="Private plant", slug="private")
        url = reverse("team-plant-preview", args=[draft.pk])
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(self.user("unassigned", ["view_plant"]))
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(editor)
        response = self.client.get(url)
        self.assertContains(response, "Private plant")
        self.assertContains(response, 'content="noindex, nofollow"')
        self.assertEqual(response["Cache-Control"], "private, no-store")

    def test_foreign_key_overposting_and_nonrepository_parent_are_rejected(self):
        editor = self.editor()
        self.client.force_login(editor)
        response = self.client.post(reverse("team-plant-create", args=[self.project.pk]), self.plant_data(slug="new", project=self.other_project.pk))
        self.assertEqual(response.status_code, 200)
        self.assertIn("project", response.context["form"].errors)
        self.assertFalse(Plant.objects.filter(common_name="Proposed name").exists())
        generic = ResearchProject.objects.create(program=self.program, owner=editor, title="Generic study", slug="generic")
        self.assertEqual(self.client.get(reverse("team-plant-create", args=[generic.pk])).status_code, 404)
        with self.assertRaises(ValidationError):
            Plant(project=generic, common_name="Invalid", slug="invalid").full_clean()

    def test_editor_new_plant_is_a_private_draft_and_bad_upload_is_rejected(self):
        editor = self.editor()
        self.client.force_login(editor)
        bad = self.plant_data(common_name="Bad image plant", slug="bad-image", **{"images-TOTAL_FORMS": 1, "images-0-image": SimpleUploadedFile("not-image.png", b"invalid", content_type="image/png"), "images-0-order": 0})
        response = self.client.post(reverse("team-plant-create", args=[self.project.pk]), bad)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Plant.objects.filter(common_name="Bad image plant").exists())
        good = self.plant_data(common_name="New draft", slug="forged-manual-link")
        self.assertEqual(self.client.post(reverse("team-plant-create", args=[self.project.pk]), good).status_code, 302)
        plant = Plant.objects.get(slug="new-draft")
        self.assertFalse(Plant.objects.filter(slug="forged-manual-link").exists())
        self.assertEqual(plant.owner, editor)
        self.assertFalse(plant.is_published)
        self.assertEqual(self.client.get(plant.get_absolute_url()).status_code, 404)

    def test_superuser_plant_form_keeps_access_settings_in_admin_and_stages_until_bulk_publish(self):
        admin = get_user_model().objects.create_superuser("admin", "admin@example.org", "Test-password-4930")
        editor = self.user("assignee", ["view_plant", "change_plant"])
        self.client.force_login(admin)
        response = self.client.get(reverse("team-plant-edit", args=[self.plant.pk]))
        for field in ["slug", "owner", "editor_group", "is_published"]:
            self.assertNotIn(field, response.context["form"].fields)
        self.client.post(reverse("team-plant-edit", args=[self.plant.pk]), self.plant_data(owner=editor.pk, is_published="on"))
        self.plant.refresh_from_db()
        self.assertIsNone(self.plant.owner)
        self.assertEqual(self.plant.common_name, "Published plant")
        self.assertTrue(PlantRevision.objects.filter(plant=self.plant).exists())
        response = self.client.post(reverse("team-project-publish-all", args=[self.project.pk]))
        self.assertRedirects(response, reverse("team-project-home", args=[self.project.pk]))
        self.plant.refresh_from_db()
        self.assertIsNone(self.plant.owner)
        self.assertEqual(self.plant.common_name, "Proposed name")
        self.assertTrue(self.plant.is_published)

    def test_pending_image_metadata_does_not_change_the_public_photo_before_review(self):
        image = PlantImage.objects.create(plant=self.plant, image=self.upload(), caption="Original caption")
        editor = self.editor()
        self.client.force_login(editor)
        data = self.plant_data(**{"images-TOTAL_FORMS": 1, "images-INITIAL_FORMS": 1, "images-0-id": image.pk, "images-0-caption": "Reviewed caption", "images-0-order": 0})
        self.assertEqual(self.client.post(reverse("team-plant-edit", args=[self.plant.pk]), data).status_code, 302)
        image.refresh_from_db()
        self.assertEqual(image.caption, "Original caption")
        self.assertContains(self.client.get(reverse("team-plant-preview", args=[self.plant.pk])), "Reviewed caption")
        reviewer = self.editor("reviewer", publish=True)
        self.client.force_login(reviewer)
        self.client.post(reverse("team-plant-review", args=[self.plant.pk]), {"action": "publish"})
        image.refresh_from_db()
        self.assertEqual(image.caption, "Reviewed caption")

    def test_conflicting_pending_slug_cannot_break_or_replace_the_live_record(self):
        editor = self.editor()
        self.client.force_login(editor)
        self.client.post(reverse("team-plant-edit", args=[self.plant.pk]), self.plant_data(slug="proposed-new-link"))
        # Older revisions can contain manually supplied slugs. They still need
        # validation at publication, even though the new form hides this field.
        revision = PlantRevision.objects.get(plant=self.plant)
        revision.data["slug"] = "proposed-new-link"
        revision.save(update_fields=["data"])
        Plant.objects.create(project=self.project, common_name="Another record", slug="proposed-new-link")
        reviewer = self.editor("reviewer", publish=True)
        self.client.force_login(reviewer)
        result = self.client.post(reverse("team-plant-review", args=[self.plant.pk]), {"action": "publish"})
        self.assertRedirects(result, reverse("team-plant-edit", args=[self.plant.pk]))
        self.plant.refresh_from_db()
        self.assertEqual(self.plant.slug, "published-plant")
        self.assertTrue(self.plant.is_published)
        self.assertTrue(PlantRevision.objects.filter(plant=self.plant).exists())

    def test_project_editor_cannot_move_new_projects_to_unassigned_programs(self):
        editor = self.user(permissions=["view_program", "change_program", "add_researchproject", "change_researchproject", "view_researchproject"])
        self.program.owner = editor
        self.program.save()
        self.client.force_login(editor)
        data = {"program": self.other_program.pk, "title": "New project", "slug": "new-project", "kind": "generic", "summary": "A real project summary", "order": 0, "is_published": "on"}
        response = self.client.post(reverse("team-project-create", args=[self.program.pk]), data)
        self.assertEqual(response.status_code, 200)
        self.assertIn("program", response.context["form"].errors)
        self.assertFalse(ResearchProject.objects.filter(slug="new-project").exists())
        data["program"] = self.program.pk
        self.assertEqual(self.client.post(reverse("team-project-create", args=[self.program.pk]), data).status_code, 302)
        project = ResearchProject.objects.get(slug="new-project")
        self.assertEqual(project.owner, editor)
        self.assertFalse(project.is_published)

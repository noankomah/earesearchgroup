"""Programme editors use one image and save their selected homepage position."""
import io
import tempfile

from django import forms
from django.contrib.auth.models import Permission, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from .homepage import homepage_image_for
from .homepage_positions import assign_homepage_position, placement_position
from .models import Program, ProgramWorkspaceAccess, ResearchProject
from .program_forms import ProgramForm, ResearchProjectForm


@override_settings(SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False)
class SimpleProgramEditorTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.publisher = User.objects.create_superuser("simple-program-editor", "editor@example.org", None)
        cls.program = Program.objects.create(title="Community research", slug="established-community-url",
            summary="Original summary", body="Original body", cover_path="assets/images/program.png",
            homepage_image_path="assets/images/legacy-flyer.png", order=17, is_published=True)
        cls.project = ResearchProject.objects.create(program=cls.program, title="Medicinal plants",
            slug="established-plant-url", kind=ResearchProject.PLANT_REPOSITORY,
            cover_path="assets/images/plants.png", order=23, is_published=True)

    def setUp(self):
        self.client.force_login(self.publisher)
        media = tempfile.TemporaryDirectory()
        self.addCleanup(media.cleanup)
        setting = override_settings(MEDIA_ROOT=media.name)
        setting.enable()
        self.addCleanup(setting.disable)

    def editor_cases(self):
        return [(self.program, reverse("team-program-edit", args=[self.program.pk]), "team-programs"),
                (self.project, reverse("team-project-edit", args=[self.project.pk]), "team-projects")]

    def data(self, item, **changes):
        data = {"title": item.title, "summary": "Updated description", "body": "Updated body",
                "homepage_position": 1, "is_published": "on"}
        if isinstance(item, ResearchProject):
            data["program"] = item.program_id
        data.update(changes)
        return data

    def test_position_saves_without_a_separate_checkbox_and_reappears_after_reload(self):
        for item, url, _ in self.editor_cases():
            with self.subTest(model=type(item).__name__):
                response = self.client.post(url, self.data(item))
                self.assertEqual(response.status_code, 302)
                item.refresh_from_db()
                self.assertTrue(item.show_on_homepage)
                self.assertTrue(item.is_published)
                self.assertEqual(placement_position(item), 1)
                reloaded = self.client.get(url)
                self.assertEqual(reloaded.context["form"].initial["homepage_position"], 1)

    def test_blank_position_removes_replacement_even_if_old_checkbox_is_forged(self):
        self.program.show_on_homepage = True
        self.program.save(update_fields=["show_on_homepage"])
        assign_homepage_position(self.program, 7)
        response = self.client.post(reverse("team-program-edit", args=[self.program.pk]),
            self.data(self.program, homepage_position="", show_on_homepage="on"))
        self.assertEqual(response.status_code, 302)
        self.program.refresh_from_db()
        self.assertFalse(self.program.show_on_homepage)
        self.assertIsNone(placement_position(self.program))

    def test_technical_fields_and_second_image_are_absent_from_both_editors(self):
        removed = {"slug", "kind", "order", "cover_path", "show_on_homepage", "homepage_image", "homepage_image_path"}
        for item, url, _ in self.editor_cases():
            with self.subTest(model=type(item).__name__):
                response = self.client.get(url)
                form = response.context["form"]
                self.assertFalse(removed.intersection(form.fields))
                self.assertEqual(form.fields["cover"].label, "Image")
                self.assertEqual([name for name, field in form.fields.items()
                                  if isinstance(field, forms.FileField)], ["cover"])
                self.assertContains(response, "Current image")
                self.assertContains(response, "Editing access")
                for field in removed:
                    self.assertNotContains(response, f'name="{field}"')
                if isinstance(item, ResearchProject):
                    self.assertTrue(form.fields["program"].widget.is_hidden)

    def test_title_edits_and_forged_technical_fields_preserve_urls_and_existing_metadata(self):
        original_program_url = self.program.get_absolute_url()
        original_project_url = self.project.get_absolute_url()
        for item, url, _ in self.editor_cases():
            with self.subTest(model=type(item).__name__):
                original = (item.slug, item.order, item.cover_path, item.homepage_image_path)
                response = self.client.post(url, self.data(item, title="Renamed content", slug="forged-new-url",
                    kind=ResearchProject.GENERIC, order=999, cover_path="https://example.org/forged.png",
                    homepage_image_path="https://example.org/forged-home.png", homepage_position=""))
                self.assertEqual(response.status_code, 302)
                item.refresh_from_db()
                self.assertEqual(item.title, "Renamed content")
                self.assertEqual((item.slug, item.order, item.cover_path, item.homepage_image_path), original)
        self.assertEqual(self.project.kind, ResearchProject.PLANT_REPOSITORY)
        self.assertEqual(self.program.get_absolute_url(), original_program_url)
        self.assertEqual(self.project.get_absolute_url(), original_project_url)

    def test_new_program_and_project_get_unique_urls_without_slug_input(self):
        for form_class, model, kwargs in [(ProgramForm, Program, {}),
            (ResearchProjectForm, ResearchProject, {"programs": Program.objects.filter(pk=self.program.pk),
                                                  "instance": ResearchProject(program=self.program)})]:
            with self.subTest(model=model.__name__):
                model_kwargs = {"program": self.program} if model is ResearchProject else {}
                model.objects.create(title="A new programme", slug="a-new-programme", **model_kwargs)
                form = form_class(data={"title": "A new programme", "program": self.program.pk,
                    "summary": "", "body": "", "homepage_position": "", "slug": "forged-slug"}, **kwargs)
                self.assertTrue(form.is_valid(), form.errors)
                item = form.save()
                self.assertEqual(item.slug, "a-new-programme-2")
                self.assertEqual(item.order, 0)
                if isinstance(item, ResearchProject):
                    self.assertEqual(item.kind, ResearchProject.GENERIC)

    def test_specific_project_missing_image_gives_an_image_field_error_without_saving(self):
        item = ResearchProject.objects.create(program=self.program, title="No image", slug="no-image")
        response = self.client.post(reverse("team-project-edit", args=[item.pk]), self.data(item))
        self.assertEqual(response.status_code, 200)
        self.assertIn("cover", response.context["form"].errors)
        self.assertNotIn("__all__", response.context["form"].errors)
        self.assertContains(response, "Choose an image before selecting a homepage slideshow position.")
        item.refresh_from_db()
        self.assertFalse(item.show_on_homepage)
        self.assertFalse(item.is_published)
        self.assertIsNone(placement_position(item))

    def test_general_program_template_saves_position_without_an_uploaded_image(self):
        item = Program.objects.create(title="General program", slug="research-capacity")
        response = self.client.post(reverse("team-program-edit", args=[item.pk]), self.data(item))
        self.assertEqual(response.status_code, 302)
        item.refresh_from_db()
        self.assertTrue(item.show_on_homepage)
        self.assertTrue(item.is_published)
        self.assertFalse(item.cover)
        self.assertEqual(placement_position(item), 1)
        self.assertEqual(homepage_image_for(item), "/static/assets/images/homepage/program-research-capacity.svg")

    def test_hidden_project_parent_cannot_move_even_between_admin_visible_programs(self):
        other = Program.objects.create(title="Other programme", slug="other-programme")
        response = self.client.post(reverse("team-project-edit", args=[self.project.pk]),
            self.data(self.project, program=other.pk))
        self.assertEqual(response.status_code, 200)
        self.assertIn("program", response.context["form"].errors)
        self.project.refresh_from_db()
        self.assertEqual(self.project.program_id, self.program.pk)

    def test_a_new_image_is_used_for_page_and_homepage_without_second_upload(self):
        output = io.BytesIO()
        Image.new("RGB", (2, 2), "green").save(output, "PNG")
        upload = SimpleUploadedFile("new-cover.png", output.getvalue(), content_type="image/png")
        response = self.client.post(reverse("team-program-edit", args=[self.program.pk]),
            self.data(self.program, cover=upload))
        self.assertEqual(response.status_code, 302)
        self.program.refresh_from_db()
        self.assertTrue(self.program.cover)
        self.assertEqual(homepage_image_for(self.program), self.program.cover.url)
        self.assertEqual(self.program.homepage_image_path, "assets/images/legacy-flyer.png")
        self.assertEqual(placement_position(self.program), 1)

    def test_student_edits_ignore_hidden_promotion_and_technical_overposts(self):
        student = User.objects.create_user("simple-student")
        student.user_permissions.set(Permission.objects.filter(content_type__app_label="website"))
        access = ProgramWorkspaceAccess.objects.create(user=student, restricted_to_programs=True,
            can_edit_programs=True, can_edit_projects=True)
        access.programs.add(self.program)
        self.client.force_login(student)
        for item, url, _ in self.editor_cases():
            with self.subTest(model=type(item).__name__):
                item.show_on_homepage = True
                item.save(update_fields=["show_on_homepage"])
                assign_homepage_position(item, 7)
                self.assertNotIn("homepage_position", self.client.get(url).context["form"].fields)
                original = (item.slug, item.order, item.cover_path, item.homepage_image_path)
                response = self.client.post(url, self.data(item, homepage_position=1,
                    slug="student-forged-url", kind=ResearchProject.GENERIC, order=999,
                    homepage_image_path="https://example.org/forged.png", show_on_homepage=""))
                self.assertEqual(response.status_code, 302)
                item.refresh_from_db()
                self.assertTrue(item.show_on_homepage)
                self.assertFalse(item.is_published)
                self.assertEqual(placement_position(item), 7)
                self.assertEqual((item.slug, item.order, item.cover_path, item.homepage_image_path), original)
        self.assertEqual(self.project.kind, ResearchProject.PLANT_REPOSITORY)

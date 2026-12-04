"""The workspace saves a program's cover and slideshow position together."""
import io
import tempfile
from html.parser import HTMLParser

from django.contrib.auth.models import Permission, User
from django.contrib.messages import get_messages
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from . import models
from .homepage_positions import assign_homepage_position, placement_position, slideshow_order
from .homepage_views import annotate_homepage_controls


class _HomepageSelections(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_position = False
        self.selected = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "select":
            self.in_position = attrs.get("name") == "homepage_position"
        elif tag == "option" and self.in_position and "selected" in attrs:
            self.selected.append(attrs.get("value"))

    def handle_endtag(self, tag):
        if tag == "select":
            self.in_position = False


@override_settings(SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False,
                   CSRF_COOKIE_SECURE=False, STATIC_URL="/static/", MEDIA_URL="/media/")
class HomepageQuickSaveTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.publisher = User.objects.create_user("quick-homepage-publisher")
        cls.outsider = User.objects.create_user("quick-homepage-outsider")
        cls.student = User.objects.create_user("quick-homepage-student")
        names = ("program", "researchproject", "publication")
        permissions = Permission.objects.filter(content_type__app_label="website")
        cls.publisher.user_permissions.set(permissions.filter(codename__in=[
            f"{action}_{name}" for name in names for action in ("view", "change", "publish")]))
        cls.outsider.user_permissions.set(cls.publisher.user_permissions.all())
        cls.student.user_permissions.set(permissions)
        cls.program = models.Program.objects.create(
            title="Community Research", slug="community-research-quick-save",
            owner=cls.publisher, is_published=True, summary="Public community projects.")
        cls.project = models.ResearchProject.objects.create(
            title="Medicinal Plant Repository", slug="medicinal-plants-quick-save",
            program=cls.program, owner=cls.publisher, is_published=True,
            kind=models.ResearchProject.PLANT_REPOSITORY)
        cls.student_access = models.ProgramWorkspaceAccess.objects.create(
            user=cls.student, restricted_to_programs=True,
            can_edit_programs=True, can_edit_projects=True)
        cls.student_access.programs.add(cls.program)
        for position in range(1, 10):
            models.HeroSlide.objects.create(title=f"Original {position}",
                original_position=position, image_path=f"assets/images/original-{position}.png")

    def setUp(self):
        media = tempfile.TemporaryDirectory()
        self.addCleanup(media.cleanup)
        settings_override = override_settings(MEDIA_ROOT=media.name)
        settings_override.enable()
        self.addCleanup(settings_override.disable)
        self.client.force_login(self.publisher)

    @staticmethod
    def upload(name="community-cover.png"):
        output = io.BytesIO()
        Image.new("RGB", (8, 8), "green").save(output, "PNG")
        return SimpleUploadedFile(name, output.getvalue(), content_type="image/png")

    def endpoint(self, kind, item):
        return reverse("team-homepage-toggle", args=[kind, item.pk])

    def workspace(self, kind, item):
        return reverse("team-programs") if kind == "programs" else reverse("team-projects", args=[item.program_id])

    def records(self):
        return (("programs", self.program), ("projects", self.project))

    def test_cover_upload_and_position_are_saved_without_opening_the_editor(self):
        for kind, item in self.records():
            with self.subTest(kind=kind):
                original = (item.title, item.slug, item.is_published)
                response = self.client.post(self.endpoint(kind, item), {
                    "action": "save", "homepage_position": 1, "cover": self.upload()})
                self.assertRedirects(response, self.workspace(kind, item), fetch_redirect_response=False)
                item.refresh_from_db()
                self.assertEqual((item.title, item.slug, item.is_published), original)
                self.assertTrue(item.cover)
                self.assertTrue(item.show_on_homepage)
                self.assertEqual(placement_position(item), 1)
                self.assertFalse(item.homepage_image)
                slides = self.client.get("/api/hero/").json()
                self.assertEqual(len(slides), 9)
                self.assertEqual(slides[0]["title"], item.title)
                self.assertEqual(slides[0]["src"], item.cover.url)

    def test_saved_position_is_selected_inside_the_editor_when_reopened(self):
        for kind, item in self.records():
            with self.subTest(kind=kind):
                response = self.client.post(self.endpoint(kind, item), {
                    "action": "save", "homepage_position": 1, "cover": self.upload()})
                self.assertEqual(response.status_code, 302)
                editor = "team-program-edit" if kind == "programs" else "team-project-edit"
                for _ in range(2):
                    response = self.client.get(reverse(editor, args=[item.pk]))
                    self.assertEqual(response.status_code, 200)
                    selections = _HomepageSelections()
                    selections.feed(response.content.decode())
                    self.assertIn("1", selections.selected)
                self.assertNotContains(self.client.get(self.workspace(kind, item)), 'name="homepage_position"')

    def test_specific_project_missing_cover_explains_the_image_requirement_without_selecting(self):
        before_order = slideshow_order()
        response = self.client.post(self.endpoint("projects", self.project), {
            "action": "save", "homepage_position": 1})
        self.assertRedirects(response, self.workspace("projects", self.project), fetch_redirect_response=False)
        self.assertTrue(any("image" in str(message).lower()
            for message in get_messages(response.wsgi_request)))
        self.project.refresh_from_db()
        self.assertFalse(self.project.show_on_homepage)
        self.assertFalse(self.project.cover)
        self.assertIsNone(placement_position(self.project))
        self.assertEqual(slideshow_order(), before_order)

    def test_general_program_template_can_be_selected_without_an_image_upload(self):
        response = self.client.post(self.endpoint("programs", self.program), {
            "action": "save", "homepage_position": 1})
        self.assertEqual(response.status_code, 302)
        self.program.refresh_from_db()
        self.assertFalse(self.program.cover)
        self.assertTrue(self.program.show_on_homepage)
        self.assertEqual(placement_position(self.program), 1)
        slide = self.client.get("/api/hero/").json()[0]
        self.assertEqual(slide["title"], self.program.title)
        self.assertEqual(slide["src"], "/static/assets/images/homepage/programs.svg")

    def test_non_image_upload_cannot_enable_a_slide_or_change_the_order(self):
        for kind, item in self.records():
            with self.subTest(kind=kind):
                before_order = slideshow_order()
                response = self.client.post(self.endpoint(kind, item), {
                    "action": "save", "homepage_position": 1,
                    "cover": SimpleUploadedFile("fake.png", b"this is not an image", content_type="image/png")})
                self.assertRedirects(response, self.workspace(kind, item), fetch_redirect_response=False)
                self.assertTrue(list(get_messages(response.wsgi_request)))
                item.refresh_from_db()
                self.assertFalse(item.cover)
                self.assertFalse(item.show_on_homepage)
                self.assertIsNone(placement_position(item))
                self.assertEqual(slideshow_order(), before_order)

    def test_invalid_replacement_upload_preserves_an_existing_cover_and_position(self):
        self.program.cover_path = "assets/images/existing-cover.png"
        self.program.show_on_homepage = True
        self.program.save()
        assign_homepage_position(self.program, 7)
        before_order = slideshow_order()
        response = self.client.post(self.endpoint("programs", self.program), {
            "action": "save", "homepage_position": 1,
            "cover": SimpleUploadedFile("fake.png", b"not an image", content_type="image/png")})
        self.assertRedirects(response, reverse("team-programs"), fetch_redirect_response=False)
        self.program.refresh_from_db()
        self.assertTrue(self.program.show_on_homepage)
        self.assertFalse(self.program.cover)
        self.assertEqual(self.program.cover_path, "assets/images/existing-cover.png")
        self.assertEqual(placement_position(self.program), 7)
        self.assertEqual(slideshow_order(), before_order)

    def test_existing_cover_can_move_without_being_uploaded_again(self):
        self.program.cover_path = "assets/images/existing-cover.png"
        self.program.show_on_homepage = True
        self.program.save()
        assign_homepage_position(self.program, 7)
        response = self.client.post(self.endpoint("programs", self.program), {
            "action": "save", "homepage_position": 1})
        self.assertRedirects(response, reverse("team-programs"), fetch_redirect_response=False)
        self.program.refresh_from_db()
        self.assertEqual(placement_position(self.program), 1)
        self.assertEqual(self.program.cover_path, "assets/images/existing-cover.png")
        slides = self.client.get("/api/hero/").json()
        self.assertEqual(slides[0]["title"], self.program.title)
        self.assertEqual(slides[0]["src"], "/static/assets/images/existing-cover.png")

    def test_quick_save_retains_a_draft_until_a_publisher_explicitly_publishes_it(self):
        self.program.is_published = False
        self.program.save()
        response = self.client.post(self.endpoint("programs", self.program), {
            "action": "save", "homepage_position": 1, "cover": self.upload()})
        self.assertEqual(response.status_code, 302)
        self.program.refresh_from_db()
        self.assertFalse(self.program.is_published)
        self.assertTrue(self.program.show_on_homepage)
        self.assertEqual(placement_position(self.program), 1)
        self.assertNotIn(self.program.title, [slide["title"] for slide in self.client.get("/api/hero/").json()])

    def test_students_and_unassigned_publishers_have_no_quick_save_controls(self):
        for user in (self.student, self.outsider):
            with self.subTest(username=user.username):
                for kind, original in self.records():
                    item = type(original).objects.get(pk=original.pk)
                    annotate_homepage_controls(user, [item], kind)
                    self.assertFalse(getattr(item, "homepage_toggle_url", ""))
                    self.assertFalse(getattr(item, "homepage_edit_url", ""))
                self.client.force_login(user)
                for kind, item in self.records():
                    response = self.client.post(self.endpoint(kind, item), {
                        "action": "save", "homepage_position": 1, "cover": self.upload()})
                    self.assertEqual(response.status_code, 403 if user == self.student else 404)
                    item.refresh_from_db()
                    self.assertFalse(item.show_on_homepage)
                    self.assertFalse(item.cover)
                    self.assertIsNone(placement_position(item))

    def test_publication_quick_save_keeps_its_existing_flyer_and_publication_state(self):
        publication = models.Publication.objects.create(
            title="Community Report", slug="community-report-quick-save", owner=self.publisher,
            publication_type="Report", is_published=True,
            homepage_image_path="assets/images/community-report.png")
        response = self.client.post(self.endpoint("publications", publication), {
            "action": "save", "homepage_position": 1})
        self.assertRedirects(response, reverse("team-section", args=["publications"]), fetch_redirect_response=False)
        publication.refresh_from_db()
        self.assertTrue(publication.show_on_homepage)
        self.assertTrue(publication.is_published)
        self.assertFalse(publication.cover)
        self.assertEqual(publication.homepage_image_path, "assets/images/community-report.png")
        self.assertEqual(placement_position(publication), 1)
        self.assertEqual(self.client.get("/api/hero/").json()[0]["src"],
            "/static/assets/images/community-report.png")

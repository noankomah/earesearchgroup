"""Publishing controls must respect assignments and restricted student accounts."""
import io
import tempfile

from django.contrib.auth.models import Group, Permission, User
from django.contrib.messages import get_messages
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from PIL import Image

from . import models
from .homepage_positions import (HomepagePositionError, assign_homepage_position,
    clear_homepage_position, placement_position, validate_position)


@override_settings(SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False)
class HomepageControlsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.publisher = User.objects.create_user("homepage-publisher")
        cls.editor = User.objects.create_user("homepage-editor")
        cls.outsider = User.objects.create_user("homepage-outsider")
        cls.student = User.objects.create_user("homepage-student")
        names = ("publication", "opportunity", "program", "researchproject", "event")
        permissions = Permission.objects.filter(content_type__app_label="website")
        cls.publisher.user_permissions.set(permissions.filter(codename__in=[
            f"{action}_{name}" for name in names for action in ("view", "change", "publish")]))
        cls.editor.user_permissions.set(permissions.filter(codename__in=[
            f"{action}_{name}" for name in names for action in ("view", "change")]))
        cls.outsider.user_permissions.set(cls.publisher.user_permissions.all())
        # A restricted profile must override accidental broad permissions.
        cls.student.user_permissions.set(permissions)
        shared = {"owner": cls.publisher, "is_published": True,
                  "homepage_image_path": "assets/images/homepage-test.png"}
        cls.publication = models.Publication.objects.create(
            title="Selected report", slug="selected-report", publication_type="Report", **shared)
        cls.opportunity = models.Opportunity.objects.create(
            title="Selected scholarship", slug="selected-scholarship", category="Scholarship", **shared)
        cls.program = models.Program.objects.create(
            title="Selected program", slug="selected-program", cover_path="assets/images/program.png", **shared)
        cls.project = models.ResearchProject.objects.create(
            program=cls.program, title="Selected project", slug="selected-project", **shared)
        cls.event = models.Event.objects.create(title="Selected event", slug="selected-event", **shared)
        cls.student_access = models.ProgramWorkspaceAccess.objects.create(
            user=cls.student, restricted_to_programs=True,
            can_edit_programs=True, can_edit_projects=True)
        cls.student_access.programs.add(cls.program)

    def setUp(self):
        media = tempfile.TemporaryDirectory()
        self.addCleanup(media.cleanup)
        settings_override = override_settings(MEDIA_ROOT=media.name)
        settings_override.enable()
        self.addCleanup(settings_override.disable)

    def records(self):
        return [("publications", self.publication), ("opportunities", self.opportunity),
                ("programs", self.program), ("projects", self.project), ("events", self.event)]

    def toggle_url(self, kind, item):
        return reverse("team-homepage-toggle", args=[kind, item.pk])

    def edit_url(self, kind, item):
        if kind == "programs":
            return reverse("team-program-edit", args=[item.pk])
        if kind == "projects":
            return reverse("team-project-edit", args=[item.pk])
        return reverse("team-edit", args=[kind, item.pk])

    def upload(self):
        output = io.BytesIO()
        Image.new("RGB", (3, 3), "green").save(output, "PNG")
        return SimpleUploadedFile("student-attempt.png", output.getvalue(), content_type="image/png")

    def test_publisher_toggle_handles_all_record_types_without_changing_publication(self):
        self.client.force_login(self.publisher)
        for kind, item in self.records():
            with self.subTest(kind=kind):
                original = (item.title, item.slug, item.homepage_image_path, item.is_published)
                response = self.client.post(self.toggle_url(kind, item), {"homepage_position": 3})
                self.assertEqual(response.status_code, 302)
                item.refresh_from_db()
                self.assertTrue(item.show_on_homepage)
                self.assertEqual(placement_position(item), 3)
                self.assertEqual((item.title, item.slug, item.homepage_image_path, item.is_published), original)
                response = self.client.post(self.toggle_url(kind, item), {"homepage_position": 3})
                self.assertEqual(response.status_code, 302)
                item.refresh_from_db()
                self.assertFalse(item.show_on_homepage)
                self.assertIsNone(placement_position(item))
                self.assertTrue(item.is_published)

    def test_draft_can_be_selected_but_remains_hidden_until_published(self):
        self.opportunity.is_published = False
        self.opportunity.save()
        self.client.force_login(self.publisher)
        self.assertEqual(self.client.post(self.toggle_url("opportunities", self.opportunity), {"homepage_position": 3}).status_code, 302)
        self.opportunity.refresh_from_db()
        self.assertTrue(self.opportunity.show_on_homepage)
        self.assertFalse(self.opportunity.is_published)
        self.assertEqual(self.client.get("/api/hero/").json(), [])
        self.opportunity.is_published = True
        self.opportunity.save()
        self.assertEqual(self.client.get("/api/hero/").json()[0]["title"], self.opportunity.title)

    def test_edit_permission_without_publish_permission_cannot_toggle(self):
        models.Opportunity.objects.filter(pk=self.opportunity.pk).update(owner=self.editor)
        self.client.force_login(self.editor)
        self.assertEqual(self.client.post(self.toggle_url("opportunities", self.opportunity), {"homepage_position": 3}).status_code, 403)
        self.opportunity.refresh_from_db()
        self.assertFalse(self.opportunity.show_on_homepage)

    def test_publish_permission_without_change_permission_cannot_toggle(self):
        user = User.objects.create_user("publish-without-edit")
        user.user_permissions.add(Permission.objects.get(
            content_type__app_label="website", codename="publish_opportunity"))
        models.Opportunity.objects.filter(pk=self.opportunity.pk).update(owner=user)
        self.client.force_login(user)
        self.assertEqual(self.client.post(self.toggle_url("opportunities", self.opportunity), {"homepage_position": 3}).status_code, 403)
        self.opportunity.refresh_from_db()
        self.assertFalse(self.opportunity.show_on_homepage)

    def test_publisher_cannot_toggle_unassigned_records(self):
        self.client.force_login(self.outsider)
        for kind, item in self.records():
            with self.subTest(kind=kind):
                self.assertEqual(self.client.post(self.toggle_url(kind, item), {"homepage_position": 3}).status_code, 404)
                item.refresh_from_db()
                self.assertFalse(item.show_on_homepage)

    def test_editor_group_assignment_allows_authorized_publisher(self):
        group = Group.objects.create(name="Homepage group assignment")
        self.publisher.groups.add(group)
        self.opportunity.owner = self.outsider
        self.opportunity.editor_group = group
        self.opportunity.save()
        self.client.force_login(self.publisher)
        self.assertEqual(self.client.post(self.toggle_url("opportunities", self.opportunity), {"homepage_position": 3}).status_code, 302)
        self.opportunity.refresh_from_db()
        self.assertTrue(self.opportunity.show_on_homepage)

    def test_restricted_student_cannot_toggle_even_with_broad_permissions_and_ownership(self):
        self.client.force_login(self.student)
        for kind, item in self.records():
            with self.subTest(kind=kind):
                type(item).objects.filter(pk=item.pk).update(owner=self.student)
                self.assertEqual(self.client.post(self.toggle_url(kind, item), {"homepage_position": 3}).status_code, 403)
                item.refresh_from_db()
                self.assertFalse(item.show_on_homepage)

    def test_get_request_never_changes_promotion(self):
        self.client.force_login(self.publisher)
        response = self.client.get(self.toggle_url("opportunities", self.opportunity))
        self.assertEqual(response.status_code, 405)
        self.opportunity.refresh_from_db()
        self.assertFalse(self.opportunity.show_on_homepage)

    def test_toggle_requires_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.publisher)
        url = self.toggle_url("opportunities", self.opportunity)
        self.assertEqual(client.post(url).status_code, 403)
        self.opportunity.refresh_from_db()
        self.assertFalse(self.opportunity.show_on_homepage)
        response = client.get(self.edit_url("opportunities", self.opportunity))
        self.assertEqual(response.status_code, 200)
        token = client.cookies["csrftoken"].value
        self.assertEqual(client.post(url, {"homepage_position": 3}, HTTP_X_CSRFTOKEN=token).status_code, 302)
        self.opportunity.refresh_from_db()
        self.assertTrue(self.opportunity.show_on_homepage)

    def test_missing_image_redirects_to_upload_field_without_enabling(self):
        self.opportunity.homepage_image_path = ""
        self.opportunity.save()
        self.client.force_login(self.publisher)
        response = self.client.post(self.toggle_url("opportunities", self.opportunity), {"homepage_position": 3})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, self.edit_url("opportunities", self.opportunity) + "#id_homepage_image")
        self.assertTrue(list(get_messages(response.wsgi_request)))
        self.opportunity.refresh_from_db()
        self.assertFalse(self.opportunity.show_on_homepage)
        self.assertTrue(self.opportunity.is_published)

    def test_existing_program_cover_is_sufficient_and_removal_needs_no_image(self):
        self.program.homepage_image_path = ""
        self.program.save()
        self.client.force_login(self.publisher)
        self.assertEqual(self.client.post(self.toggle_url("programs", self.program), {"homepage_position": 3}).status_code, 302)
        self.program.refresh_from_db()
        self.assertTrue(self.program.show_on_homepage)
        self.program.cover_path = ""
        self.program.save()
        self.assertEqual(self.client.post(self.toggle_url("programs", self.program), {"homepage_position": 3}).status_code, 302)
        self.program.refresh_from_db()
        self.assertFalse(self.program.show_on_homepage)

    def test_inactive_and_anonymous_users_cannot_toggle(self):
        url = self.toggle_url("opportunities", self.opportunity)
        self.assertEqual(self.client.post(url).status_code, 302)
        self.publisher.is_active = False
        self.publisher.save()
        self.client.force_login(self.publisher)
        self.assertIn(self.client.post(url).status_code, (302, 403))
        self.opportunity.refresh_from_db()
        self.assertFalse(self.opportunity.show_on_homepage)

    def test_annotation_offers_publisher_toggle_editor_link_and_no_student_controls(self):
        from .homepage_views import annotate_homepage_controls
        for user, expected in [(self.publisher, "toggle"), (self.editor, "edit"), (self.student, "none")]:
            with self.subTest(role=expected):
                item = models.Opportunity.objects.get(pk=self.opportunity.pk)
                item.owner = user
                item.save()
                annotate_homepage_controls(user, [item], "opportunities")
                toggle = getattr(item, "homepage_toggle_url", "")
                edit = getattr(item, "homepage_edit_url", "")
                if expected == "toggle":
                    self.assertEqual(toggle, self.toggle_url("opportunities", item))
                elif expected == "edit":
                    self.assertFalse(toggle)
                    self.assertTrue(edit.startswith(self.edit_url("opportunities", item)))
                else:
                    self.assertFalse(toggle)
                    self.assertFalse(edit)

    def test_student_forms_hide_promotion_fields_and_ignore_malicious_posted_values(self):
        self.client.force_login(self.student)
        for kind, item in [("programs", self.program), ("projects", self.project)]:
            with self.subTest(kind=kind):
                item.show_on_homepage = True
                item.homepage_image = "homepage/original.png"
                item.homepage_image_path = "assets/images/original-flyer.png"
                item.save()
                assign_homepage_position(item, 3)
                url = self.edit_url(kind, item)
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                for field in ("show_on_homepage", "homepage_image", "homepage_image_path", "homepage_position"):
                    self.assertNotIn(field, response.context["form"].fields)
                data = {"title": item.title + " revised by student", "slug": item.slug, "summary": "Updated description",
                        "body": "", "cover_path": "", "order": 0,
                        "show_on_homepage": "", "homepage_image": self.upload(),
                        "homepage_image_path": "https://example.org/attacker-flyer.png", "homepage_position": 5, "is_published": "on"}
                if kind == "projects":
                    data.update(program=self.program.pk, kind=models.ResearchProject.GENERIC)
                result = self.client.post(url, data)
                self.assertEqual(result.status_code, 302)
                item.refresh_from_db()
                self.assertTrue(item.show_on_homepage)
                self.assertEqual(item.homepage_image.name, "homepage/original.png")
                self.assertEqual(item.homepage_image_path, "assets/images/original-flyer.png")
                self.assertFalse(item.is_published)
                self.assertIn("revised by student", item.title)
                self.assertEqual(placement_position(item), 3)
                clear_homepage_position(item)

    def test_normal_editor_can_request_homepage_selection_but_cannot_publish(self):
        self.opportunity.owner = self.editor
        self.opportunity.save()
        self.client.force_login(self.editor)
        response = self.client.post(self.edit_url("opportunities", self.opportunity), {
            "title": self.opportunity.title, "slug": self.opportunity.slug, "category": "Scholarship",
            "status": "Open", "show_on_homepage": "on", "homepage_position": 3, "is_published": "on",
            "homepage_image_path": "assets/images/requested-flyer.png"})
        self.assertEqual(response.status_code, 302)
        self.opportunity.refresh_from_db()
        self.assertTrue(self.opportunity.show_on_homepage)
        self.assertFalse(self.opportunity.is_published)
        self.assertEqual(self.opportunity.homepage_image_path, "assets/images/requested-flyer.png")
        self.assertEqual(self.client.get("/api/hero/").json(), [])

    def test_student_cannot_clear_hidden_image_path_by_posting_it(self):
        self.client.force_login(self.student)
        for kind, item in [("programs", self.program), ("projects", self.project)]:
            with self.subTest(kind=kind):
                item.show_on_homepage = True
                item.homepage_image = ""
                item.homepage_image_path = ""
                item.cover_path = "assets/images/sole-cover.png"
                item.save()
                data = {"title": "Attempted student change", "slug": item.slug,
                        "summary": "", "body": "", "cover_path": "", "order": 0}
                if kind == "projects":
                    data.update(program=self.program.pk, kind=models.ResearchProject.GENERIC)
                response = self.client.post(self.edit_url(kind, item), data)
                self.assertEqual(response.status_code, 302)
                item.refresh_from_db()
                self.assertEqual(item.cover_path, "assets/images/sole-cover.png")
                self.assertEqual(item.title, "Attempted student change")
                self.assertFalse(item.is_published)
                self.assertTrue(item.show_on_homepage)

    def test_parent_program_visible_through_project_assignment_has_no_unassigned_controls(self):
        self.program.owner = self.outsider
        self.program.save()
        self.client.force_login(self.publisher)
        response = self.client.get(reverse("team-programs"))
        self.assertEqual(response.status_code, 200)
        visible = [item for item in response.context["programs"] if item.pk == self.program.pk]
        self.assertEqual(len(visible), 1)
        self.assertFalse(getattr(visible[0], "homepage_toggle_url", ""))
        self.assertFalse(getattr(visible[0], "homepage_edit_url", ""))
        self.assertContains(response, reverse("team-projects", args=[self.program.pk]))
        self.assertNotContains(response, 'name="homepage_position"')
        self.assertNotContains(response, self.toggle_url("programs", self.program))
        self.assertEqual(self.client.post(self.toggle_url("programs", self.program), {"homepage_position": 3}).status_code, 404)
        self.program.refresh_from_db()
        self.assertFalse(self.program.show_on_homepage)

    def test_selection_requires_an_explicit_replacement_position(self):
        self.client.force_login(self.publisher)
        response = self.client.post(self.toggle_url("opportunities", self.opportunity), follow=True)
        self.assertEqual(response.status_code, 200)
        self.opportunity.refresh_from_db()
        self.assertFalse(self.opportunity.show_on_homepage)
        self.assertIsNone(placement_position(self.opportunity))
        self.assertTrue(list(get_messages(response.wsgi_request)))

    def test_posted_invalid_positions_do_not_change_selection(self):
        self.client.force_login(self.publisher)
        for position in (0, 10, "invalid", "3.5"):
            with self.subTest(position=position):
                response = self.client.post(self.toggle_url("opportunities", self.opportunity),
                    {"homepage_position": position}, follow=True)
                self.assertEqual(response.status_code, 200)
                self.opportunity.refresh_from_db()
                self.assertFalse(self.opportunity.show_on_homepage)
                self.assertIsNone(placement_position(self.opportunity))

    def test_occupied_position_shifts_existing_selection_without_private_titles(self):
        self.program.title = "PRIVATE unrelated selection"
        self.program.save()
        assign_homepage_position(self.program, 3)
        self.client.force_login(self.publisher)
        response = self.client.post(self.toggle_url("opportunities", self.opportunity),
            {"homepage_position": 3}, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(placement_position(self.program), 4)
        self.assertEqual(placement_position(self.opportunity), 3)
        self.opportunity.refresh_from_db()
        self.assertTrue(self.opportunity.show_on_homepage)
        notices = " ".join(str(message) for message in get_messages(response.wsgi_request))
        self.assertNotIn("PRIVATE unrelated selection", notices)

    def test_save_action_moves_selection_and_shifts_other_slides(self):
        self.client.force_login(self.publisher)
        url = self.toggle_url("opportunities", self.opportunity)
        self.client.post(url, {"homepage_position": 3})
        response = self.client.post(url, {"action": "save", "homepage_position": 8})
        self.assertEqual(response.status_code, 302)
        self.opportunity.refresh_from_db()
        self.assertTrue(self.opportunity.show_on_homepage)
        self.assertEqual(placement_position(self.opportunity), 8)
        self.client.post(self.toggle_url("programs", self.program), {"homepage_position": 3})
        self.assertEqual(placement_position(self.program), 3)
        self.client.post(url, {"action": "save", "homepage_position": 3})
        self.assertEqual(placement_position(self.opportunity), 3)
        self.assertEqual(placement_position(self.program), 4)
        self.assertEqual(models.HomepagePlacement.objects.count(), 2)

    def test_all_display_positions_are_valid_and_original_images_can_move(self):
        for position in range(1, 10):
            with self.subTest(position=position):
                self.assertEqual(validate_position(self.opportunity, str(position)), position)
                assign_homepage_position(self.opportunity, position)
                self.assertEqual(placement_position(self.opportunity), position)
                assign_homepage_position(self.opportunity, position)
                self.assertEqual(models.HomepagePlacement.objects.count(), 1)
        for position in (0, 10, 3.5, True, "not a position"):
            with self.subTest(rejected=position), self.assertRaises(HomepagePositionError):
                assign_homepage_position(self.opportunity, position)
        original = models.HeroSlide.objects.create(
            title="Original first image", original_position=1, image_path="assets/images/original.png")
        assign_homepage_position(original, 5)
        self.assertEqual(placement_position(original), 5)
        self.assertEqual(models.HomepagePlacement.objects.count(), 1)
        clear_homepage_position(self.opportunity)
        self.assertEqual(models.HomepagePlacement.objects.count(), 0)

    def test_team_content_form_requires_position_when_selected_and_clears_when_unchecked(self):
        self.client.force_login(self.publisher)
        url = self.edit_url("opportunities", self.opportunity)
        data = {"title": self.opportunity.title, "slug": self.opportunity.slug,
            "category": "Scholarship", "status": "Open", "is_published": "on",
            "show_on_homepage": "on", "homepage_image_path": "assets/images/flyer.png"}
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 200)
        self.assertIn("homepage_position", response.context["form"].errors)
        self.opportunity.refresh_from_db()
        self.assertFalse(self.opportunity.show_on_homepage)
        data["homepage_position"] = 5
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(placement_position(self.opportunity), 5)
        data.pop("show_on_homepage")
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertIsNone(placement_position(self.opportunity))
        self.opportunity.refresh_from_db()
        self.assertFalse(self.opportunity.show_on_homepage)

    def test_form_accepts_occupied_position_and_preserves_other_content(self):
        assign_homepage_position(self.program, 6)
        self.client.force_login(self.publisher)
        response = self.client.post(self.edit_url("opportunities", self.opportunity), {
            "title": "Moved scholarship", "slug": self.opportunity.slug,
            "category": "Scholarship", "status": "Open", "show_on_homepage": "on",
            "is_published": "on", "homepage_position": 6, "homepage_image_path": "assets/images/flyer.png"})
        self.assertEqual(response.status_code, 302)
        self.opportunity.refresh_from_db()
        self.assertEqual(self.opportunity.title, "Moved scholarship")
        self.assertTrue(self.opportunity.show_on_homepage)
        self.assertEqual(placement_position(self.opportunity), 6)
        self.assertEqual(placement_position(self.program), 7)
        self.program.refresh_from_db()
        self.assertEqual(self.program.title, "Selected program")
        self.assertTrue(self.program.is_published)

    def test_original_hero_form_can_reorder_without_changing_its_fallback_identity(self):
        from .forms import HeroSlideForm
        original = models.HeroSlide.objects.create(
            title="Original first image", original_position=1, image_path="assets/images/original.png")
        form = HeroSlideForm(instance=original, data={"title": original.title,
            "image_path": original.image_path, "position": "center center", "homepage_position": 8})
        self.assertFalse(form.fields["homepage_position"].disabled)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        form.save_homepage_position()
        self.assertEqual(placement_position(original), 8)
        original.refresh_from_db()
        self.assertEqual(original.original_position, 1)
        self.assertEqual(models.HomepagePlacement.objects.count(), 0)

    def test_custom_hero_form_can_assign_move_and_clear_replacement_slot(self):
        from .forms import HeroSlideForm
        slide = models.HeroSlide.objects.create(
            title="Custom category flyer", image_path="assets/images/flyer.png", category="opportunities")
        data = {"title": slide.title, "image_path": slide.image_path,
            "position": "center center", "homepage_position": 7}
        form = HeroSlideForm(instance=slide, data=data)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        form.save_homepage_position()
        self.assertEqual(placement_position(slide), 7)
        data["homepage_position"] = 5
        form = HeroSlideForm(instance=slide, data=data)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        form.save_homepage_position()
        self.assertEqual(placement_position(slide), 5)
        data["homepage_position"] = ""
        form = HeroSlideForm(instance=slide, data=data)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        form.save_homepage_position()
        self.assertIsNone(placement_position(slide))

    def test_deleting_selected_content_or_custom_slide_releases_its_position(self):
        # Remove the project before its parent program.
        for kind, item in reversed(self.records()):
            with self.subTest(kind=kind):
                assign_homepage_position(item, 3)
                item.delete()
                self.assertFalse(models.HomepagePlacement.objects.filter(position=3).exists())
        slide = models.HeroSlide.objects.create(
            title="Temporary replacement", image_path="assets/images/temporary.png")
        assign_homepage_position(slide, 5)
        slide.delete()
        self.assertEqual(models.HomepagePlacement.objects.count(), 0)

    def test_database_constraints_preserve_unique_replacement_identities(self):
        from django.contrib.contenttypes.models import ContentType
        content_type = ContentType.objects.get_for_model(self.opportunity)
        for position in (0, 1, 2, 4, 9, 10):
            with self.subTest(position=position), self.assertRaises(IntegrityError):
                with transaction.atomic():
                    models.HomepagePlacement.objects.create(
                        position=position, content_type=content_type, object_id=self.opportunity.pk)
        assign_homepage_position(self.opportunity, 3)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                models.HomepagePlacement.objects.create(
                    position=5, content_type=content_type, object_id=self.opportunity.pk)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                models.HomepagePlacement.objects.create(position=3,
                    content_type=ContentType.objects.get_for_model(self.program), object_id=self.program.pk)
        self.assertEqual(placement_position(self.opportunity), 3)
        self.assertEqual(models.HomepagePlacement.objects.count(), 1)

    def test_admin_forms_expose_selector_and_save_the_same_placement_rules(self):
        self.publisher.is_staff = self.publisher.is_superuser = True
        self.publisher.save()
        self.client.force_login(self.publisher)
        for item in (self.publication, self.opportunity, self.event):
            with self.subTest(model=item._meta.model_name):
                url = reverse(f"admin:website_{item._meta.model_name}_change", args=[item.pk])
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertIn("homepage_position", response.context["adminform"].form.fields)
        original = models.HeroSlide.objects.create(
            title="Admin original", original_position=4, image_path="assets/images/original.png")
        response = self.client.get(reverse("admin:website_heroslide_change", args=[original.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["adminform"].form.fields["homepage_position"].disabled)
        response = self.client.post(reverse("admin:website_opportunity_change", args=[self.opportunity.pk]), {
            "title": self.opportunity.title, "slug": self.opportunity.slug,
            "category": "Scholarship", "status": "Open", "is_published": "on",
            "show_on_homepage": "on", "homepage_position": 7,
            "homepage_image_path": "assets/images/admin-flyer.png", "_save": "Save"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(placement_position(self.opportunity), 7)
        self.opportunity.refresh_from_db()
        self.assertTrue(self.opportunity.show_on_homepage)

"""Concurrent edits preserve private slideshow values and deletion lock order."""
from unittest.mock import patch

from django.contrib.auth.models import User
from django.db.models.query import QuerySet
from django.test import TestCase, override_settings
from django.urls import reverse

from . import models
from .homepage_positions import assign_homepage_position, placement_position, slideshow_order
from .program_forms import ProgramForm, ResearchProjectForm


@override_settings(SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False)
class HomepageConcurrentStudentEditsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.student = User.objects.create_user("concurrent-student")
        cls.publisher = User.objects.create_user("concurrent-publisher")
        cls.program = models.Program.objects.create(title="Research programme", slug="research-programme",
            owner=cls.student, is_published=True, homepage_image="homepage/old.png",
            homepage_image_path="assets/images/old.png")
        cls.project = models.ResearchProject.objects.create(program=cls.program,
            title="Community project", slug="community-project", owner=cls.student, is_published=True,
            homepage_image="homepage/old.png", homepage_image_path="assets/images/old.png")
        access = models.ProgramWorkspaceAccess.objects.create(user=cls.student,
            restricted_to_programs=True, can_edit_programs=True, can_edit_projects=True)
        access.programs.add(cls.program)

    def setUp(self):
        self.client.force_login(self.student)

    def concurrent_promotion_during_student_validation(self, item, form_class, url, data):
        assign_homepage_position(item, 7)
        original_is_valid = form_class.is_valid
        publisher_order = []
        validation_calls = []

        def validate_then_publish(form):
            valid = original_is_valid(form)
            validation_calls.append(valid)
            self.assertTrue(valid, form.errors)
            # The bound form has already loaded and validated the student's old
            # record. A publisher now changes the excluded fields and its order.
            self.assertFalse(form.instance.show_on_homepage)
            type(item).objects.filter(pk=item.pk).update(
                show_on_homepage=True, homepage_image="homepage/publisher-current.png",
                homepage_image_path="assets/images/publisher-current.png", owner=self.publisher)
            current = type(item).objects.get(pk=item.pk)
            assign_homepage_position(current, 1)
            publisher_order[:] = slideshow_order()
            return valid

        with patch.object(form_class, "is_valid", autospec=True, side_effect=validate_then_publish):
            response = self.client.post(url, data)
        self.assertEqual(validation_calls, [True])
        self.assertEqual(response.status_code, 302)
        item.refresh_from_db()
        self.assertEqual(item.title, data["title"])
        self.assertFalse(item.is_published)  # Student changes still need review.
        self.assertTrue(item.show_on_homepage)
        self.assertEqual(item.homepage_image.name, "homepage/publisher-current.png")
        self.assertEqual(item.homepage_image_path, "assets/images/publisher-current.png")
        self.assertEqual(item.owner_id, self.publisher.pk)
        self.assertEqual(placement_position(item), 1)
        self.assertEqual(slideshow_order(), publisher_order)
        self.assertEqual(publisher_order, [7, 1, 2, 3, 4, 5, 6, 8, 9])

    def test_student_program_save_preserves_a_publishers_concurrent_promotion_and_owner(self):
        self.concurrent_promotion_during_student_validation(self.program, ProgramForm,
            reverse("team-program-edit", args=[self.program.pk]), {
                "title": "Student programme revision", "slug": self.program.slug,
                "summary": "Revised text", "body": "", "cover_path": "", "order": 0,
                "show_on_homepage": "", "homepage_position": 9,
                "homepage_image_path": "assets/images/forged.png", "is_published": "on"})

    def test_student_project_save_preserves_a_publishers_concurrent_promotion_and_owner(self):
        self.concurrent_promotion_during_student_validation(self.project, ResearchProjectForm,
            reverse("team-project-edit", args=[self.project.pk]), {
                "program": self.program.pk, "kind": models.ResearchProject.GENERIC,
                "title": "Student project revision", "slug": self.project.slug,
                "summary": "Revised text", "body": "", "cover_path": "", "order": 0,
                "show_on_homepage": "", "homepage_position": 9,
                "homepage_image_path": "assets/images/forged.png", "is_published": "on"})


@override_settings(SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False)
class HomepageAdminDeletionLocksTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.administrator = User.objects.create_superuser("deletion-lock-admin", "admin@example.org", "test-only-password")

    def setUp(self):
        self.client.force_login(self.administrator)

    def records(self):
        return [
            models.Publication.objects.create(title="Selected report", slug="deletion-report", publication_type="Report"),
            models.Opportunity.objects.create(title="Selected opportunity", slug="deletion-opportunity"),
            models.Event.objects.create(title="Selected event", slug="deletion-event"),
            models.HeroSlide.objects.create(title="Selected custom image", image_path="assets/images/custom.png"),
        ]

    def test_individual_admin_deletion_locks_before_cascading_selected_record(self):
        from .homepage_positions import lock_slideshow_state
        for item in self.records():
            with self.subTest(model=item._meta.model_name):
                assign_homepage_position(item, 7)
                assign_homepage_position(item, 1)
                previous_order = slideshow_order()
                previous_pk = item.pk
                events = []
                actual_delete = type(item).delete

                def record_lock():
                    events.append("lock")
                    return lock_slideshow_state()

                def checked_delete(instance, *args, **kwargs):
                    self.assertEqual(events, ["lock"])
                    events.append("delete")
                    return actual_delete(instance, *args, **kwargs)

                with patch("website.admin.lock_slideshow_state", side_effect=record_lock), patch.object(
                        type(item), "delete", autospec=True, side_effect=checked_delete):
                    response = self.client.post(reverse(f"admin:website_{item._meta.model_name}_delete",
                        args=[item.pk]), {"post": "yes"})
                self.assertEqual(response.status_code, 302)
                self.assertEqual(events, ["lock", "delete"])
                self.assertFalse(type(item).objects.filter(pk=previous_pk).exists())
                self.assertFalse(models.HomepagePlacement.objects.exists())
                self.assertEqual(slideshow_order(), previous_order)

    def test_bulk_admin_deletion_locks_before_queryset_cascade(self):
        from .homepage_positions import lock_slideshow_state
        items = [models.Opportunity.objects.create(title=f"Selected opportunity {number}", slug=f"bulk-deletion-{number}")
                 for number in range(2)]
        for item, position in zip(items, (3, 7)):
            assign_homepage_position(item, position)
        before = slideshow_order()
        events = []
        actual_delete = QuerySet.delete

        def record_lock():
            events.append("lock")
            return lock_slideshow_state()

        def checked_delete(queryset, *args, **kwargs):
            if queryset.model is models.Opportunity:
                self.assertEqual(events, ["lock"])
                events.append("queryset-delete")
            return actual_delete(queryset, *args, **kwargs)

        with patch("website.admin.lock_slideshow_state", side_effect=record_lock), patch.object(
                QuerySet, "delete", autospec=True, side_effect=checked_delete):
            response = self.client.post(reverse("admin:website_opportunity_changelist"), {
                "action": "delete_selected", "_selected_action": [item.pk for item in items], "post": "yes"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(events, ["lock", "queryset-delete"])
        self.assertFalse(models.Opportunity.objects.filter(pk__in=[item.pk for item in items]).exists())
        self.assertFalse(models.HomepagePlacement.objects.exists())
        self.assertEqual(slideshow_order(), before)

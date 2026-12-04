"""Student workspace grants are enforced beyond the navigation and model permissions."""
import io
import tempfile

from django.contrib.auth.models import Group, Permission, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from .models import (
    ContentBlock, DonationSettings, Event, HeroSlide, Opportunity, Plant,
    PlantImage, PlantRevision, Program, ProgramWorkspaceAccess, Publication,
    ResearchProject, TeamMember,
)


@override_settings(SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False)
class StudentWorkspaceAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.student = User.objects.create_user("restricted-student", password="Student-preview-4729")
        cls.admin = User.objects.create_superuser("workspace-administrator", "admin@example.org", password=None)
        cls.access = ProgramWorkspaceAccess.objects.create(
            user=cls.student, restricted_to_programs=True,
            can_edit_projects=True, can_edit_plants=True, can_add_plants=True,
        )
        cls.program = Program.objects.create(title="Assigned community research", slug="assigned-community")
        cls.other_program = Program.objects.create(title="Private capacity programme", slug="private-capacity")
        cls.project = ResearchProject.objects.create(
            program=cls.program, title="Assigned collection", slug="assigned-collection",
            kind=ResearchProject.PLANT_REPOSITORY,
        )
        cls.other_project = ResearchProject.objects.create(
            program=cls.other_program, title="Unassigned collection", slug="unassigned-collection",
            kind=ResearchProject.PLANT_REPOSITORY,
        )
        cls.plant = Plant.objects.create(project=cls.project, common_name="Assigned draft plant", slug="assigned-draft")
        cls.other_plant = Plant.objects.create(project=cls.other_project, common_name="Unassigned draft plant", slug="other-draft")
        cls.access.programs.add(cls.program)
        cls.broad_group = Group.objects.create(name="Accidentally broad student permissions")
        cls.broad_group.permissions.set(Permission.objects.filter(content_type__app_label__in=["website", "auth"]))

    def setUp(self):
        self.media = tempfile.TemporaryDirectory()
        self.addCleanup(self.media.cleanup)
        override = override_settings(MEDIA_ROOT=self.media.name)
        override.enable()
        self.addCleanup(override.disable)
        self.client.force_login(self.student)

    def enable(self, **changes):
        for field, value in changes.items():
            setattr(self.access, field, value)
        self.access.save(update_fields=list(changes))

    def grant_broad_permissions(self):
        self.student.groups.add(self.broad_group)
        self.student.user_permissions.set(Permission.objects.filter(content_type__app_label="website"))

    def project_data(self, **extra):
        data = {"program": self.program.pk, "title": "Revised collection", "slug": self.project.slug,
                "kind": ResearchProject.PLANT_REPOSITORY, "summary": "Revised description", "body": "", "order": 0}
        data.update(extra)
        return data

    def plant_data(self, **extra):
        data = {"project": self.project.pk, "slug": self.plant.slug, "common_name": "Submitted plant name",
                "botanical_name": "Example botanical name", "local_names": "Local name", "description": "New description",
                "documented_uses": "Documented traditional use", "references": "https://example.org/source", "order": 0,
                "images-TOTAL_FORMS": 0, "images-INITIAL_FORMS": 0, "images-MIN_NUM_FORMS": 0, "images-MAX_NUM_FORMS": 1000}
        data.update(extra)
        return data

    def upload(self):
        output = io.BytesIO()
        Image.new("RGB", (3, 3), "green").save(output, "PNG")
        return SimpleUploadedFile("student-test.png", output.getvalue(), content_type="image/png")

    def assert_denied(self, response):
        self.assertIn(response.status_code, (403, 404))

    def test_fresh_restricted_profile_grants_viewing_without_any_edit_or_create_actions(self):
        reader = User.objects.create_user("new-restricted-reader")
        access = ProgramWorkspaceAccess.objects.create(user=reader, restricted_to_programs=True)
        access.programs.add(self.program)
        for flag in ["can_edit_programs", "can_edit_projects", "can_add_projects", "can_edit_plants", "can_add_plants"]:
            with self.subTest(flag=flag):
                self.assertIs(getattr(access, flag), False)
        self.client.force_login(reader)
        self.assertEqual(self.client.get(reverse("team-projects", args=[self.program.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("team-plants", args=[self.project.pk])).status_code, 200)
        for path in [reverse("team-program-edit", args=[self.program.pk]),
                     reverse("team-project-edit", args=[self.project.pk]),
                     reverse("team-project-create", args=[self.program.pk]),
                     reverse("team-plant-edit", args=[self.plant.pk]),
                     reverse("team-plant-create", args=[self.project.pk])]:
            with self.subTest(path=path):
                self.assert_denied(self.client.get(path))

    def test_assignment_alone_opens_its_subtree_without_groups_permissions_or_ownership(self):
        self.assertFalse(self.student.groups.exists())
        self.assertFalse(self.student.user_permissions.exists())
        for path in [reverse("team-programs"), reverse("team-projects", args=[self.program.pk]),
                     reverse("team-project-edit", args=[self.project.pk]),
                     reverse("team-plants", args=[self.project.pk]), reverse("team-plant-edit", args=[self.plant.pk])]:
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)
        hub = self.client.get(reverse("team-programs"))
        self.assertEqual([item.pk for item in hub.context["programs"]], [self.program.pk])
        self.assertNotContains(hub, self.other_program.title)

    def test_dashboard_lands_on_the_only_assigned_programme(self):
        self.assertRedirects(self.client.get(reverse("team-dashboard")), reverse("team-projects", args=[self.program.pk]))

    def test_multiple_or_zero_assignments_use_the_scoped_programme_picker(self):
        self.access.programs.add(self.other_program)
        self.assertRedirects(self.client.get(reverse("team-dashboard")), reverse("team-programs"))
        self.access.programs.clear()
        self.assertRedirects(self.client.get(reverse("team-dashboard")), reverse("team-programs"))
        hub = self.client.get(reverse("team-programs"))
        self.assertEqual(list(hub.context["programs"]), [])
        self.assertNotContains(hub, self.program.title)
        self.assertNotContains(hub, self.other_program.title)

    def test_login_cannot_be_sent_to_an_unrelated_workspace_or_admin(self):
        for next_path in [reverse("admin:index"), reverse("team-edit", args=["publications", 12345]),
                          reverse("team-projects", args=[self.other_program.pk])]:
            with self.subTest(next_path=next_path):
                self.client.logout()
                response = self.client.post(reverse("login") + "?next=" + next_path, {
                    "username": self.student.username, "password": "Student-preview-4729", "next": next_path,
                })
                self.assertRedirects(response, reverse("team-projects", args=[self.program.pk]))

    def test_restricted_navigation_excludes_full_team_admin_and_payment_links(self):
        self.grant_broad_permissions()
        response = self.client.get(reverse("team-projects", args=[self.program.pk]))
        self.assertContains(response, self.program.title)
        self.assertContains(response, reverse("password-change"))
        self.assertContains(response, reverse("logout"))
        for link in [reverse("admin:index"), reverse("admin:website_donationsettings_changelist")]:
            self.assertNotContains(response, f'href="{link}"')
        self.assertNotContains(response, ">My content</a>")
        self.assertNotContains(response, self.other_program.title)

    def test_broad_permissions_and_ownership_do_not_open_unassigned_programs_projects_or_plants(self):
        self.grant_broad_permissions()
        for model, pk in [(Program, self.other_program.pk), (ResearchProject, self.other_project.pk), (Plant, self.other_plant.pk)]:
            model.objects.filter(pk=pk).update(owner=self.student, editor_group=self.broad_group)
        paths = [reverse("team-projects", args=[self.other_program.pk]),
                 reverse("team-program-preview", args=[self.other_program.pk]),
                 reverse("team-program-edit", args=[self.other_program.pk]),
                 reverse("team-project-edit", args=[self.other_project.pk]),
                 reverse("team-project-preview", args=[self.other_project.pk]),
                 reverse("team-plants", args=[self.other_project.pk]),
                 reverse("team-plant-edit", args=[self.other_plant.pk]),
                 reverse("team-plant-preview", args=[self.other_plant.pk])]
        for path in paths:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assert_denied(response)
                self.assertNotContains(response, self.other_program.title, status_code=response.status_code)

    def test_broad_permissions_cannot_open_or_submit_old_team_editors(self):
        self.grant_broad_permissions()
        entries = [
            ("publications", Publication.objects.create(owner=self.student, title="Private publication", slug="private-publication", publication_type="Blog")),
            ("opportunities", Opportunity.objects.create(owner=self.student, title="Private opportunity", slug="private-opportunity", category="Other")),
            ("people", TeamMember.objects.create(owner=self.student, name="Private person", role="Editor", section="team")),
            ("content", ContentBlock.objects.create(owner=self.student, key="private-block", page="home", label="Private block", value="Unchanged")),
            ("hero", HeroSlide.objects.create(owner=self.student, title="Private hero", image_path="/static/test.png")),
            ("events", Event.objects.create(owner=self.student, title="Private event", slug="private-event")),
        ]
        for kind, obj in entries:
            for method in [self.client.get, self.client.post]:
                with self.subTest(kind=kind, method=method.__name__):
                    self.assert_denied(method(reverse("team-edit", args=[kind, obj.pk])))
            self.assert_denied(self.client.post(reverse("team-create", args=[kind]), {"title": "Attempted new record"}))
        entries[3][1].refresh_from_db()
        self.assertEqual(entries[3][1].value, "Unchanged")

    def test_staff_and_donation_permissions_do_not_allow_restricted_accounts_into_admin(self):
        self.grant_broad_permissions()
        self.student.is_staff = True
        self.student.save(update_fields=["is_staff"])
        DonationSettings.objects.get_or_create(pk=1)
        paths = [reverse("admin:index"), reverse("admin:auth_user_changelist"),
                 reverse("admin:website_donationsettings_change", args=[1]), reverse("admin:website_donation_changelist")]
        for path in paths:
            with self.subTest(path=path):
                self.assertIn(self.client.get(path).status_code, (302, 403))
        original = DonationSettings.objects.get(pk=1).page_title
        response = self.client.post(reverse("admin:website_donationsettings_change", args=[1]), {"page_title": "Student changed payment settings"})
        self.assertIn(response.status_code, (302, 403))
        self.assertEqual(DonationSettings.objects.get(pk=1).page_title, original)

    def test_programme_edit_is_opt_in_and_new_programme_creation_is_always_denied(self):
        self.grant_broad_permissions()
        edit_path = reverse("team-program-edit", args=[self.program.pk])
        self.assert_denied(self.client.get(edit_path))
        self.enable(can_edit_programs=True)
        self.assertEqual(self.client.get(edit_path).status_code, 200)
        self.assert_denied(self.client.get(reverse("team-program-create")))
        self.assert_denied(self.client.post(reverse("team-program-create"), {
            "title": "Attempted programme", "slug": "attempted-programme", "order": 0,
        }))
        self.assertFalse(Program.objects.filter(slug="attempted-programme").exists())
        self.enable(can_edit_programs=False)
        self.assert_denied(self.client.get(edit_path))

    def test_project_edit_toggle_takes_effect_on_next_request(self):
        path = reverse("team-project-edit", args=[self.project.pk])
        self.assertEqual(self.client.get(path).status_code, 200)
        self.enable(can_edit_projects=False)
        self.assert_denied(self.client.get(path))
        self.assert_denied(self.client.post(path, self.project_data(title="Disallowed edit")))
        self.project.refresh_from_db()
        self.assertEqual(self.project.title, "Assigned collection")
        self.assertEqual(self.client.get(reverse("team-projects", args=[self.program.pk])).status_code, 200)
        self.enable(can_edit_projects=True)
        self.assertEqual(self.client.get(path).status_code, 200)

    def test_project_creation_requires_its_own_toggle_and_creates_only_an_unpublished_assigned_project(self):
        path = reverse("team-project-create", args=[self.program.pk])
        self.assert_denied(self.client.get(path))
        self.enable(can_add_projects=True)
        self.assertEqual(self.client.get(path).status_code, 200)
        self.grant_broad_permissions()
        response = self.client.post(path, self.project_data(
            slug="student-new-project", title="Student new project", is_published="on", owner=self.admin.pk,
            editor_group=self.broad_group.pk,
        ))
        created = ResearchProject.objects.get(slug="student-new-project")
        self.assertRedirects(response, reverse("team-project-home", args=[created.pk]))
        self.assertEqual(created.program, self.program)
        self.assertFalse(created.is_published)
        self.assertNotEqual(created.owner, self.admin)
        self.assertIsNone(created.editor_group)
        self.assert_denied(self.client.get(reverse("team-project-create", args=[self.other_program.pk])))

    def test_project_cannot_be_moved_to_an_unassigned_programme_by_overposting(self):
        self.grant_broad_permissions()
        response = self.client.post(reverse("team-project-edit", args=[self.project.pk]), self.project_data(program=self.other_program.pk))
        self.assertEqual(response.status_code, 200)
        self.assertIn("program", response.context["form"].errors)
        self.project.refresh_from_db()
        self.assertEqual(self.project.program, self.program)
        self.assertEqual(self.project.title, "Assigned collection")

    def test_plant_edit_and_creation_are_independent_admin_controls(self):
        self.grant_broad_permissions()
        edit_path = reverse("team-plant-edit", args=[self.plant.pk])
        create_path = reverse("team-plant-create", args=[self.project.pk])
        self.enable(can_edit_plants=False, can_add_plants=False)
        for path in [edit_path, create_path]:
            self.assert_denied(self.client.get(path))
            self.assert_denied(self.client.post(path, self.plant_data(slug="forbidden-plant")))
        self.assertFalse(Plant.objects.filter(slug="forbidden-plant").exists())
        self.assertFalse(PlantRevision.objects.filter(plant=self.plant).exists())
        self.enable(can_add_plants=True)
        self.assertEqual(self.client.get(create_path).status_code, 200)
        self.assert_denied(self.client.get(edit_path))
        self.enable(can_edit_plants=True, can_add_plants=False)
        self.assertEqual(self.client.get(edit_path).status_code, 200)
        self.assert_denied(self.client.get(create_path))

    def test_student_submission_is_staged_and_publishing_overposts_or_review_routes_cannot_bypass_review(self):
        self.grant_broad_permissions()
        self.plant.is_published = True
        self.plant.save(update_fields=["is_published"])
        response = self.client.post(reverse("team-plant-edit", args=[self.plant.pk]), self.plant_data(
            is_published="on", owner=self.admin.pk, editor_group=self.broad_group.pk,
        ))
        self.assertRedirects(response, reverse("team-plants", args=[self.project.pk]))
        self.plant.refresh_from_db()
        self.assertEqual(self.plant.common_name, "Assigned draft plant")
        self.assertTrue(self.plant.is_published)
        self.assertIsNone(self.plant.owner)
        revision = PlantRevision.objects.get(plant=self.plant)
        self.assertEqual(revision.data["common_name"], "Submitted plant name")
        self.assertEqual(revision.submitted_by, self.student)
        self.assertNotIn("_owner_id", revision.data)
        for action in ["publish", "reject"]:
            self.assert_denied(self.client.post(reverse("team-plant-review", args=[self.plant.pk]), {"action": action}))
        self.assertTrue(PlantRevision.objects.filter(plant=self.plant).exists())

    def test_plant_parent_overposting_rejects_a_move_even_with_other_programme_access(self):
        self.access.programs.add(self.other_program)
        response = self.client.post(reverse("team-plant-edit", args=[self.plant.pk]), self.plant_data(project=self.other_project.pk))
        self.assertEqual(response.status_code, 200)
        self.assertIn("project", response.context["form"].errors)
        self.plant.refresh_from_db()
        self.assertEqual(self.plant.project, self.project)
        self.assertFalse(PlantRevision.objects.filter(plant=self.plant).exists())

    def test_private_plant_images_and_previews_require_the_active_programme_grant(self):
        own_image = PlantImage.objects.create(plant=self.plant, image=self.upload())
        other_image = PlantImage.objects.create(plant=self.other_plant, image=self.upload())
        preview = reverse("team-plant-preview", args=[self.plant.pk])
        self.assertEqual(self.client.get(own_image.get_absolute_url()).status_code, 200)
        self.assertEqual(self.client.get(other_image.get_absolute_url()).status_code, 404)
        response = self.client.get(preview)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "private, no-store")
        self.access.programs.clear()
        self.assertEqual(self.client.get(own_image.get_absolute_url()).status_code, 404)
        self.assert_denied(self.client.get(preview))
        self.assert_denied(self.client.post(reverse("team-plant-edit", args=[self.plant.pk]), self.plant_data()))
        self.assertFalse(PlantRevision.objects.filter(plant=self.plant).exists())

    def test_nonrestricted_team_member_keeps_the_existing_dashboard(self):
        user = User.objects.create_user("existing-team-editor")
        ProgramWorkspaceAccess.objects.create(user=user, restricted_to_programs=False)
        user.user_permissions.add(Permission.objects.get(content_type__app_label="website", codename="change_publication"))
        publication = Publication.objects.create(owner=user, title="Existing assigned publication", slug="existing-assigned", publication_type="Blog")
        self.client.force_login(user)
        response = self.client.get(reverse("team-dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, publication.title)
        self.assertContains(response, "Publications")
        section = self.client.get(reverse("team-section", args=["publications"]))
        self.assertContains(section, publication.title)
        self.assertEqual(self.client.get(reverse("team-edit", args=["publications", publication.pk])).status_code, 200)

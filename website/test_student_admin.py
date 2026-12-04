"""Student program restrictions can be safely configured from the real User admin."""
from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from .models import Program, ProgramWorkspaceAccess


@override_settings(SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False)
class StudentProgramAdminTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.administrator = User.objects.create_superuser(
            "student-access-administrator", "admin@example.test", password=None,
        )
        cls.student = User.objects.create_user("existing-program-student")
        cls.program = Program.objects.create(title="Assigned Community Research", slug="admin-community")
        cls.other_program = Program.objects.create(title="Other Research Capacity", slug="admin-capacity")
        cls.access = ProgramWorkspaceAccess.objects.create(user=cls.student, restricted_to_programs=True)
        cls.access.programs.add(cls.program)

    def setUp(self):
        self.client.force_login(self.administrator)

    def add_data(self, username="new-program-student", programs=None, **extra):
        data = {
            "username": username,
            "usable_password": "true",
            "password1": "Example-only.95!plums",
            "password2": "Example-only.95!plums",
            "email": "student@example.test",
            "is_active": "on",
            "program_workspace_access-TOTAL_FORMS": "1",
            "program_workspace_access-INITIAL_FORMS": "0",
            "program_workspace_access-MIN_NUM_FORMS": "0",
            "program_workspace_access-MAX_NUM_FORMS": "1",
            "program_workspace_access-0-restricted_to_programs": "on",
            "program_workspace_access-0-programs": [str(pk) for pk in (programs or [])],
            "_save": "Save",
        }
        data.update(extra)
        return data

    def change_data(self, **extra):
        data = {
            "username": self.student.username,
            "is_active": "on",
            "date_joined_0": self.student.date_joined.strftime("%Y-%m-%d"),
            "date_joined_1": self.student.date_joined.strftime("%H:%M:%S"),
            "program_workspace_access-TOTAL_FORMS": "1",
            "program_workspace_access-INITIAL_FORMS": "1",
            "program_workspace_access-MIN_NUM_FORMS": "0",
            "program_workspace_access-MAX_NUM_FORMS": "1",
            "program_workspace_access-0-id": str(self.access.pk),
            "program_workspace_access-0-user": str(self.student.pk),
            "program_workspace_access-0-restricted_to_programs": "on",
            "program_workspace_access-0-programs": [str(self.program.pk)],
            "_save": "Save",
        }
        data.update(extra)
        return data

    def assert_form_rejected(self, response):
        self.assertEqual(response.status_code, 200)
        errors = response.context["adminform"].form.errors
        inline_errors = any(
            any(inline.formset.errors) or inline.formset.non_form_errors()
            for inline in response.context["inline_admin_formsets"]
        )
        self.assertTrue(errors or inline_errors)

    def test_user_add_exposes_inline_and_saves_programs_and_explicit_actions_without_groups(self):
        add_url = reverse("admin:auth_user_add")
        response = self.client.get(add_url)
        self.assertContains(response, "Student program access")
        self.assertContains(response, 'name="program_workspace_access-0-programs"')
        response = self.client.post(add_url, self.add_data(
            programs=[self.program.pk],
            **{"program_workspace_access-0-can_edit_plants": "on", "program_workspace_access-0-can_add_plants": "on"},
        ))
        self.assertEqual(response.status_code, 302)
        user = User.objects.get(username="new-program-student")
        access = user.program_workspace_access
        self.assertTrue(user.is_active)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertFalse(user.groups.exists())
        self.assertFalse(user.user_permissions.exists())
        self.assertTrue(access.restricted_to_programs)
        self.assertEqual(list(access.programs.all()), [self.program])
        self.assertTrue(access.can_edit_plants)
        self.assertTrue(access.can_add_plants)
        self.assertFalse(access.can_edit_programs)
        self.assertFalse(access.can_edit_projects)
        self.assertFalse(access.can_add_projects)

    def test_admin_reassignment_changes_the_current_student_session_scope_immediately(self):
        student_client = Client()
        student_client.force_login(self.student)
        previous_url = reverse("team-projects", args=[self.program.pk])
        next_url = reverse("team-projects", args=[self.other_program.pk])
        self.assertEqual(student_client.get(previous_url).status_code, 200)
        self.assertIn(student_client.get(next_url).status_code, (403, 404))

        response = self.client.post(reverse("admin:auth_user_change", args=[self.student.pk]), self.change_data(**{
            "program_workspace_access-0-programs": [str(self.other_program.pk)],
        }))
        self.assertEqual(response.status_code, 302)
        self.access.refresh_from_db()
        self.assertEqual(list(self.access.programs.all()), [self.other_program])
        self.assertIn(student_client.get(previous_url).status_code, (403, 404))
        self.assertEqual(student_client.get(next_url).status_code, 200)
        self.assertRedirects(student_client.get(reverse("team-dashboard")), next_url)

    def test_user_add_rejects_restricted_accounts_with_staff_or_superuser_status(self):
        for field in ("is_staff", "is_superuser"):
            with self.subTest(account_flag=field):
                username = f"invalid-student-{field}"
                response = self.client.post(reverse("admin:auth_user_add"), self.add_data(
                    username=username, programs=[self.program.pk], **{field: "on"},
                ))
                self.assert_form_rejected(response)
                self.assertFalse(User.objects.filter(username=username).exists())

    def test_user_change_rejects_staff_or_superuser_status_while_restriction_remains(self):
        url = reverse("admin:auth_user_change", args=[self.student.pk])
        for field in ("is_staff", "is_superuser"):
            with self.subTest(account_flag=field):
                response = self.client.post(url, self.change_data(**{field: "on"}))
                self.assert_form_rejected(response)
                self.student.refresh_from_db()
                self.access.refresh_from_db()
                self.assertFalse(self.student.is_staff)
                self.assertFalse(self.student.is_superuser)
                self.assertTrue(self.access.restricted_to_programs)
                self.assertEqual(list(self.access.programs.all()), [self.program])

    def test_omitting_inline_rows_does_not_bypass_existing_restriction_validation(self):
        url = reverse("admin:auth_user_change", args=[self.student.pk])
        for field in ("is_staff", "is_superuser"):
            with self.subTest(account_flag=field):
                response = self.client.post(url, self.change_data(**{
                    field: "on",
                    "program_workspace_access-TOTAL_FORMS": "0",
                    "program_workspace_access-INITIAL_FORMS": "0",
                }))
                self.assert_form_rejected(response)
                self.assertContains(response, "Student program accounts cannot have Staff status or Superuser status")
                self.student.refresh_from_db()
                self.access.refresh_from_db()
                self.assertFalse(self.student.is_staff)
                self.assertFalse(self.student.is_superuser)
                self.assertTrue(self.access.restricted_to_programs)

    def test_restricted_account_can_be_created_without_programs_or_actions(self):
        response = self.client.post(reverse("admin:auth_user_add"), self.add_data())
        self.assertEqual(response.status_code, 302)
        student = User.objects.get(username="new-program-student")
        access = student.program_workspace_access
        self.assertTrue(access.restricted_to_programs)
        self.assertFalse(access.programs.exists())
        for field in ("can_edit_programs", "can_edit_projects", "can_add_projects", "can_edit_plants", "can_add_plants"):
            self.assertFalse(getattr(access, field), field)
        self.client.force_login(student)
        self.assertRedirects(self.client.get(reverse("team-dashboard")), reverse("team-programs"))
        self.assertEqual(list(self.client.get(reverse("team-programs")).context["programs"]), [])
        self.assertIn(self.client.get(reverse("team-projects", args=[self.program.pk])).status_code, (403, 404))

    def test_users_list_shows_assignment_summaries_and_filters_restricted_accounts(self):
        unassigned = User.objects.create_user("awaiting-student-assignment")
        ProgramWorkspaceAccess.objects.create(user=unassigned, restricted_to_programs=True)
        ordinary = User.objects.create_user("normal-team-member")
        ProgramWorkspaceAccess.objects.create(user=ordinary, restricted_to_programs=False)
        url = reverse("admin:auth_user_changelist")
        response = self.client.get(url, {"student_program_access": "restricted"})
        self.assertEqual(set(response.context["cl"].result_list), {self.student, unassigned})
        self.assertContains(response, self.program.title)
        self.assertContains(response, "awaiting program assignment")
        response = self.client.get(url, {"student_program_access": "normal"})
        self.assertEqual(set(response.context["cl"].result_list), {self.administrator, ordinary})
        self.assertContains(response, "Normal team access")

    def test_admin_can_explicitly_remove_restriction_before_changing_account_type(self):
        data = self.change_data(is_staff="on")
        data.pop("program_workspace_access-0-restricted_to_programs")
        response = self.client.post(reverse("admin:auth_user_change", args=[self.student.pk]), data)
        self.assertEqual(response.status_code, 302)
        self.student.refresh_from_db()
        self.access.refresh_from_db()
        self.assertTrue(self.student.is_staff)
        self.assertFalse(self.access.restricted_to_programs)

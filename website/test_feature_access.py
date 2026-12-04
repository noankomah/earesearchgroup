"""Integration boundaries between payments, public navigation and team content."""
import io
import tempfile
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth.models import Group, Permission, User
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Donation, DonationSettings, Plant, Program, ResearchProject
from .donation_models import encrypt_donation_secret


class DonateControlParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.controls = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if "feature-donate-button" in attributes.get("class", "").split():
            self.controls.append((tag, attributes))


@override_settings(SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False)
class FeatureAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_site", stdout=io.StringIO())
        cls.superuser = User.objects.create_superuser("feature-admin", "admin@example.org", password=None)
        cls.operations = User.objects.create_user("operations-officer", is_staff=True)
        cls.operations.user_permissions.set(Permission.objects.filter(
            content_type__app_label="website",
            codename__in=["manage_donation_settings", "view_donationsettings",
                          "change_donationsettings", "view_donation"],
        ))
        # Team content permissions must not become unrestricted admin access.
        cls.operations.groups.add(Group.objects.get(name="Team authors"))
        cls.program_editor = User.objects.create_user("program-editor")
        cls.program_editor.groups.add(Group.objects.get(name="Program editors"))
        cls.plant_editor = User.objects.create_user("plant-editor")
        cls.plant_editor.groups.add(Group.objects.get(name="Plant editors"))
        cls.unassigned_editor = User.objects.create_user("unassigned-plant-editor")
        cls.unassigned_editor.groups.add(Group.objects.get(name="Plant editors"))
        cls.member = User.objects.create_user("ordinary-team-member")

        cls.program = Program.objects.create(title="Assigned programme only", slug="assigned-programme-only",
                                             owner=cls.program_editor)
        cls.project = ResearchProject.objects.create(
            program=cls.program, title="Assigned plant collection", slug="assigned-plant-collection",
            kind=ResearchProject.PLANT_REPOSITORY,
        )
        cls.plant = Plant.objects.create(project=cls.project, slug="assigned-plant", common_name="Assigned plant",
                                        owner=cls.plant_editor)
        cls.unrelated_program = Program.objects.create(title="Unrelated unpublished programme",
                                                       slug="unrelated-unpublished-programme")

    def donate_control(self, response):
        parser = DonateControlParser()
        parser.feed(response.content.decode())
        self.assertEqual(len(parser.controls), 1)
        return parser.controls[0]

    def test_operations_officer_can_open_payment_admin_and_read_donations(self):
        self.client.force_login(self.operations)
        for path in [reverse("admin:index"), reverse("admin:website_donationsettings_changelist"),
                     reverse("admin:website_donationsettings_change", args=[1]),
                     reverse("admin:website_donation_changelist")]:
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)

    def test_operations_officer_cannot_escalate_team_permissions_into_other_admin_models(self):
        self.client.force_login(self.operations)
        index = self.client.get(reverse("admin:index"))
        self.assertNotContains(index, reverse("admin:auth_user_changelist"))
        self.assertNotContains(index, reverse("admin:website_publication_changelist"))
        for path in [reverse("admin:auth_user_changelist"), reverse("admin:auth_user_add"),
                     reverse("admin:website_publication_changelist"), reverse("admin:website_publication_add")]:
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 403)
        autocomplete = self.client.get(reverse("admin:autocomplete"), {
            "app_label": "website", "model_name": "publication", "field_name": "owner", "term": "admin",
        })
        self.assertEqual(autocomplete.status_code, 403)

    def test_superuser_retains_full_admin_and_autocomplete_access(self):
        self.client.force_login(self.superuser)
        for path in [reverse("admin:index"), reverse("admin:auth_user_changelist"),
                     reverse("admin:website_publication_changelist"), reverse("admin:website_publication_add"),
                     reverse("admin:website_donationsettings_change", args=[1])]:
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)
        self.assertEqual(self.client.get(reverse("admin:autocomplete"), {
            "app_label": "website", "model_name": "publication", "field_name": "owner", "term": "admin",
        }).status_code, 200)

    def test_default_donate_control_is_disabled_for_visitors_and_signed_in_members(self):
        self.assertFalse(DonationSettings.objects.get(pk=1).is_available())
        pages = ["/", reverse("programs-home"), reverse("legacy-who-we-are"), reverse("survey")]
        for user in [None, self.member]:
            self.client.logout()
            if user:
                self.client.force_login(user)
            for path in pages:
                with self.subTest(user=user, path=path):
                    response = self.client.get(path)
                    self.assertEqual(response.status_code, 200)
                    tag, attributes = self.donate_control(response)
                    self.assertEqual(tag, "button")
                    self.assertIn("disabled", attributes)
                    self.assertEqual(attributes.get("aria-disabled"), "true")
                    self.assertNotIn("href", attributes)

    def test_disabled_gateway_rejects_direct_submission_without_creating_payment(self):
        with patch("website.donation_views.initialize_transaction") as checkout:
            response = self.client.post(reverse("donate"), {
                "amount": "50.00", "donor_email": "donor@example.org", "donor_name": "Example donor",
            })
        self.assertEqual(response.status_code, 503)
        self.assertFalse(Donation.objects.exists())
        checkout.assert_not_called()

    def test_valid_enabled_test_configuration_changes_navigation_without_calling_paystack(self):
        configuration = DonationSettings.objects.get(pk=1)
        configuration.public_key = "pk_test_1234567890abcdef"
        configuration.encrypted_secret_key = encrypt_donation_secret("sk_test_1234567890abcdef")
        configuration.enabled = True
        configuration.save()
        self.assertTrue(configuration.is_available())
        with patch("website.paystack._request") as provider_request:
            for path in ["/", reverse("programs-home"), reverse("donate")]:
                with self.subTest(path=path):
                    response = self.client.get(path)
                    self.assertEqual(response.status_code, 200)
                    tag, attributes = self.donate_control(response)
                    self.assertEqual(tag, "a")
                    self.assertEqual(attributes.get("href"), reverse("donate"))
                    self.assertNotIn("disabled", attributes)
            provider_request.assert_not_called()
        self.assertFalse(Donation.objects.exists())

    def test_program_and_plant_editors_reach_only_their_assigned_program_hub(self):
        for user in [self.program_editor, self.plant_editor]:
            self.client.force_login(user)
            with self.subTest(user=user):
                dashboard = self.client.get(reverse("team-dashboard"))
                self.assertContains(dashboard, f'href="{reverse("team-programs")}"')
                self.assertNotContains(dashboard, self.program.title)
                self.assertNotContains(dashboard, self.unrelated_program.title)
                hub = self.client.get(reverse("team-programs"))
                self.assertEqual(list(hub.context["programs"]), [self.program])
                self.assertEqual(self.client.get(reverse("team-projects", args=[self.unrelated_program.pk])).status_code, 404)

    def test_model_permissions_without_assignments_do_not_expose_other_programs(self):
        self.client.force_login(self.unassigned_editor)
        dashboard = self.client.get(reverse("team-dashboard"))
        self.assertContains(dashboard, f'href="{reverse("team-programs")}"')
        self.assertNotContains(dashboard, self.program.title)
        self.assertNotContains(dashboard, self.unrelated_program.title)
        hub = self.client.get(reverse("team-programs"))
        self.assertEqual(list(hub.context["programs"]), [])
        self.assertEqual(self.client.get(reverse("team-projects", args=[self.program.pk])).status_code, 404)
        self.client.force_login(self.member)
        self.assertNotContains(self.client.get(reverse("team-dashboard")), f'href="{reverse("team-programs")}"')

    def test_debug_media_route_cannot_bypass_private_plant_image_delivery(self):
        with tempfile.TemporaryDirectory() as directory:
            private_file = Path(directory) / "research" / "plants" / "private-image.png"
            private_file.parent.mkdir(parents=True)
            private_file.write_bytes(b"private draft image contents")
            with override_settings(DEBUG=True, MEDIA_ROOT=directory):
                for user in [None, self.superuser]:
                    self.client.logout()
                    if user:
                        self.client.force_login(user)
                    with self.subTest(user=user):
                        response = self.client.get("/media/research/plants/private-image.png")
                        self.assertEqual(response.status_code, 404)
                        self.assertNotContains(response, "private draft image contents", status_code=404)

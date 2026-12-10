import importlib
import io
from types import SimpleNamespace

from django.apps import apps
from django.core.management import call_command
from django.db import connection
from django.test import TestCase, override_settings

from .models import ContentBlock


@override_settings(SECURE_SSL_REDIRECT=False)
class FooterTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_site", stdout=io.StringIO())

    def test_shared_footer_places_editable_legal_details_beside_logo_before_description(self):
        ContentBlock.objects.filter(key="footer-legal-name").update(value="Updated registered name")
        ContentBlock.objects.filter(key="footer-registration-number").update(value="UPDATED-123")
        description = "A description below the brand row."
        ContentBlock.objects.filter(key="footer-text-002").update(value=description)
        for path in ("/", "/about/", "/programs/", "/events/"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertContains(response, '<dt>Name:</dt><dd>Updated registered name</dd>', html=True)
                self.assertContains(response, '<dt>Reg. No.:</dt><dd>UPDATED-123</dd>', html=True)
                self.assertContains(response, "/static/footer.css?v=3")
                html = response.content.decode()
                brand_row = html.split('<div class="footer-brand">', 1)[1].split('<div class="footer-copy">', 1)[0]
                self.assertIn('class="footer-logo"', brand_row)
                self.assertIn("Updated registered name", brand_row)
                self.assertIn("UPDATED-123", brand_row)
                self.assertNotIn(description, brand_row)
                self.assertIn(description, html.split('<div class="footer-copy">', 1)[1])

    def test_legal_values_are_escaped_and_existing_registration_is_not_invented(self):
        ContentBlock.objects.filter(key="footer-legal-name").update(value='<script>alert("name")</script>')
        response = self.client.get("/")
        self.assertContains(response, "&lt;script&gt;")
        self.assertNotContains(response, '<script>alert("name")</script>')
        self.assertContains(response, "CG088961225", count=1)

    def test_legal_migration_creates_missing_values_without_overwriting_edits(self):
        migration = importlib.import_module("website.migrations.0011_footer_legal_details")
        ContentBlock.objects.filter(key="footer-legal-name").update(value="Previously approved name")
        ContentBlock.objects.filter(key="footer-registration-number").delete()
        editor = SimpleNamespace(connection=connection)
        migration.add_footer_legal_details(apps, editor)
        migration.add_footer_legal_details(apps, editor)
        self.assertEqual(ContentBlock.objects.get(key="footer-legal-name").value, "Previously approved name")
        block = ContentBlock.objects.get(key="footer-registration-number")
        self.assertEqual(block.value, "CG088961225")
        self.assertEqual(block.page, "footer")
        self.assertEqual(block.kind, "text")

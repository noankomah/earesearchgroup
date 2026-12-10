import io

from django.core.management import call_command
from django.test import TestCase, override_settings

from .models import ContentBlock, DonationSettings
from .donation_models import encrypt_donation_secret


@override_settings(DEBUG=True, SECURE_SSL_REDIRECT=False)
class PartnerIntegrationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_site", stdout=io.StringIO())

    def test_partner_donation_changes_with_admin_activation(self):
        response = self.client.get("/partner/")
        self.assertContains(response, "Online donations are coming soon.")
        self.assertContains(response, 'disabled aria-disabled="true"')
        self.assertNotContains(response, 'href="/donate/"')

        DonationSettings.objects.filter(pk=1).update(
            enabled=True, mode="test", public_key="pk_test_" + "a" * 40,
            encrypted_secret_key=encrypt_donation_secret("sk_test_" + "b" * 40),
            encrypted_webhook_secret=encrypt_donation_secret("whsec_" + "c" * 32),
        )
        response = self.client.get("/partner/")
        self.assertContains(response, 'href="/donate/"')
        self.assertContains(response, "Make a one-time donation")
        self.assertNotContains(response, "Online donations are coming soon.")

    def test_homepage_feature_images_remain_editable(self):
        for section in ("mentorship", "research", "community", "consultancy"):
            ContentBlock.objects.filter(key=f"index-work-{section}-image").update(
                value=f"assets/images/updated-{section}.webp")
        response = self.client.get("/")
        for section in ("mentorship", "research", "community", "consultancy"):
            self.assertContains(response, f'src="/static/assets/images/updated-{section}.webp"')

    def test_zero_impact_stays_hidden_and_positive_suffix_is_preserved(self):
        counters = ContentBlock.objects.filter(key__startswith="index-counter-")
        counters.update(value="0")
        self.assertNotContains(self.client.get("/"), 'class="stats-section"')
        counters.filter(key="index-counter-partners").update(value="1,200+")
        response = self.client.get("/")
        self.assertContains(response, 'class="stats-section"')
        self.assertContains(response, 'data-target="1,200+"')
        self.assertContains(response, 'class="stat-card reveal"', count=1)

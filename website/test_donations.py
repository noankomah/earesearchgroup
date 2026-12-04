import hashlib
from decimal import Decimal
import hmac
import io
import json
import time
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core import mail
from django.core.exceptions import ValidationError
from django.test import Client, TestCase, override_settings
from .donation_forms import DonationSettingsForm
from .donation_models import Donation, DonationSettings, DonationWebhookEvent, DonationConfigurationError, encrypt_donation_secret, decrypt_donation_secret, donations_available
from .paystack import PaystackError, initialize_transaction, reconcile_payment, safe_checkout_url, verify_webhook_signature

PUBLIC = "pk_test_" + "a" * 40
SECRET = "sk_test_" + "b" * 40
SIGNING = "whsec_" + "c" * 32


@override_settings(DEBUG=True, SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False, EMAIL_BACKEND="django.core.mail.backends.console.EmailBackend")
class DonationTests(TestCase):
    def configuration(self, **overrides):
        data = dict(enabled=True, mode="test", public_key=PUBLIC, encrypted_secret_key=encrypt_donation_secret(SECRET), encrypted_webhook_secret=encrypt_donation_secret(SIGNING))
        data.update(overrides)
        obj, _ = DonationSettings.objects.update_or_create(pk=1, defaults=data)
        return obj

    def donation(self, **overrides):
        configuration = self.configuration()
        data = dict(reference="earg-" + "a" * 32, donor_name="Supporter", donor_email="supporter@example.org", amount_pesewas=5000, currency="GHS", mode="test", encrypted_secret_key=configuration.encrypted_secret_key, encrypted_webhook_secret=configuration.encrypted_webhook_secret)
        data.update(overrides)
        return Donation.objects.create(**data)

    def payment(self, donation, **overrides):
        data = dict(id=412, reference=donation.reference, status="success", amount=donation.amount_pesewas, currency="GHS", domain="test", channel="mobile_money")
        data.update(overrides)
        return data

    def webhook(self, payload, signing=SIGNING, timestamp=None, signature=None):
        body = json.dumps(payload, separators=(",", ":")).encode()
        stamp = str(int(time.time()) if timestamp is None else timestamp)
        digest = signature or hmac.new(signing.encode(), stamp.encode() + b"." + body, hashlib.sha512).hexdigest()
        return self.client.post("/donate/webhook/", data=body, content_type="application/json", HTTP_PAYSTACK_SIGNATURE=f"t={stamp},v1=whk_example:{digest}")

    def settings_form_data(self, **overrides):
        data = dict(enabled="on", mode="test", page_title="Support our work", introduction="Help research.", thank_you_message="Thank you.", currency="GHS", minimum_amount_pesewas="1000", suggested_amounts_pesewas="[5000, 10000]", public_key=PUBLIC, secret_key="", webhook_signing_secret="")
        data.update(overrides)
        return data

    def test_missing_or_disabled_settings_do_not_start_payments(self):
        with patch("website.donation_views.initialize_transaction") as initialize:
            self.assertFalse(donations_available())
            self.assertContains(self.client.get("/donate/"), "Online donations are not available yet")
            response = self.client.post("/donate/", {"donor_email": "a@example.org", "amount": "50"})
            self.assertEqual(response.status_code, 503)
            self.assertEqual(Donation.objects.count(), 0)
            initialize.assert_not_called()

    def test_activation_validation_is_atomic_and_requires_matching_mode(self):
        configuration = DonationSettings.objects.create()
        form = DonationSettingsForm(self.settings_form_data(), instance=configuration)
        self.assertFalse(form.is_valid())
        configuration.refresh_from_db()
        self.assertFalse(configuration.enabled)
        form = DonationSettingsForm(self.settings_form_data(mode="live", secret_key=SECRET), instance=configuration)
        self.assertFalse(form.is_valid())
        configuration.refresh_from_db()
        self.assertFalse(configuration.enabled)
        form = DonationSettingsForm(self.settings_form_data(secret_key=SECRET, webhook_signing_secret=SIGNING), instance=configuration)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        configuration.refresh_from_db()
        self.assertTrue(configuration.is_available())
        self.assertEqual(configuration.get_secret_key(), SECRET)
        self.assertNotIn(SECRET, configuration.encrypted_secret_key)
        self.assertNotIn(SIGNING, configuration.encrypted_webhook_secret)

    def test_blank_password_inputs_preserve_secrets_and_clear_cannot_leave_enabled(self):
        configuration = self.configuration()
        old_cipher = configuration.encrypted_secret_key
        form = DonationSettingsForm(self.settings_form_data(), instance=configuration)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        configuration.refresh_from_db()
        self.assertEqual(configuration.encrypted_secret_key, old_cipher)
        form = DonationSettingsForm(self.settings_form_data(clear_secret_key="on"), instance=configuration)
        self.assertFalse(form.is_valid())
        configuration.refresh_from_db()
        self.assertTrue(configuration.enabled)
        self.assertEqual(configuration.encrypted_secret_key, old_cipher)
        form = DonationSettingsForm(self.settings_form_data(enabled="", clear_secret_key="on"), instance=configuration)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        configuration.refresh_from_db()
        self.assertFalse(configuration.enabled)
        self.assertEqual(configuration.encrypted_secret_key, "")

    def test_bad_amount_presets_and_minimum_are_rejected(self):
        for minimum, presets in [(0, [500]), (1000, [500]), (1000, [5000, 5000]), (1000, [True]), (1000, {"bad": 5000})]:
            with self.subTest(minimum=minimum, presets=presets), self.assertRaises(ValidationError):
                DonationSettings(minimum_amount_pesewas=minimum, suggested_amounts_pesewas=presets).full_clean()

    def test_encryption_supports_secret_key_fallback_and_fails_closed_without_it(self):
        with override_settings(SECRET_KEY="old-encryption-key"):
            cipher = encrypt_donation_secret(SECRET)
        with override_settings(SECRET_KEY="new-encryption-key", SECRET_KEY_FALLBACKS=["old-encryption-key"]):
            self.assertEqual(decrypt_donation_secret(cipher), SECRET)
        with override_settings(SECRET_KEY="wrong-encryption-key", SECRET_KEY_FALLBACKS=[]), self.assertRaises(DonationConfigurationError):
            decrypt_donation_secret(cipher)

    def test_initialization_has_csrf_validation_and_exact_integer_amount(self):
        self.configuration()
        client = Client(enforce_csrf_checks=True)
        page = client.get("/donate/")
        self.assertNotContains(page, SECRET)
        self.assertNotContains(page, SIGNING)
        self.assertEqual(client.post("/donate/", {"donor_email": "a@example.org", "amount": "50"}).status_code, 403)
        token = client.cookies["csrftoken"].value
        with patch("website.donation_views.initialize_transaction", return_value="https://checkout.paystack.com/example") as initialize:
            response = client.post("/donate/", {"donor_email": "a@example.org", "amount": "50.25", "csrfmiddlewaretoken": token})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "https://checkout.paystack.com/example")
        donation = Donation.objects.get()
        self.assertEqual(donation.amount_pesewas, 5025)
        self.assertEqual(donation.status, "pending")
        self.assertEqual(initialize.call_args.args[0].get_secret_key(), SECRET)
        self.assertEqual(initialize.call_args.args[1], "http://testserver/donate/callback/")

    def test_small_and_invalid_amounts_do_not_start_checkout(self):
        self.configuration()
        with patch("website.donation_views.initialize_transaction") as initialize:
            for amount in ["0", "-1", "9.99", "50.001", "NaN", "1000001"]:
                self.assertEqual(self.client.post("/donate/", {"donor_email": "a@example.org", "amount": amount}).status_code, 422)
            initialize.assert_not_called()
        self.assertFalse(Donation.objects.exists())

    def test_checkout_url_cannot_redirect_to_a_fake_provider(self):
        for url in ["https://checkout.paystack.com.evil.example/x", "http://checkout.paystack.com/x", "https://user@checkout.paystack.com/x", "https://checkout.paystack.com:8443/x", "//checkout.paystack.com/x"]:
            with self.subTest(url=url), self.assertRaises(PaystackError):
                safe_checkout_url(url)
        self.assertEqual(safe_checkout_url("https://checkout.paystack.com/example"), "https://checkout.paystack.com/example")
        donation = self.donation()
        with patch("website.paystack._request", return_value={"reference": donation.reference, "authorization_url": "https://evil.example"}), self.assertRaises(PaystackError):
            initialize_transaction(donation, "https://example.org/donate/callback/")

    def test_callback_marks_paid_only_after_server_verification_and_is_idempotent(self):
        donation = self.donation()
        with patch("website.donation_views.verify_transaction", return_value=self.payment(donation)) as verify:
            response = self.client.get("/donate/callback/", {"reference": donation.reference, "status": "success"})
            self.assertRedirects(response, f"/donate/receipt/{donation.receipt_token}/")
            self.client.get("/donate/callback/", {"reference": donation.reference})
            verify.assert_called_once()
        donation.refresh_from_db()
        self.assertEqual(donation.status, "success")
        self.assertEqual(donation.payment_id, "412")
        self.assertEqual(donation.receipt_delivery, "not_configured")

    def test_forged_callback_and_provider_mismatches_never_mark_success(self):
        donation = self.donation()
        with patch("website.donation_views.verify_transaction", side_effect=PaystackError("Unavailable")):
            self.client.get("/donate/callback/", {"reference": donation.reference, "status": "success"})
        for overrides in [{"amount": 1}, {"currency": "NGN"}, {"domain": "live"}, {"reference": "other"}, {"id": None}, {"amount": True}]:
            with self.subTest(overrides=overrides), patch("website.donation_views.verify_transaction", return_value=self.payment(donation, **overrides)):
                self.client.get("/donate/callback/", {"reference": donation.reference})
                donation.refresh_from_db()
                self.assertEqual(donation.status, "pending")
        self.assertEqual(self.client.get("/donate/callback/", {"reference": "unknown"}).status_code, 404)

    def test_webhook_completes_payment_when_browser_never_returns_and_replays_once(self):
        donation = self.donation()
        payload = {"event": "charge.success", "data": self.payment(donation)}
        with patch("website.donation_views.verify_transaction", return_value=self.payment(donation)) as verify:
            self.assertEqual(self.webhook(payload).status_code, 200)
            self.assertEqual(self.webhook(payload).status_code, 200)
            verify.assert_called_once()
        donation.refresh_from_db()
        self.assertEqual(donation.status, "success")
        self.assertEqual(DonationWebhookEvent.objects.count(), 1)
        self.assertIsNotNone(DonationWebhookEvent.objects.get().processed_at)

    def test_forged_stale_and_mismatched_webhooks_are_rejected(self):
        donation = self.donation()
        payload = {"event": "charge.success", "data": self.payment(donation)}
        with patch("website.donation_views.verify_transaction") as verify:
            self.assertEqual(self.webhook(payload, signing="whsec_wrongsecret").status_code, 401)
            self.assertEqual(self.webhook(payload, timestamp=int(time.time()) - 301).status_code, 401)
            self.assertEqual(self.webhook({"event": "charge.success", "data": self.payment(donation, amount=1)}).status_code, 400)
            self.assertEqual(self.webhook({"event": "charge.success", "data": self.payment(donation, domain="live")}).status_code, 400)
            verify.assert_not_called()
        donation.refresh_from_db()
        self.assertEqual(donation.status, "pending")

    def test_legacy_signature_is_supported_only_without_a_v2_secret(self):
        donation = self.donation(encrypted_webhook_secret="")
        body = json.dumps({"event": "charge.success", "data": self.payment(donation)}).encode()
        signature = hmac.new(SECRET.encode(), body, hashlib.sha512).hexdigest()
        with patch("website.donation_views.verify_transaction", return_value=self.payment(donation)):
            response = self.client.post("/donate/webhook/", data=body, content_type="application/json", HTTP_X_PAYSTACK_SIGNATURE=signature)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(verify_webhook_signature(body, "", signature, SIGNING, SECRET))
        self.assertFalse(verify_webhook_signature(body, "bad modern header", signature, "", SECRET))

    def test_settings_switch_and_disable_do_not_break_an_existing_payment(self):
        donation = self.donation()
        configuration = DonationSettings.objects.get()
        configuration.enabled = False
        configuration.mode = "live"
        configuration.public_key = "pk_live_" + "d" * 40
        configuration.encrypted_secret_key = encrypt_donation_secret("sk_live_" + "e" * 40)
        configuration.encrypted_webhook_secret = encrypt_donation_secret("whsec_" + "f" * 32)
        configuration.save()
        with patch("website.donation_views.verify_transaction", return_value=self.payment(donation)) as verify:
            self.assertEqual(self.webhook({"event": "charge.success", "data": self.payment(donation)}).status_code, 200)
        self.assertEqual(verify.call_args.args[0].get_secret_key(), SECRET)
        donation.refresh_from_db()
        self.assertEqual(donation.status, "success")
        self.assertEqual(self.client.post("/donate/", {"donor_email": "a@example.org", "amount": "50"}).status_code, 503)

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend", DEFAULT_FROM_EMAIL="receipts@example.org")
    def test_receipt_email_is_sent_once_and_contains_no_secrets(self):
        donation = self.donation()
        reconcile_payment(donation, self.payment(donation))
        reconcile_payment(donation, self.payment(donation))
        self.assertEqual(len(mail.outbox), 1)
        self.assertNotIn(SECRET, mail.outbox[0].body)
        self.assertNotIn(SIGNING, mail.outbox[0].body)
        self.assertIn(donation.reference, mail.outbox[0].body)
        self.assertContains(self.client.get(f"/donate/receipt/{donation.receipt_token}/"), "Payment confirmed")

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_email_failure_does_not_reverse_confirmed_payment(self):
        donation = self.donation()
        with patch("website.paystack.EmailMessage.send", side_effect=OSError("smtp unavailable")):
            reconcile_payment(donation, self.payment(donation))
        donation.refresh_from_db()
        self.assertEqual(donation.status, "success")
        self.assertEqual(donation.receipt_delivery, "failed")
        self.assertIsNone(donation.receipt_sent_at)

    def test_admin_credentials_are_blank_hidden_and_operations_permission_is_explicit(self):
        self.configuration()
        admin = get_user_model().objects.create_superuser("donation-admin", "a@example.org", "Test-password-4831")
        self.client.force_login(admin)
        page = self.client.get("/admin/website/donationsettings/1/change/")
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, SECRET)
        self.assertNotContains(page, SIGNING)
        self.assertNotContains(page, DonationSettings.objects.get().encrypted_secret_key)
        officer = get_user_model().objects.create_user("officer", password="Test-password-4831", is_staff=True)
        self.client.force_login(officer)
        self.assertNotEqual(self.client.get("/admin/website/donationsettings/1/change/").status_code, 200)
        officer.user_permissions.add(Permission.objects.get(content_type__app_label="website", codename="manage_donation_settings"))
        self.assertEqual(self.client.get("/admin/website/donationsettings/1/change/").status_code, 200)
        self.assertNotEqual(self.client.get("/admin/auth/user/").status_code, 200)

    def test_financial_records_cannot_be_manually_marked_paid_and_csv_escapes_formulas(self):
        donation = self.donation(donor_name="=HYPERLINK(\"bad\")")
        admin = get_user_model().objects.create_superuser("donation-admin", "a@example.org", "Test-password-4831")
        self.client.force_login(admin)
        self.assertEqual(self.client.post(f"/admin/website/donation/{donation.pk}/change/", {"status": "success"}).status_code, 403)
        donation.refresh_from_db()
        self.assertEqual(donation.status, "pending")
        response = self.client.post("/admin/website/donation/", {"action": "export_donations", "_selected_action": [donation.pk]})
        self.assertEqual(response["Content-Type"], "text/csv")
        self.assertIn("'=HYPERLINK", response.content.decode())
        self.assertNotIn(SECRET, response.content.decode())
        self.assertNotIn(donation.encrypted_secret_key, response.content.decode())

    def test_live_activation_is_blocked_in_local_debug_mode(self):
        configuration = DonationSettings(mode="live", enabled=True, public_key="pk_live_" + "a" * 40, encrypted_secret_key=encrypt_donation_secret("sk_live_" + "b" * 40))
        with self.assertRaises(ValidationError):
            configuration.full_clean()
        with override_settings(DEBUG=False, SECRET_KEY="private-production-secret-key-for-this-test-only"):
            configuration.encrypted_secret_key = encrypt_donation_secret("sk_live_" + "b" * 40)
            configuration.full_clean()

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend", DEFAULT_FROM_EMAIL="receipts@example.org")
    def test_second_signed_event_for_same_payment_is_an_ack_without_new_receipt(self):
        donation = self.donation()
        reconcile_payment(donation, self.payment(donation))
        with patch("website.donation_views.verify_transaction") as verify:
            payload = {"event": "charge.success", "data": self.payment(donation, message="Provider retry")}
            self.assertEqual(self.webhook(payload).status_code, 200)
            verify.assert_not_called()
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(Donation.objects.count(), 1)
        donation.refresh_from_db()
        self.assertEqual(donation.status, "success")

    def test_admin_totals_separate_modes_exclude_refunds_and_follow_filters(self):
        self.donation(status="success", amount_pesewas=12345, mode="live", reference="earg-" + "1" * 32)
        self.donation(status="success", amount_pesewas=5000, mode="test", reference="earg-" + "2" * 32)
        self.donation(status="refunded", amount_pesewas=99999, mode="live", reference="earg-" + "3" * 32)
        self.donation(status="pending", amount_pesewas=77777, mode="live", reference="earg-" + "4" * 32)
        admin = get_user_model().objects.create_superuser("totals-admin", "a@example.org", "Test-password-4831")
        self.client.force_login(admin)
        response = self.client.get("/admin/website/donation/")
        totals = response.context["donation_totals"]
        self.assertEqual(totals["live_amount"], Decimal("123.45"))
        self.assertEqual(totals["live_count"], 1)
        self.assertEqual(totals["test_amount"], 50)
        self.assertEqual(totals["test_count"], 1)
        filtered = self.client.get("/admin/website/donation/", {"mode__exact": "test"}).context["donation_totals"]
        self.assertEqual(filtered["live_amount"], 0)
        self.assertEqual(filtered["live_count"], 0)
        self.assertEqual(filtered["test_amount"], 50)
        searched = self.client.get("/admin/website/donation/", {"q": "does-not-exist"}).context["donation_totals"]
        self.assertEqual(searched["live_count"], 0)
        self.assertEqual(searched["test_count"], 0)

    @override_settings(ALLOWED_HOSTS=["giving.example.org"])
    def test_payment_settings_show_the_current_hosts_full_webhook_address(self):
        self.configuration()
        admin = get_user_model().objects.create_superuser("webhook-admin", "a@example.org", "Test-password-4831")
        self.client.force_login(admin)
        response = self.client.get("/admin/website/donationsettings/1/change/", secure=True, HTTP_HOST="giving.example.org")
        self.assertContains(response, "https://giving.example.org/donate/webhook/")
        self.assertNotContains(response, SECRET)
        self.assertNotContains(response, SIGNING)

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend", DEFAULT_FROM_EMAIL="receipts@example.org")
    def test_full_refund_before_charge_stays_refunded_without_success_receipt(self):
        donation = self.donation()
        payload = {"event": "refund.processed", "data": {"transaction_reference": donation.reference,
            "refund_reference": "separate-refund-reference", "transaction": 412, "status": "processed",
            "amount": "5000", "currency": "GHS", "domain": "test"}}
        with patch("website.donation_views.verify_transaction", return_value=self.payment(donation, status="reversed")) as verify:
            self.assertEqual(self.webhook(payload).status_code, 200)
            self.assertEqual(self.webhook(payload).status_code, 200)
            verify.assert_called_once()
        donation.refresh_from_db()
        self.assertEqual(donation.status, "refunded")
        self.assertEqual(donation.payment_id, "412")
        self.assertIsNone(donation.receipt_attempted_at)
        self.assertEqual(len(mail.outbox), 0)
        self.assertIsNotNone(DonationWebhookEvent.objects.get().processed_at)
        with patch("website.donation_views.verify_transaction") as verify:
            self.assertEqual(self.webhook({"event": "charge.success", "data": self.payment(donation)}).status_code, 200)
            self.client.get("/donate/callback/", {"reference": donation.reference})
            verify.assert_not_called()
        # A concurrent verifier that read the older pending row also cannot undo it.
        reconcile_payment(donation, self.payment(donation))
        donation.refresh_from_db()
        self.assertEqual(donation.status, "refunded")
        self.assertEqual(len(mail.outbox), 0)

    def test_refund_transaction_id_must_match_the_exact_verified_original(self):
        donation = self.donation()
        for transaction_value in [413, {"id": 413, "reference": donation.reference}, {"id": 412, "reference": "earg-" + "b" * 32}, True]:
            payload = {"event": "refund.processed", "data": {"transaction_reference": donation.reference,
                "transaction": transaction_value, "amount": 5000, "currency": "GHS", "domain": "test"}}
            with self.subTest(transaction=transaction_value), patch("website.donation_views.verify_transaction", return_value=self.payment(donation, status="reversed")):
                self.assertEqual(self.webhook(payload).status_code, 400)
            donation.refresh_from_db()
            self.assertEqual(donation.status, "pending")
        self.assertFalse(DonationWebhookEvent.objects.exclude(processed_at=None).exists())

    def test_indeterminate_refund_is_retried_instead_of_acknowledged_as_processed(self):
        donation = self.donation()
        payload = {"event": "refund.processed", "data": {"reference": donation.reference, "transaction": 412,
            "amount": 5000, "currency": "GHS", "domain": "test"}}
        with patch("website.donation_views.verify_transaction", return_value=self.payment(donation, status="pending")):
            self.assertEqual(self.webhook(payload).status_code, 503)
        donation.refresh_from_db()
        self.assertEqual(donation.status, "pending")
        self.assertIsNone(DonationWebhookEvent.objects.get().processed_at)
        with patch("website.donation_views.verify_transaction", return_value=self.payment(donation, status="reversed")):
            self.assertEqual(self.webhook(payload).status_code, 200)
        donation.refresh_from_db()
        self.assertEqual(donation.status, "refunded")
        self.assertIsNotNone(DonationWebhookEvent.objects.get().processed_at)

    def test_refund_for_saved_payment_rejects_mismatched_api_id_and_partial_amount(self):
        donation = self.donation(status="success", payment_id="412")
        payload = {"event": "refund.processed", "data": {"transaction_reference": donation.reference,
            "transaction": {"id": 412, "reference": donation.reference}, "amount": 5000, "currency": "GHS"}}
        with patch("website.donation_views.verify_transaction", return_value=self.payment(donation, id=413, status="reversed")):
            self.assertEqual(self.webhook(payload).status_code, 400)
        payload["data"]["amount"] = 2000
        with patch("website.donation_views.verify_transaction", return_value=self.payment(donation, status="reversed")):
            self.assertEqual(self.webhook(payload).status_code, 400)
        donation.refresh_from_db()
        self.assertEqual(donation.status, "success")

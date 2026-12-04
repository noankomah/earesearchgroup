"""Donation configuration and an append-only payment audit trail."""
import base64
import hashlib
import re
import uuid
from decimal import Decimal
from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, MaxValueValidator
from django.db import models
from django.views.decorators.debug import sensitive_variables

MAX_AMOUNT_PESEWAS = 100_000_000

class DonationConfigurationError(Exception):
    """Safe error message: never include provider credentials."""


def _fernet(key):
    digest = hashlib.sha256(("earg-donations-v1:" + key).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


@sensitive_variables("value")
def encrypt_donation_secret(value):
    return _fernet(settings.SECRET_KEY).encrypt(value.encode()).decode() if value else ""


@sensitive_variables("ciphertext", "key")
def decrypt_donation_secret(ciphertext):
    if not ciphertext:
        return ""
    for key in [settings.SECRET_KEY, *getattr(settings, "SECRET_KEY_FALLBACKS", [])]:
        try:
            return _fernet(key).decrypt(ciphertext.encode()).decode()
        except (InvalidToken, ValueError, UnicodeError):
            continue
    raise DonationConfigurationError("Saved payment credentials cannot be opened. Restore the encryption key or enter new credentials.")


def validate_credentials(mode, public_key, secret_key, webhook_secret="", enabled=False):
    for value, prefix, label in [(public_key, "pk", "public key"), (secret_key, "sk", "secret key")]:
        if value and not re.fullmatch(rf"{prefix}_{mode}_[A-Za-z0-9]{{8,}}", value):
            raise ValidationError(f"The {label} must be a valid {mode}-mode Paystack key.")
    if webhook_secret and not re.fullmatch(r"whsec_[A-Za-z0-9_-]{8,}", webhook_secret):
        raise ValidationError("Enter a valid Paystack webhook signing secret beginning whsec_.")
    if enabled and (not public_key or not secret_key):
        raise ValidationError("Donations can only be enabled after a matching public and secret key have been saved.")


class DonationSettings(models.Model):
    enabled = models.BooleanField(default=False, help_text="Keep off until your Operations Officer has configured and tested Paystack.")
    mode = models.CharField(max_length=4, choices=[("test", "Test"), ("live", "Live")], default="test")
    page_title = models.CharField(max_length=180, default="Support EA Research Group")
    introduction = models.TextField(default="Your donation supports research, mentorship and community impact.")
    thank_you_message = models.TextField(default="Thank you for supporting EA Research Group.")
    public_key = models.CharField(max_length=180, blank=True)
    encrypted_secret_key = models.TextField(blank=True, editable=False)
    encrypted_webhook_secret = models.TextField(blank=True, editable=False)
    currency = models.CharField(max_length=3, choices=[("GHS", "Ghana cedi (GHS)")], default="GHS")
    minimum_amount_pesewas = models.PositiveIntegerField(default=1000, validators=[MinValueValidator(1), MaxValueValidator(MAX_AMOUNT_PESEWAS)])
    suggested_amounts_pesewas = models.JSONField(default=list, blank=True, help_text="Whole pesewas, for example [5000, 10000, 25000] for GHS 50, 100 and 250. Leave blank for custom amounts only.")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Donation payment settings"
        verbose_name_plural = "Donation payment settings"
        permissions = [("manage_donation_settings", "Can manage donation activation and encrypted payment credentials")]

    def __str__(self):
        return "Donation payment settings"

    @sensitive_variables("secret_key", "webhook_secret")
    def clean(self):
        if self.pk not in (None, 1):
            raise ValidationError("There can only be one donation settings record.")
        if self.enabled and self.mode == "live" and (settings.DEBUG or settings.SECRET_KEY == "local-development-only-do-not-use-on-a-server"):
            raise ValidationError("Live donations require production mode and a private production Django secret key. Keep live donations disabled on local previews.")
        if self.currency != "GHS":
            raise ValidationError("Donations currently support GHS only.")
        if type(self.minimum_amount_pesewas) is not int or not 1 <= self.minimum_amount_pesewas <= MAX_AMOUNT_PESEWAS:
            raise ValidationError({"minimum_amount_pesewas": "Enter a positive minimum no greater than GHS 1,000,000."})
        amounts = self.suggested_amounts_pesewas
        if not isinstance(amounts, list) or len(amounts) > 12 or any(type(value) is not int or value < self.minimum_amount_pesewas or value > MAX_AMOUNT_PESEWAS for value in amounts):
            raise ValidationError({"suggested_amounts_pesewas": "Use up to 12 whole pesewa amounts, each at least the minimum and no greater than GHS 1,000,000."})
        if len(set(amounts)) != len(amounts):
            raise ValidationError({"suggested_amounts_pesewas": "Suggested amounts must be unique."})
        try:
            secret_key = getattr(self, "_pending_secret_key", None)
            if secret_key is None:
                secret_key = self.get_secret_key()
            webhook_secret = getattr(self, "_pending_webhook_secret", None)
            if webhook_secret is None:
                webhook_secret = self.get_webhook_secret()
            validate_credentials(self.mode, self.public_key, secret_key, webhook_secret, self.enabled)
        except DonationConfigurationError as error:
            raise ValidationError(str(error)) from None

    def save(self, *args, **kwargs):
        self.pk = 1
        self.full_clean()
        super().save(*args, **kwargs)

    def get_secret_key(self):
        return decrypt_donation_secret(self.encrypted_secret_key)

    def get_webhook_secret(self):
        return decrypt_donation_secret(self.encrypted_webhook_secret)

    @property
    def minimum_amount(self):
        return Decimal(self.minimum_amount_pesewas) / 100

    @property
    def suggested_amounts(self):
        return [Decimal(value) / 100 for value in self.suggested_amounts_pesewas]

    def is_available(self):
        if not self.enabled:
            return False
        try:
            self.full_clean()
            return True
        except (ValidationError, DonationConfigurationError):
            return False


class Donation(models.Model):
    STATUS_CHOICES = [(value, value.title()) for value in ("pending", "success", "failed", "abandoned", "refunded")]
    reference = models.CharField(max_length=64, unique=True, editable=False)
    receipt_token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    donor_name = models.CharField(max_length=180, blank=True)
    donor_email = models.EmailField()
    amount_pesewas = models.PositiveIntegerField(validators=[MinValueValidator(1), MaxValueValidator(MAX_AMOUNT_PESEWAS)])
    currency = models.CharField(max_length=3, default="GHS", editable=False)
    mode = models.CharField(max_length=4, choices=[("test", "Test"), ("live", "Live")], editable=False)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="pending", editable=False)
    encrypted_secret_key = models.TextField(editable=False)
    encrypted_webhook_secret = models.TextField(blank=True, editable=False)
    payment_id = models.CharField(max_length=80, blank=True, editable=False)
    channel = models.CharField(max_length=40, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    confirmed_at = models.DateTimeField(null=True, blank=True, editable=False)
    receipt_attempted_at = models.DateTimeField(null=True, blank=True, editable=False)
    receipt_sent_at = models.DateTimeField(null=True, blank=True, editable=False)
    receipt_delivery = models.CharField(max_length=16, default="not_sent", editable=False)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.reference} — GHS {self.amount:.2f}"

    @property
    def amount(self):
        return Decimal(self.amount_pesewas) / 100

    def get_secret_key(self):
        return decrypt_donation_secret(self.encrypted_secret_key)

    def get_webhook_secret(self):
        return decrypt_donation_secret(self.encrypted_webhook_secret)


class DonationWebhookEvent(models.Model):
    digest = models.CharField(max_length=64, unique=True, editable=False)
    donation = models.ForeignKey(Donation, on_delete=models.PROTECT, related_name="webhook_events")
    event_type = models.CharField(max_length=80, editable=False)
    received_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        ordering = ["-received_at"]

    def __str__(self):
        return f"{self.event_type}: {self.donation.reference}"


def get_donation_settings():
    return DonationSettings.objects.get_or_create(pk=1)[0]


def donations_available():
    return get_donation_settings().is_available()

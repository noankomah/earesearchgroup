from decimal import Decimal
from django import forms
from django.core.exceptions import ValidationError
from django.views.decorators.debug import sensitive_variables
from .donation_models import DonationSettings, DonationConfigurationError, MAX_AMOUNT_PESEWAS, encrypt_donation_secret, validate_credentials


class DonationSettingsForm(forms.ModelForm):
    secret_key = forms.CharField(required=False, widget=forms.PasswordInput(render_value=False), help_text="Leave blank to keep the saved secret. This value is never displayed after saving.")
    webhook_signing_secret = forms.CharField(required=False, widget=forms.PasswordInput(render_value=False), help_text="The whsec_ signing secret from Paystack. Leave blank to keep the saved value.")
    clear_secret_key = forms.BooleanField(required=False, help_text="Explicitly remove the saved API secret. Disable donations first.")
    clear_webhook_signing_secret = forms.BooleanField(required=False, help_text="Explicitly remove the saved webhook signing secret.")

    class Meta:
        model = DonationSettings
        fields = ["enabled", "mode", "page_title", "introduction", "thank_you_message", "currency", "minimum_amount_pesewas", "suggested_amounts_pesewas", "public_key"]

    @sensitive_variables("secret", "webhook")
    def clean(self):
        data = super().clean()
        try:
            secret = "" if data.get("clear_secret_key") else (data.get("secret_key") or self.instance.get_secret_key())
            webhook = "" if data.get("clear_webhook_signing_secret") else (data.get("webhook_signing_secret") or self.instance.get_webhook_secret())
        except DonationConfigurationError as error:
            raise forms.ValidationError(str(error)) from None
        if data.get("clear_secret_key") and data.get("secret_key"):
            raise forms.ValidationError("Enter a new secret or clear the saved secret, not both.")
        if data.get("clear_webhook_signing_secret") and data.get("webhook_signing_secret"):
            raise forms.ValidationError("Enter a new signing secret or clear it, not both.")
        try:
            validate_credentials(data.get("mode", self.instance.mode), data.get("public_key", ""), secret, webhook, data.get("enabled", False))
        except ValidationError as error:
            raise forms.ValidationError(error.messages) from None
        self.instance._pending_secret_key = secret
        self.instance._pending_webhook_secret = webhook
        return data

    @sensitive_variables("instance")
    def save(self, commit=True):
        instance = super().save(commit=False)
        if "secret_key" in self.changed_data or self.cleaned_data.get("clear_secret_key"):
            instance.encrypted_secret_key = encrypt_donation_secret(instance._pending_secret_key)
        if "webhook_signing_secret" in self.changed_data or self.cleaned_data.get("clear_webhook_signing_secret"):
            instance.encrypted_webhook_secret = encrypt_donation_secret(instance._pending_webhook_secret)
        if commit:
            instance.save()
            self.save_m2m()
        return instance


class DonationForm(forms.Form):
    donor_name = forms.CharField(label="Your name (optional)", max_length=180, required=False)
    donor_email = forms.EmailField(label="Email address", max_length=254)
    amount = forms.DecimalField(label="Amount (GHS)", min_value=Decimal("0.01"), max_value=Decimal(MAX_AMOUNT_PESEWAS) / 100, decimal_places=2, max_digits=9, widget=forms.NumberInput(attrs={"step": "0.01", "inputmode": "decimal"}))
    website = forms.CharField(required=False, widget=forms.HiddenInput())

    def __init__(self, *args, payment_settings=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.payment_settings = payment_settings
        if payment_settings:
            self.fields["amount"].widget.attrs["min"] = str(payment_settings.minimum_amount)

    def clean_amount(self):
        amount = self.cleaned_data["amount"]
        if self.payment_settings and amount * 100 < self.payment_settings.minimum_amount_pesewas:
            raise forms.ValidationError(f"Please donate at least GHS {self.payment_settings.minimum_amount:.2f}.")
        return amount

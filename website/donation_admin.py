import csv
from decimal import Decimal
from django.contrib import admin
from django.http import HttpResponse
from django.db.models import Count, Q, Sum
from django.urls import reverse
from django.utils.html import format_html
from django.utils.decorators import method_decorator
from django.views.decorators.debug import sensitive_post_parameters
from .admin import site
from .donation_forms import DonationSettingsForm
from .donation_models import Donation, DonationSettings, DonationWebhookEvent


def _manage_settings(user):
    return user.is_active and user.is_staff and user.has_perm("website.manage_donation_settings")


@admin.register(DonationSettings, site=site)
class DonationSettingsAdmin(admin.ModelAdmin):
    form = DonationSettingsForm
    change_form_template = "admin/donation_settings_change.html"
    list_display = ["__str__", "enabled", "mode", "updated_at"]
    readonly_fields = ["credential_status", "webhook_status", "updated_at"]
    fieldsets = [
        ("Activation", {"fields": ["enabled", "mode"], "description": "Start in test mode. Activate live mode only after the Paystack account is approved and a test donation has been verified."}),
        ("Donation page", {"fields": ["page_title", "introduction", "thank_you_message", "currency", "minimum_amount_pesewas", "suggested_amounts_pesewas"]}),
        ("Paystack credentials", {"fields": ["public_key", "credential_status", "secret_key", "clear_secret_key", "webhook_status", "webhook_signing_secret", "clear_webhook_signing_secret"], "description": "API and signing secrets are encrypted before storage. Blank password fields preserve saved values. The webhook URL is /donate/webhook/."}),
        ("Record", {"fields": ["updated_at"]}),
    ]

    @method_decorator(sensitive_post_parameters("secret_key", "webhook_signing_secret"))
    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        extra_context = {**(extra_context or {}), "donation_webhook_url": request.build_absolute_uri(reverse("donation-webhook"))}
        return super().changeform_view(request, object_id, form_url, extra_context)

    def get_queryset(self, request):
        DonationSettings.objects.get_or_create(pk=1)
        return super().get_queryset(request)

    def has_module_permission(self, request):
        return _manage_settings(request.user)

    def has_view_permission(self, request, obj=None):
        return _manage_settings(request.user)

    def has_change_permission(self, request, obj=None):
        return _manage_settings(request.user)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description="API secret")
    def credential_status(self, obj):
        return "Saved (hidden)" if obj and obj.encrypted_secret_key else "Not configured"

    @admin.display(description="Webhook signing secret")
    def webhook_status(self, obj):
        return "Saved (hidden)" if obj and obj.encrypted_webhook_secret else "Not configured — legacy API-key signatures only"


def _csv_value(value):
    text = str(value or "")
    return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text


@admin.register(Donation, site=site)
class DonationAdmin(admin.ModelAdmin):
    change_list_template = "admin/donation_list.html"
    list_display = ["reference", "donor_name", "donor_email", "amount", "currency", "mode", "status", "created_at"]
    list_filter = ["mode", "status", "created_at"]
    search_fields = ["reference", "donor_name", "donor_email", "payment_id"]
    readonly_fields = ["reference", "donor_name", "donor_email", "amount", "currency", "mode", "status", "payment_id", "channel", "created_at", "confirmed_at", "receipt_delivery", "receipt_sent_at", "receipt_page"]
    fields = readonly_fields
    actions = ["export_donations"]

    def changelist_view(self, request, extra_context=None):
        response = super().changelist_view(request, extra_context=extra_context)
        context = getattr(response, "context_data", None)
        if context and "cl" in context:
            totals = context["cl"].queryset.aggregate(
                live_pesewas=Sum("amount_pesewas", filter=Q(status="success", mode="live")),
                live_count=Count("pk", filter=Q(status="success", mode="live")),
                test_pesewas=Sum("amount_pesewas", filter=Q(status="success", mode="test")),
                test_count=Count("pk", filter=Q(status="success", mode="test")),
            )
            context["donation_totals"] = {
                "live_amount": Decimal(totals["live_pesewas"] or 0) / 100,
                "live_count": totals["live_count"],
                "test_amount": Decimal(totals["test_pesewas"] or 0) / 100,
                "test_count": totals["test_count"],
            }
        return response

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description="Private receipt")
    def receipt_page(self, obj):
        return format_html('<a href="{}">Open receipt</a>', reverse("donation-receipt", kwargs={"token": obj.receipt_token}))

    @admin.action(description="Export selected donation records as CSV", permissions=["view"])
    def export_donations(self, request, queryset):
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = 'attachment; filename="earg-donations.csv"'
        response["Cache-Control"] = "no-store, private"
        writer = csv.writer(response)
        columns = ["reference", "donor_name", "donor_email", "amount", "currency", "mode", "status", "payment_id", "channel", "created_at", "confirmed_at"]
        writer.writerow(columns)
        for donation in queryset.iterator():
            writer.writerow([_csv_value(getattr(donation, field)) for field in columns])
        return response


@admin.register(DonationWebhookEvent, site=site)
class DonationWebhookEventAdmin(admin.ModelAdmin):
    list_display = ["donation", "event_type", "received_at", "processed_at"]
    readonly_fields = ["donation", "event_type", "received_at", "processed_at"]
    fields = readonly_fields
    def has_add_permission(self, request):
        return False
    def has_change_permission(self, request, obj=None):
        return False
    def has_delete_permission(self, request, obj=None):
        return False

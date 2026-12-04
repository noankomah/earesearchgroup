import hashlib
import json
import uuid
from django.conf import settings
from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt, ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_http_methods, require_POST
from .donation_forms import DonationForm
from .donation_models import Donation, DonationWebhookEvent, DonationConfigurationError, get_donation_settings
from .limits import allow_request
from .paystack import PaystackError, PaymentMismatch, initialize_transaction, verify_transaction, validate_payment_data, reconcile_payment, reconcile_refund, verify_webhook_signature


def _private_response(response):
    response["Cache-Control"] = "no-store, private"
    response["Referrer-Policy"] = "no-referrer"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response


@require_http_methods(["GET", "POST"])
@ensure_csrf_cookie
def donate(request):
    configuration = get_donation_settings()
    available = configuration.is_available()
    form = DonationForm(request.POST if request.method == "POST" else None, payment_settings=configuration)
    status = 200
    if request.method == "POST":
        if not available:
            return _private_response(render(request, "pages/donate.html", {"payment_settings": configuration, "donations_enabled": False, "form": form}, status=503))
        if not allow_request(request, "donation-init", 12):
            form.add_error(None, "Please wait before starting another donation.")
            status = 429
        elif form.is_valid():
            if form.cleaned_data.get("website"):
                form.add_error(None, "The donation could not be started. Please try again.")
                status = 400
            elif not request.is_secure() and not settings.DEBUG:
                form.add_error(None, "Donations require a secure HTTPS connection.")
                status = 400
            else:
                # Recheck and snapshot settings under a lock so activation/keys cannot
                # be switched between checking the form and creating this payment.
                with transaction.atomic():
                    configuration = type(configuration).objects.select_for_update().get(pk=1)
                    if not configuration.is_available() or int(form.cleaned_data["amount"] * 100) < configuration.minimum_amount_pesewas:
                        form.add_error(None, "Donation settings changed. Please reload this page and try again.")
                        status = 409
                        donation = None
                    else:
                        donation = Donation.objects.create(reference="earg-" + uuid.uuid4().hex,
                            donor_name=form.cleaned_data["donor_name"], donor_email=form.cleaned_data["donor_email"],
                            amount_pesewas=int(form.cleaned_data["amount"] * 100), currency="GHS", mode=configuration.mode,
                            encrypted_secret_key=configuration.encrypted_secret_key, encrypted_webhook_secret=configuration.encrypted_webhook_secret)
                if donation:
                    try:
                        checkout = initialize_transaction(donation, request.build_absolute_uri(reverse("donation-callback")))
                    except (PaystackError, DonationConfigurationError):
                        # A timeout can happen after the provider created checkout;
                        # leave pending so a genuine later webhook can reconcile it.
                        form.add_error(None, "We could not open secure checkout. Please try again later. No payment has been confirmed here.")
                        status = 502
                    else:
                        return _private_response(redirect(checkout))
        else:
            status = 422
    return _private_response(render(request, "pages/donate.html", {"payment_settings": configuration, "donations_enabled": available, "form": form}, status=status))


@require_GET
def donation_callback(request):
    reference = request.GET.get("reference") or request.GET.get("trxref", "")
    donation = get_object_or_404(Donation, reference=reference)
    if donation.status not in {"success", "refunded"}:
        try:
            donation = reconcile_payment(donation, verify_transaction(donation))
        except (PaystackError, DonationConfigurationError):
            # Neither a query parameter nor an unverified provider response can mark paid.
            pass
    return _private_response(redirect("donation-receipt", token=donation.receipt_token))


@require_GET
def donation_receipt(request, token):
    donation = get_object_or_404(Donation, receipt_token=token)
    return _private_response(render(request, "pages/donation_result.html", {"donation": donation, "payment_settings": get_donation_settings()}))


def _event_reference(data, event_type=""):
    transaction_data = data.get("transaction")
    if event_type.startswith("refund."):
        # A refund's own reference is not necessarily its original payment.
        original = data.get("transaction_reference")
        if isinstance(original, str):
            return original
        if isinstance(transaction_data, dict) and isinstance(transaction_data.get("reference"), str):
            return transaction_data["reference"]
    reference = data.get("reference")
    if isinstance(reference, str):
        return reference
    return transaction_data.get("reference", "") if isinstance(transaction_data, dict) else ""


@csrf_exempt
@require_POST
def donation_webhook(request):
    raw = request.body
    if len(raw) > 256_000:
        return HttpResponse(status=413)
    try:
        payload = json.loads(raw)
    except (ValueError, UnicodeError):
        return HttpResponse(status=400)
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), dict):
        return HttpResponse(status=400)
    event_type = payload.get("event")
    if not isinstance(event_type, str) or len(event_type) > 80:
        return HttpResponse(status=400)
    data = payload["data"]
    reference = _event_reference(data, event_type)
    # Untrusted JSON is only used to locate a candidate credential snapshot.
    # No payment state is processed until the exact raw bytes authenticate.
    donation = Donation.objects.filter(reference=reference).first() if reference else None
    if donation is None and event_type == "refund.processed":
        payment_id = data.get("transaction")
        if type(payment_id) is int:
            donation = Donation.objects.filter(payment_id=str(payment_id)).first()
    if donation is None:
        return HttpResponse(status=401)
    try:
        authenticated = verify_webhook_signature(raw, request.headers.get("Paystack-Signature", ""), request.headers.get("X-Paystack-Signature", ""), donation.get_webhook_secret(), donation.get_secret_key())
    except DonationConfigurationError:
        return HttpResponse(status=503)
    if not authenticated:
        return HttpResponse(status=401)
    if not isinstance(event_type, str) or len(event_type) > 80:
        return HttpResponse(status=400)
    event, _ = DonationWebhookEvent.objects.get_or_create(digest=hashlib.sha256(raw).hexdigest(), defaults={"donation": donation, "event_type": event_type})
    if event.processed_at:
        return HttpResponse(status=200)
    try:
        if event_type == "charge.success":
            validate_payment_data(donation, data, require_success=True)
            if donation.status in {"success", "refunded"} and donation.payment_id != str(data["id"]):
                raise PaymentMismatch("The payment identifier does not match the saved payment.")
            if donation.status not in {"success", "refunded"}:
                verified = verify_transaction(donation)
                validate_payment_data(donation, verified, require_success=True)
                donation = reconcile_payment(donation, verified)
        elif event_type == "refund.processed":
            # Verify and bind the original transaction even when the charge
            # event or browser callback has not arrived yet. Do not acknowledge
            # an indeterminate refund as processed: Paystack must retry it.
            donation = reconcile_refund(donation, data, verify_transaction(donation))
    except PaymentMismatch:
        return HttpResponse(status=400)
    except (PaystackError, DonationConfigurationError):
        return HttpResponse(status=503)
    with transaction.atomic():
        locked_event = DonationWebhookEvent.objects.select_for_update().get(pk=event.pk)
        if not locked_event.processed_at:
            locked_event.processed_at = timezone.now()
            locked_event.save(update_fields=["processed_at"])
    return HttpResponse(status=200)

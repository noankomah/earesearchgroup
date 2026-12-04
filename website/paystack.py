"""Small server-only Paystack client and payment reconciliation.

Reference: https://paystack.com/docs/payments/webhooks/ and the transaction API.
No card data, provider responses, or credentials are written to logs.
"""
import hashlib
import hmac
import json
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from django.conf import settings
from django.core.mail import EmailMessage, get_connection
from django.db import transaction
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from .donation_models import Donation, DonationConfigurationError


class PaystackError(Exception):
    pass


class PaymentMismatch(PaystackError):
    pass


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@sensitive_variables("secret", "payload", "request")
def _request(path, secret, payload=None):
    if not secret:
        raise PaystackError("Payment credentials are unavailable.")
    body = json.dumps(payload).encode() if payload is not None else None
    request = Request("https://api.paystack.co" + path, data=body,
        headers={"Authorization": "Bearer " + secret, "Content-Type": "application/json", "Accept": "application/json"},
        method="POST" if payload is not None else "GET")
    try:
        with build_opener(_NoRedirect()).open(request, timeout=15) as response:
            raw = response.read(512_001)
        if len(raw) > 512_000:
            raise PaystackError("The payment provider returned an invalid response.")
        result = json.loads(raw)
        if not isinstance(result, dict) or result.get("status") is not True or not isinstance(result.get("data"), dict):
            raise PaystackError("The payment provider could not complete this request.")
        return result["data"]
    except (HTTPError, URLError, TimeoutError, OSError, ValueError, UnicodeError):
        raise PaystackError("The payment provider is temporarily unavailable. Please try again later.") from None


def safe_checkout_url(value):
    if not isinstance(value, str):
        raise PaystackError("The payment provider returned an invalid checkout address.")
    try:
        parsed = urlsplit(value)
        valid = parsed.scheme == "https" and parsed.hostname == "checkout.paystack.com" and parsed.port in (None, 443) and not parsed.username and not parsed.password and not parsed.fragment
    except ValueError:
        valid = False
    if not valid or any(character.isspace() for character in value):
        raise PaystackError("The payment provider returned an invalid checkout address.")
    return value


def initialize_transaction(donation, callback_url):
    data = _request("/transaction/initialize", donation.get_secret_key(), {
        "email": donation.donor_email, "amount": donation.amount_pesewas, "currency": donation.currency,
        "reference": donation.reference, "callback_url": callback_url,
        "metadata": {"donation_reference": donation.reference},
    })
    if data.get("reference") != donation.reference:
        raise PaymentMismatch("The checkout reference could not be confirmed.")
    return safe_checkout_url(data.get("authorization_url"))


def verify_transaction(donation):
    if not re.fullmatch(r"earg-[a-f0-9]{32}", donation.reference):
        raise PaystackError("The donation reference is invalid.")
    return _request("/transaction/verify/" + quote(donation.reference, safe=""), donation.get_secret_key())


def validate_payment_data(donation, data, require_success=False):
    if not isinstance(data, dict) or data.get("reference") != donation.reference or type(data.get("amount")) is not int or data["amount"] != donation.amount_pesewas or data.get("currency") != donation.currency or data.get("domain") != donation.mode:
        raise PaymentMismatch("The payment details could not be confirmed.")
    if require_success and data.get("status") != "success":
        raise PaymentMismatch("The payment has not been confirmed as successful.")
    if data.get("status") == "success":
        payment_id = data.get("id")
        if type(payment_id) is not int or payment_id <= 0:
            raise PaymentMismatch("The payment identifier could not be confirmed.")
        return str(payment_id)
    return ""


def reconcile_payment(donation, data):
    payment_id = validate_payment_data(donation, data)
    success_now = False
    with transaction.atomic():
        current = Donation.objects.select_for_update().get(pk=donation.pk)
        if current.status in {"success", "refunded"}:
            if payment_id and current.payment_id and current.payment_id != payment_id:
                raise PaymentMismatch("The payment identifier does not match the saved payment.")
            return current
        provider_status = data.get("status")
        if provider_status == "success":
            current.status = "success"
            current.payment_id = payment_id
            current.channel = str(data.get("channel", ""))[:40]
            current.confirmed_at = timezone.now()
            success_now = True
        elif provider_status in {"failed", "abandoned"}:
            current.status = provider_status
        # Unknown/ongoing states leave the payment pending, not paid.
        current.save(update_fields=["status", "payment_id", "channel", "confirmed_at"])
    if success_now:
        send_receipt(current)
        current.refresh_from_db()
    return current



def _positive_integer(value):
    if type(value) is int:
        return value if value > 0 else None
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,12}", value):
        number = int(value)
        return number if number > 0 else None
    return None


def reconcile_refund(donation, refund_data, verified):
    """Bind an authenticated full refund to the original verified transaction.

    A processed refund may arrive before charge.success. Paystack documents
    the original transaction as reversed after a processed refund, so both
    success and reversed are recognized here, never pending/unknown states.
    This path deliberately never sends a successful-payment receipt.
    """
    amount = _positive_integer(refund_data.get("amount"))
    if amount != donation.amount_pesewas or refund_data.get("currency") != donation.currency:
        raise PaymentMismatch("The refund details do not match the donation.")
    if refund_data.get("domain", donation.mode) != donation.mode or refund_data.get("status", "processed") != "processed":
        raise PaymentMismatch("The refund mode or status does not match the donation.")
    validate_payment_data(donation, verified)
    if verified.get("status") not in {"success", "reversed"}:
        raise PaystackError("The original transaction cannot yet be confirmed. Retry the refund event later.")
    payment_id = _positive_integer(verified.get("id"))
    if payment_id is None:
        raise PaymentMismatch("The original transaction identifier could not be confirmed.")
    payment_id = str(payment_id)
    # Some webhook versions include only transaction_reference; the server
    # verification supplies its exact ID. If transaction is supplied, its ID
    # must match too, rather than trusting only the reference and amount.
    if "transaction" in refund_data:
        transaction_data = refund_data["transaction"]
        if isinstance(transaction_data, dict):
            supplied_id = _positive_integer(transaction_data.get("id"))
            if transaction_data.get("reference", donation.reference) != donation.reference:
                raise PaymentMismatch("The refund transaction reference does not match.")
        else:
            supplied_id = _positive_integer(transaction_data)
        if supplied_id is None or str(supplied_id) != payment_id:
            raise PaymentMismatch("The refund belongs to a different original transaction.")
    if refund_data.get("transaction_reference", donation.reference) != donation.reference:
        raise PaymentMismatch("The refund transaction reference does not match.")
    with transaction.atomic():
        current = Donation.objects.select_for_update().get(pk=donation.pk)
        if current.payment_id and current.payment_id != payment_id:
            raise PaymentMismatch("The original transaction does not match the saved payment.")
        if current.status != "refunded":
            current.status = "refunded"
            current.payment_id = payment_id
            current.channel = str(verified.get("channel", ""))[:40]
            current.confirmed_at = current.confirmed_at or timezone.now()
            current.save(update_fields=["status", "payment_id", "channel", "confirmed_at"])
    return current


def send_receipt(donation):
    """Claim one receipt attempt; email failure never reverses a payment."""
    now = timezone.now()
    claimed = Donation.objects.filter(pk=donation.pk, status="success", receipt_attempted_at__isnull=True).update(receipt_attempted_at=now)
    if not claimed:
        return
    backend = settings.EMAIL_BACKEND
    if backend in {"django.core.mail.backends.console.EmailBackend", "django.core.mail.backends.dummy.EmailBackend", "django.core.mail.backends.filebased.EmailBackend"}:
        Donation.objects.filter(pk=donation.pk).update(receipt_delivery="not_configured")
        return
    try:
        message = EmailMessage(subject="EA Research Group donation receipt", body=(
            "Thank you for supporting EA Research Group.\n\n"
            f"Reference: {donation.reference}\nAmount: GHS {donation.amount:.2f}\n"
            f"Mode: {donation.mode}\nStatus: Confirmed\n"
        ), from_email=settings.DEFAULT_FROM_EMAIL, to=[donation.donor_email], connection=get_connection(timeout=10))
        delivered = message.send(fail_silently=False) == 1
    except Exception:
        # Deliberately do not log the exception or its provider response.
        delivered = False
    Donation.objects.filter(pk=donation.pk).update(receipt_delivery="sent" if delivered else "failed", receipt_sent_at=timezone.now() if delivered else None)


@sensitive_variables("signing_secret", "api_secret", "expected")
def verify_webhook_signature(raw_body, modern_header, legacy_header, signing_secret, api_secret, now=None):
    if modern_header:
        if not signing_secret or len(modern_header) > 4096:
            return False
        timestamp = None
        signatures = []
        for part in modern_header.split(","):
            key, separator, value = part.strip().partition("=")
            if not separator:
                continue
            if key == "t":
                if timestamp is not None or not re.fullmatch(r"[0-9]{1,12}", value):
                    return False
                timestamp = value
            elif key == "v1":
                key_id, separator, signature = value.partition(":")
                if separator and key_id.startswith("whk_") and re.fullmatch(r"[a-f0-9]{128}", signature):
                    signatures.append(signature)
        if timestamp is None or abs((time.time() if now is None else now) - int(timestamp)) > 300:
            return False
        expected = hmac.new(signing_secret.encode(), timestamp.encode() + b"." + raw_body, hashlib.sha512).hexdigest()
        return any(hmac.compare_digest(expected, signature) for signature in signatures)
    # Once a v2 secret is configured, do not silently downgrade to the old header.
    if signing_secret or not api_secret or not re.fullmatch(r"[a-f0-9]{128}", legacy_header or ""):
        return False
    expected = hmac.new(api_secret.encode(), raw_body, hashlib.sha512).hexdigest()
    return hmac.compare_digest(expected, legacy_header)

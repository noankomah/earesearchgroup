from django.urls import path
from . import donation_views

urlpatterns = [
    path("donate/", donation_views.donate, name="donate"),
    path("donate/callback/", donation_views.donation_callback, name="donation-callback"),
    path("donate/webhook/", donation_views.donation_webhook, name="donation-webhook"),
    path("donate/receipt/<uuid:token>/", donation_views.donation_receipt, name="donation-receipt"),
]

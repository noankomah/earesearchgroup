"""Idempotent setup for new workspace roles and public feature entry points."""
from django.contrib.auth.models import Group, Permission
from .models import ContentBlock, DonationSettings, NavigationLink, Program


def seed_features():
    from .program_seed import seed_programs

    _, first_role_setup = ContentBlock.objects.get_or_create(key="system-feature-roles-v1", defaults={
        "page": "system", "label": "Programs and payment roles configured", "value": "1"})
    roles = {
        "Operations officers": ["manage_donation_settings", "view_donationsettings",
            "change_donationsettings", "view_donation", "view_donationwebhookevent"],
        "Program editors": ["view_program", "add_program", "change_program",
            "view_researchproject", "add_researchproject", "change_researchproject",
            "view_plant", "add_plant", "change_plant"],
        "Plant editors": ["view_program", "view_researchproject", "view_plant", "add_plant", "change_plant"],
        "Content publishers": ["view_program", "change_program", "publish_program",
            "view_researchproject", "change_researchproject", "publish_researchproject",
            "view_plant", "change_plant", "publish_plant"],
    }
    for name, codenames in roles.items():
        group, created = Group.objects.get_or_create(name=name)
        # Add new capabilities once, retaining deliberate later permission changes.
        if created or first_role_setup:
            group.permissions.add(*Permission.objects.filter(content_type__app_label="website", codename__in=codenames))

    DonationSettings.objects.get_or_create(pk=1)
    ContentBlock.objects.get_or_create(key="donate-button-label", defaults={
        "page": "donations", "label": "Donate button label", "value": "Donate"})
    seed_programs()

    labels = {
        "mentorship-and-fellowship": "Mentorship and Fellowship",
        "research-capacity": "Research Capacity",
        "community-research": "Community Research",
        "consultancy-and-partnerships": "Consultancy and Partnerships",
    }
    for program in Program.objects.filter(slug__in=labels):
        # Connect only the original disabled placeholders; never replace edited menus.
        NavigationLink.objects.filter(location="header", label=labels[program.slug],
            url__in=["#", ""], is_disabled=True).update(url=program.get_absolute_url(), is_disabled=False)

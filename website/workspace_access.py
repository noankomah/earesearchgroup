"""A restricted student profile overrides broad groups and model permissions."""
from django.core.exceptions import ObjectDoesNotExist
from django.urls import reverse


def restricted_program_access(user):
    if not user.is_authenticated:
        return None
    try:
        access = user.program_workspace_access
    except ObjectDoesNotExist:
        return None
    return access if access.restricted_to_programs else None


def program_action_allowed(user, model, action):
    """Return None for normal accounts, otherwise the explicit student action."""
    access = restricted_program_access(user)
    if access is None:
        return None
    if not user.is_active or model._meta.app_label != "website":
        return False
    name = model._meta.model_name
    if name not in {"program", "researchproject", "plant"}:
        return False
    if action == "view":
        return True
    fields = {
        ("program", "change"): "can_edit_programs",
        ("researchproject", "change"): "can_edit_projects",
        ("researchproject", "add"): "can_add_projects",
        ("plant", "change"): "can_edit_plants",
        ("plant", "add"): "can_add_plants",
    }
    field = fields.get((name, action))
    return bool(field and getattr(access, field))


def program_workspace_home(user):
    access = restricted_program_access(user)
    if access is None:
        return reverse("team-dashboard")
    programs = list(access.programs.values_list("pk", flat=True)[:2])
    if len(programs) == 1:
        return reverse("team-projects", args=[programs[0]])
    return reverse("team-programs")


def workspace_context(request):
    access = restricted_program_access(request.user)
    home = program_workspace_home(request.user)
    single_program = access is not None and home != reverse("team-programs")
    return {
        "program_restricted": access is not None,
        "program_workspace_home": home,
        "program_workspace_label": "My program" if single_program else "My programs",
        "program_workspace_title": "Student workspace" if access is not None else "Team workspace",
    }

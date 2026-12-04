from django.db.models import Q
from .workspace_access import restricted_program_access

def assigned_to(user, model):
    if not user.is_authenticated or not user.is_active:
        return model.objects.none()
    access = restricted_program_access(user)
    if access is not None:
        programs = access.programs.values("pk")
        lookups = {"program": "pk__in", "researchproject": "program_id__in", "plant": "project__program_id__in"}
        lookup = lookups.get(model._meta.model_name) if model._meta.app_label == "website" else None
        return model.objects.filter(**{lookup: programs}) if lookup else model.objects.none()
    if user.is_superuser:
        return model.objects.all()
    return model.objects.filter(Q(owner=user) | Q(editor_group__in=user.groups.all())).distinct()

def can_publish(user, model):
    return (user.is_authenticated and user.is_active and restricted_program_access(user) is None
        and (user.is_superuser or user.has_perm(f"website.publish_{model._meta.model_name}")))

"""Scoped, explicit homepage replacement without changing publication state."""
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views.decorators.http import require_POST
from .access import assigned_to, can_publish
from .homepage import homepage_image_for
from .homepage_positions import (DISPLAY_POSITIONS, HomepagePositionError,
    assign_homepage_position, clear_homepage_position, placement_position, lock_slideshow_state)
from .models import IMAGE_VALIDATORS, Publication, Opportunity, Program, ResearchProject, Event
from .workspace_access import restricted_program_access


HOMEPAGE_TYPES = {
    "publications": Publication, "opportunities": Opportunity, "programs": Program,
    "projects": ResearchProject, "events": Event,
}


class HomepageCoverForm(forms.Form):
    cover = forms.ImageField(required=False, validators=IMAGE_VALIDATORS)


def homepage_edit_url(kind, item):
    if kind == "programs":
        return reverse("team-program-edit", args=[item.pk])
    if kind == "projects":
        return reverse("team-project-edit", args=[item.pk])
    return reverse("team-edit", args=[kind, item.pk])


def annotate_homepage_controls(user, items, kind):
    items = list(items)
    model = HOMEPAGE_TYPES.get(kind)
    allowed = (model and user.is_authenticated and user.is_active
        and restricted_program_access(user) is None
        and user.has_perm(f"website.change_{model._meta.model_name}"))
    assigned_ids = set(assigned_to(user, model).filter(pk__in=[item.pk for item in items]).values_list("pk", flat=True)) if allowed and items else set()
    for item in items:
        item_allowed = item.pk in assigned_ids
        image_field = "cover" if kind in {"programs", "projects"} else "homepage_image"
        item.homepage_edit_url = homepage_edit_url(kind, item) + "#id_" + image_field if item_allowed else ""
        item.homepage_toggle_url = reverse("team-homepage-toggle", args=[kind, item.pk]) if item_allowed and can_publish(user, model) else ""
        if item.homepage_toggle_url:
            item.homepage_accepts_cover = kind in {"programs", "projects"}
            item.homepage_needs_image = item.homepage_accepts_cover and not homepage_image_for(item)
            current = placement_position(item)
            item.homepage_position = current
            item.homepage_position_choices = [
                {"value": position, "selected": position == current}
                for position in DISPLAY_POSITIONS
            ]
    return items


def _workspace_redirect(kind, item):
    if kind == "programs":
        return redirect("team-programs")
    if kind == "projects":
        return redirect("team-projects", program_pk=item.program_id)
    return redirect("team-section", section=kind)


@login_required
@require_POST
def team_homepage_toggle(request, kind, pk):
    model = HOMEPAGE_TYPES.get(kind)
    if model is None:
        raise Http404
    if (restricted_program_access(request.user) is not None
            or not request.user.has_perm(f"website.change_{model._meta.model_name}")
            or not can_publish(request.user, model)):
        raise PermissionDenied
    try:
        with transaction.atomic():
            lock_slideshow_state()
            item = get_object_or_404(assigned_to(request.user, model).select_for_update(), pk=pk)
            action = request.POST.get("action", "toggle")
            if action not in {"toggle", "save", "remove"}:
                raise HomepagePositionError("Choose a slideshow action and position.")
            remove = action == "remove" or (action == "toggle" and item.show_on_homepage)
            if remove:
                clear_homepage_position(item)
                item.show_on_homepage = False
            else:
                cover = None
                if kind in {"programs", "projects"}:
                    upload_form = HomepageCoverForm(request.POST, request.FILES)
                    if not upload_form.is_valid():
                        raise HomepagePositionError("Choose a valid image. " + " ".join(upload_form.errors.get("cover", [])))
                    cover = upload_form.cleaned_data.get("cover")
                    if cover:
                        item.cover = cover
                if not homepage_image_for(item):
                    if kind in {"programs", "projects"}:
                        messages.error(request, "Choose an image beside the position, then click Save position. The same image is used on the page and homepage.")
                        return _workspace_redirect(kind, item)
                    messages.info(request, "Add a homepage flyer or cover image first, then select its homepage position.")
                    return redirect(homepage_edit_url(kind, item) + "#id_homepage_image")
                assign_homepage_position(item, request.POST.get("homepage_position"))
                item.show_on_homepage = True
            fields = ["show_on_homepage", "updated_at"]
            if not remove and kind in {"programs", "projects"} and cover:
                fields.append("cover")
            item.save(update_fields=fields)
    except HomepagePositionError as error:
        messages.error(request, " ".join(error.messages))
    else:
        if item.show_on_homepage:
            messages.success(request, "Homepage position saved. Other slides shift automatically. The flyer appears while published and available.")
        else:
            messages.success(request, "Replacement removed. The original slideshow image will show again.")
    return _workspace_redirect(kind, item)

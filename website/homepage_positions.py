"""Move slideshow items by inserting them and shifting the intervening images."""
from django import forms
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.db.transaction import TransactionManagementError

from . import models
from .homepage_models import default_slideshow_order, validate_slideshow_order


# Replacement identities retain their original fallback photographs. Their display
# positions can move anywhere in the slideshow, just like the other four images.
REPLACEABLE_POSITIONS = (3, 5, 6, 7, 8)
DISPLAY_POSITIONS = tuple(range(1, 10))
_CAPACITY_MESSAGE = "All five flyer spaces are in use. Remove an existing homepage flyer before adding another."
_POSITION_MESSAGE = "Choose a slideshow position from 1 to 9."


class HomepagePositionError(ValidationError):
    """A slideshow move or replacement cannot be saved."""


def _content_type(item):
    return ContentType.objects.get_for_model(item)


def _is_original(item):
    return isinstance(item, models.HeroSlide) and item.original_position is not None


def _normalized_position(position):
    if position in (None, ""):
        return None
    if isinstance(position, bool) or not isinstance(position, (int, str)):
        raise HomepagePositionError(_POSITION_MESSAGE)
    try:
        normalized = int(position)
    except (TypeError, ValueError, OverflowError):
        normalized = None
    if normalized not in DISPLAY_POSITIONS:
        raise HomepagePositionError(_POSITION_MESSAGE)
    return normalized


def _validated_order(value):
    try:
        validate_slideshow_order(value)
    except ValidationError:
        # A malformed legacy/manual database value must not break the public site.
        return default_slideshow_order()
    return list(value)


def slideshow_order():
    """Read the nine display identities without creating or changing records."""
    order = models.HomepageSlideshowState.objects.filter(pk=1).values_list("order", flat=True).first()
    return _validated_order(order)


def lock_slideshow_state():
    """Return the global state lock; the caller must already be inside atomic()."""
    if not connection.in_atomic_block:
        raise TransactionManagementError("Lock the slideshow state inside transaction.atomic().")
    models.HomepageSlideshowState.objects.get_or_create(pk=1)
    return models.HomepageSlideshowState.objects.select_for_update().get(pk=1)


def _placement(item):
    if not item.pk:
        return None
    return models.HomepagePlacement.objects.filter(content_type=_content_type(item), object_id=item.pk).first()


def placement_position(item):
    """Return this item's current display position, including original images."""
    if not item.pk:
        return None
    if _is_original(item):
        anchor = item.original_position
    else:
        placement = _placement(item)
        anchor = placement.position if placement else None
    return slideshow_order().index(anchor) + 1 if anchor in DISPLAY_POSITIONS else None


def _validate_target(item):
    if item._meta.app_label != "website" or item._meta.model_name not in models.HomepagePlacement.ALLOWED_MODELS:
        raise HomepagePositionError("This type of content cannot be shown in the homepage slideshow.")


def validate_position(item, position):
    """Normalize a display position; occupied positions are valid insert targets."""
    position = _normalized_position(position)
    if position is None:
        return None
    _validate_target(item)
    if not _is_original(item) and _placement(item) is None:
        occupied = set(models.HomepagePlacement.objects.values_list("position", flat=True))
        if not any(anchor not in occupied for anchor in REPLACEABLE_POSITIONS):
            raise HomepagePositionError(_CAPACITY_MESSAGE)
    return position


def assign_homepage_position(item, position):
    """Insert an item at any display position and shift the others atomically."""
    if not item.pk:
        raise HomepagePositionError("Save this item before assigning its slideshow position.")
    position = _normalized_position(position)
    if position is None:
        raise HomepagePositionError("Choose a slideshow position before showing this item on the homepage.")
    _validate_target(item)
    try:
        with transaction.atomic():
            state = lock_slideshow_state()
            # Every caller locks global state before a target row. This prevents
            # simultaneous moves from losing or duplicating any display identity.
            type(item)._default_manager.select_for_update().get(pk=item.pk)
            order = _validated_order(state.order)
            if _is_original(item):
                anchor = item.original_position
                placement = item
            else:
                content_type = _content_type(item)
                placement = models.HomepagePlacement.objects.select_for_update().filter(
                    content_type=content_type, object_id=item.pk).first()
                if placement is not None:
                    anchor = placement.position
                else:
                    occupied = set(models.HomepagePlacement.objects.values_list("position", flat=True))
                    free = [anchor for anchor in order
                            if anchor in REPLACEABLE_POSITIONS and anchor not in occupied]
                    if not free:
                        raise HomepagePositionError(_CAPACITY_MESSAGE)
                    # Prefer the target photograph, then a free photograph after
                    # it. Inserting at an occupied target then pushes that image
                    # right instead of first removing a photograph ahead of it.
                    # At the end of the slideshow, use the closest free image to
                    # its left so the other images move as little as possible.
                    following = [anchor for anchor in free if order.index(anchor) >= position - 1]
                    anchor = following[0] if following else free[-1]
                    placement = models.HomepagePlacement.objects.create(
                        content_type=content_type, object_id=item.pk, position=anchor)
            order.remove(anchor)
            order.insert(position - 1, anchor)
            if state.order != order:
                state.order = order
                state.save(update_fields=["order"])
            return placement
    except IntegrityError as exc:
        raise HomepagePositionError("The slideshow changed while saving. Reload this page and try again.") from exc


def clear_homepage_position(item):
    """Remove a replacement, restoring its photograph without undoing the order."""
    if not item.pk:
        return
    if _is_original(item):
        raise HomepagePositionError("Original slideshow images can be moved, but cannot be removed as replacements.")
    with transaction.atomic():
        lock_slideshow_state()
        type(item)._default_manager.select_for_update().get(pk=item.pk)
        models.HomepagePlacement.objects.filter(content_type=_content_type(item), object_id=item.pk).delete()


class HomepagePositionForm(forms.ModelForm):
    """Shared team/admin selector; callers invoke its save hook within atomic()."""
    homepage_position = forms.TypedChoiceField(
        label="Homepage slideshow position",
        choices=[("", "Choose a position")] + [(position, f"Position {position}") for position in DISPLAY_POSITIONS],
        coerce=int,
        empty_value=None,
        required=False,
        help_text="Choose any position from 1 to 9. The other images shift to make room; the slideshow keeps a maximum of nine images.",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        field = self.fields.get("homepage_position")
        if field is None:
            return
        current = placement_position(self.instance)
        field.choices = [ ("", "Choose a position") ] + [
            (position, f"Position {position}" + (" (current position)" if position == current else ""))
            for position in DISPLAY_POSITIONS
        ]
        field.initial = self.initial["homepage_position"] = current
        if _is_original(self.instance):
            field.required = True
            field.help_text = "Move this image to any position from 1 to 9. The images between its old and new positions shift automatically."

    def clean(self):
        cleaned = super().clean()
        # Student forms remove this field completely. Forged posted values cannot
        # reorder the publisher's slideshow or change its existing selections.
        if "homepage_position" not in self.fields:
            return cleaned
        position = cleaned.get("homepage_position")
        if "show_on_homepage" in self.fields and not _is_original(self.instance):
            if not cleaned.get("show_on_homepage"):
                return cleaned
            if not position and "homepage_position" not in self.errors:
                self.add_error("homepage_position", "Choose a slideshow position before showing this item on the homepage.")
                return cleaned
        if position:
            try:
                validate_position(self.instance, position)
            except HomepagePositionError as exc:
                self.add_error("homepage_position", exc)
        return cleaned

    def save_homepage_position(self):
        """Call after saving the instance, inside the caller's transaction."""
        if "homepage_position" not in self.fields:
            return
        position = self.cleaned_data.get("homepage_position")
        if _is_original(self.instance):
            assign_homepage_position(self.instance, position)
        elif "show_on_homepage" in self.fields and not self.cleaned_data.get("show_on_homepage"):
            clear_homepage_position(self.instance)
        elif position is None:
            clear_homepage_position(self.instance)
        else:
            assign_homepage_position(self.instance, position)

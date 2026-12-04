"""Replacement identities and display order for the nine-image slideshow."""
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import models


def default_slideshow_order():
    return list(range(1, 10))


def validate_slideshow_order(value):
    """Require each of the nine original identities exactly once."""
    if (not isinstance(value, list) or len(value) != 9
            or any(type(number) is not int for number in value)
            or set(value) != set(range(1, 10))):
        raise ValidationError("The slideshow order must contain each image from 1 to 9 exactly once.")


class HomepageSlideshowState(models.Model):
    """One lockable record serializes insert-and-shift ordering and replacements."""
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    order = models.JSONField(default=default_slideshow_order, validators=[validate_slideshow_order])

    class Meta:
        verbose_name = "homepage slideshow order"
        constraints = [models.CheckConstraint(condition=models.Q(id=1), name="homepage_slideshow_singleton")]

    def save(self, *args, **kwargs):
        if self.pk != 1:
            raise ValidationError("There can only be one homepage slideshow order.")
        validate_slideshow_order(self.order)
        return super().save(*args, **kwargs)

    def __str__(self):
        return "Homepage slideshow order"


class HomepagePlacement(models.Model):
    ALLOWED_MODELS = ("heroslide", "publication", "opportunity", "program", "researchproject", "event")
    position = models.PositiveSmallIntegerField(unique=True,
        choices=[(number, f"Position {number}") for number in (3, 5, 6, 7, 8)])
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE,
        limit_choices_to={"app_label": "website", "model__in": ALLOWED_MODELS})
    object_id = models.PositiveBigIntegerField()
    content_object = GenericForeignKey("content_type", "object_id")

    class Meta:
        ordering = ["position"]
        constraints = [
            models.CheckConstraint(condition=models.Q(position__in=[3, 5, 6, 7, 8]), name="homepage_replaceable_positions"),
            models.UniqueConstraint(fields=["content_type", "object_id"], name="homepage_unique_replacement"),
        ]

    def clean(self):
        super().clean()
        if not self.content_type_id:
            raise ValidationError("Choose an existing slideshow item.")
        if self.content_type.app_label != "website" or self.content_type.model not in self.ALLOWED_MODELS:
            raise ValidationError("This type of content cannot replace a slideshow image.")
        item = self.content_object
        if item is None:
            raise ValidationError("Choose an existing slideshow item.")
        if self.content_type.model == "heroslide" and item.original_position is not None:
            raise ValidationError("Original slideshow images are moved through the slideshow order.")

    def __str__(self):
        return f"Homepage position {self.position}"

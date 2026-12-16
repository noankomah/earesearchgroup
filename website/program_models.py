"""Editable programmes, community research projects and reviewed plant records."""
from pathlib import PurePath
from uuid import uuid4
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.urls import reverse
from .models import AssignedContent, PublishedContent, IMAGE_VALIDATORS
from .validators import validate_link


def plant_image_upload(instance, filename):
    # Keep uploads unguessable; the application serves them after a visibility check.
    return f"research/plants/{uuid4().hex}{PurePath(filename).suffix.lower()}"


class Program(PublishedContent):
    body = models.TextField(blank=True)
    cover = models.ImageField(upload_to="research/programs/%Y/%m/", blank=True, validators=IMAGE_VALIDATORS)
    cover_path = models.CharField(max_length=500, blank=True, validators=[validate_link])
    order = models.PositiveIntegerField(default=0)

    class Meta(PublishedContent.Meta):
        ordering = ["order", "title"]
        permissions = [("publish_program", "Can publish programmes")]

    def get_absolute_url(self):
        return reverse("program-detail", args=[self.slug])


class ResearchProject(PublishedContent):
    PLANT_REPOSITORY = "plant_repository"
    GENERIC = "generic"
    program = models.ForeignKey(Program, on_delete=models.PROTECT, related_name="research_projects")
    kind = models.CharField(max_length=24, choices=[(GENERIC, "Research project"), (PLANT_REPOSITORY, "Plant repository")], default=GENERIC)
    body = models.TextField(blank=True)
    cover = models.ImageField(upload_to="research/projects/%Y/%m/", blank=True, validators=IMAGE_VALIDATORS)
    cover_path = models.CharField(max_length=500, blank=True, validators=[validate_link])
    order = models.PositiveIntegerField(default=0)

    class Meta(PublishedContent.Meta):
        ordering = ["order", "title"]
        permissions = [("publish_researchproject", "Can publish research projects")]

    def clean(self):
        super().clean()
        if self.pk and self.kind != self.PLANT_REPOSITORY and self.plants.exists():
            raise ValidationError({"kind": "This project contains plant records. Keep it as a plant repository."})

    def get_absolute_url(self):
        return reverse("research-project-detail", args=[self.program.slug, self.slug])


class Plant(AssignedContent):
    project = models.ForeignKey(ResearchProject, on_delete=models.PROTECT, related_name="plants")
    slug = models.SlugField(max_length=260)
    common_name = models.CharField(max_length=240)
    botanical_name = models.CharField(max_length=240, blank=True)
    local_names = models.TextField(blank=True, help_text="Add local names and their languages, one per line.")
    family = models.CharField(max_length=180, blank=True)
    description = models.TextField("physical description", blank=True, help_text="Describe the plant's appearance, such as its leaves, flowers, stem and size.")
    documented_uses = models.TextField("medicinal uses", blank=True, help_text="Describe the plant's documented medicinal uses and include references that verify the information.")
    habitat = models.TextField(blank=True, help_text="Describe where the plant grows and its distribution.")
    cultivation = models.TextField(blank=True, help_text="Describe how the plant is grown and maintained.")
    preparation = models.TextField(blank=True, help_text="Describe documented preparation methods and cite their sources.")
    # Historical safety information is retained without relabelling it as a
    # cultivation or preparation method. It is no longer a team input.
    safety_notes = models.TextField(blank=True)
    references = models.TextField(blank=True, help_text="Add available references or source URLs that readers can use to verify the information, one per line.")
    order = models.PositiveIntegerField(default=0)
    is_published = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["order", "common_name", "pk"]
        constraints = [models.UniqueConstraint(fields=["project", "slug"], name="unique_plant_slug_in_project")]
        permissions = [("publish_plant", "Can publish reviewed plant records")]

    def clean(self):
        if self.project_id and self.project.kind != ResearchProject.PLANT_REPOSITORY:
            raise ValidationError({"project": "Choose a plant repository project."})

    def __str__(self):
        return self.common_name

    def get_absolute_url(self):
        return reverse("plant-detail", args=[self.project.program.slug, self.project.slug, self.slug])


class PlantRevision(models.Model):
    plant = models.OneToOneField(Plant, on_delete=models.CASCADE, related_name="pending_revision")
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    data = models.JSONField(default=dict)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self):
        return f"Pending changes: {self.plant}"


class PlantImage(models.Model):
    plant = models.ForeignKey(Plant, on_delete=models.CASCADE, related_name="images")
    revision = models.ForeignKey(PlantRevision, on_delete=models.CASCADE, null=True, blank=True, related_name="images")
    image = models.ImageField(upload_to=plant_image_upload, blank=True, validators=IMAGE_VALIDATORS)
    image_path = models.CharField(max_length=500, blank=True, validators=[validate_link], help_text="An existing image URL or site path; an upload takes priority.")
    caption = models.CharField(max_length=300, blank=True)
    alt_text = models.CharField(max_length=240, blank=True)
    credit = models.CharField(max_length=300, blank=True)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["order", "pk"]

    def clean(self):
        if not self.image and not self.image_path:
            raise ValidationError("Upload an image or provide an existing image path.")
        if self.revision_id and self.revision.plant_id != self.plant_id:
            raise ValidationError("The pending revision must belong to the same plant.")

    def save(self, *args, **kwargs):
        # Committed images are kept exactly as stored. New and replacement files
        # are converted before ImageField writes anything to private storage.
        if self.image and not self.image._committed:
            from .plant_images import prepare_plant_image
            self.image = prepare_plant_image(self.image.file)
        return super().save(*args, **kwargs)

    def __str__(self):
        return self.caption or f"{self.plant}: image {self.order + 1}"

    def get_absolute_url(self):
        return reverse("plant-image", args=[self.pk])

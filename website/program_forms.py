from django import forms
from django.utils.text import slugify
from .program_models import Program, ResearchProject, Plant, PlantImage
from .widgets import RichTextWidget
from .homepage_positions import HomepagePositionForm
from .homepage import homepage_image_for
from .plant_images import prepare_plant_image

PLANT_TEXT_FIELDS = ["slug", "common_name", "botanical_name", "local_names", "family", "habitat", "description", "documented_uses", "cultivation", "preparation", "safety_notes", "references", "order"]
MAX_PLANT_IMAGES = 3
IMAGE_META_FIELDS = ["caption", "alt_text", "credit", "order"]


class ProgramContentForm(HomepagePositionForm):
    """A single image and position control for programme workspace editors."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["cover"].label = "Image"
        self.fields["cover"].widget = forms.FileInput(attrs={"accept": "image/*"})
        self.fields["cover"].help_text = "Used on this page and in the homepage slideshow. Choose a file to replace the current image."
        self.fields["homepage_position"].help_text = (
            "Choose a position from 1 to 9 and save to show this image on the homepage. "
            "The other images shift to make room. Choose no position to remove this replacement."
        )

    @property
    def current_image_url(self):
        return homepage_image_for(self.instance)

    def clean(self):
        cleaned = super().clean()
        # Existing URLs stay unchanged when editors revise a title. New records
        # receive a readable, unique URL without exposing a technical slug field.
        if not self.instance.slug and cleaned.get("title"):
            model = type(self.instance)
            max_length = model._meta.get_field("slug").max_length
            base = slugify(cleaned["title"])[:max_length] or model._meta.model_name
            candidate = base
            suffix = 2
            existing = model.objects.exclude(pk=self.instance.pk)
            while existing.filter(slug=candidate).exists():
                tail = f"-{suffix}"
                candidate = base[:max_length - len(tail)] + tail
                suffix += 1
            self.instance.slug = candidate
        # Restricted student forms remove this field. Their saves must preserve
        # a publisher's existing image selection and any concurrent changes.
        if "homepage_position" not in self.fields:
            return cleaned
        position = cleaned.get("homepage_position")
        self.instance.show_on_homepage = bool(position)
        if position and not any((cleaned.get("cover"), self.instance.cover_path,
                                 self.instance.homepage_image, self.instance.homepage_image_path,
                                 isinstance(self.instance, Program) and homepage_image_for(self.instance))):
            if "cover" not in self.errors:
                self.add_error("cover", "Choose an image before selecting a homepage slideshow position.")
            # Keep model validation from adding a second, less useful error.
            # This invalid form never saves the temporary instance value.
            self.instance.show_on_homepage = False
        return cleaned


class ProgramForm(ProgramContentForm):
    class Meta:
        model = Program
        fields = ["title", "summary", "body", "cover", "homepage_position"]
        widgets = {"body": RichTextWidget()}


class ResearchProjectForm(ProgramContentForm):
    class Meta:
        model = ResearchProject
        fields = ["program", "title", "summary", "body", "cover", "homepage_position"]
        widgets = {"program": forms.HiddenInput(), "body": RichTextWidget()}

    def __init__(self, *args, programs=None, **kwargs):
        super().__init__(*args, **kwargs)
        permitted = programs if programs is not None else Program.objects.none()
        # The programme is already established by the route or existing record;
        # a hidden field still receives normal queryset validation on submission.
        self.fields["program"].queryset = permitted.filter(pk=self.instance.program_id)


class PlantForm(forms.ModelForm):
    class Meta:
        model = Plant
        # Local names have their own language/name row editor. URLs and access
        # controls belong to the application rather than the plant entry form.
        fields = ["project", *[name for name in PLANT_TEXT_FIELDS if name not in {"slug", "local_names", "safety_notes"}]]
        widgets = {"project": forms.HiddenInput(), "description": RichTextWidget(), "documented_uses": RichTextWidget(), "cultivation": RichTextWidget(), "preparation": RichTextWidget()}

    def __init__(self, *args, projects=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._original_slug = self.instance.slug
        permitted = projects if projects is not None else ResearchProject.objects.none()
        self.fields["project"].queryset = permitted.filter(kind=ResearchProject.PLANT_REPOSITORY, pk=self.instance.project_id)
        self.fields["common_name"].label = "Common name"
        self.fields["botanical_name"].label = "Botanical name"
        self.fields["order"].label = "Display order"
        self.fields["order"].help_text = "Optional. Lower numbers appear first in the repository."
        # A blank optional ordering field uses the current/default order.
        self.fields["order"].required = False

    def ensure_slug(self):
        """Generate a stable project-scoped URL; caller locks the project on save.

        clean() supplies a provisional value for model validation. Calling again
        inside the view transaction resolves a concurrent new plant with the same
        name. Existing links are never renamed, including an older pending URL.
        """
        if self._original_slug:
            self.instance.slug = self._original_slug
            return self._original_slug
        cleaned = getattr(self, "cleaned_data", {})
        name = cleaned.get("common_name") or self.instance.common_name
        project = cleaned.get("project") or self.instance.project
        max_length = Plant._meta.get_field("slug").max_length
        base = slugify(name)[:max_length] or "plant"
        candidate, suffix = base, 2
        existing = Plant.objects.filter(project=project).exclude(pk=self.instance.pk)
        while existing.filter(slug=candidate).exists():
            tail = f"-{suffix}"
            candidate = base[:max_length - len(tail)] + tail
            suffix += 1
        self.instance.slug = candidate
        return candidate

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("order") is None:
            cleaned["order"] = self.instance.order or 0
        if cleaned.get("common_name") and cleaned.get("project"):
            self.ensure_slug()
        return cleaned


class PlantImageForm(forms.ModelForm):
    # The source limit is 10 MB; conversion runs before model validation applies
    # the normal storage-file limit to the smaller WebP.
    image = forms.ImageField(required=False)

    class Meta:
        model = PlantImage
        fields = ["image", "image_path", *IMAGE_META_FIELDS]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # The standard file widget links directly to storage. These photos use
        # the permission-aware preview displayed by the plant edit template.
        self.fields["image"].widget = forms.FileInput(attrs={"accept": "image/*"})
        if self.instance.pk and self.instance.image:
            self.fields["image"].help_text = "Choose a file to replace the photograph, or use Delete below to remove this image."

    def clean_image(self):
        image = self.cleaned_data.get("image")
        if not image or getattr(image, "_committed", False):
            return image
        return prepare_plant_image(image)

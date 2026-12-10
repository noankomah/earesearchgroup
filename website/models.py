from datetime import timedelta
from django.conf import settings
from django.contrib.contenttypes.fields import GenericRelation
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from .validators import validate_link, validate_image_size, validate_choices

IMAGE_VALIDATORS = [validate_image_size]

class RequestLimit(models.Model):
    key = models.CharField(max_length=64, unique=True)
    count = models.PositiveIntegerField(default=0)
    expires_at = models.DateTimeField(db_index=True)

class AssignedContent(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="%(class)s_items", help_text="This person may edit this item when given its model permission.")
    editor_group = models.ForeignKey("auth.Group", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="%(class)s_items", help_text="Members may edit this item when given its model permission.")
    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        abstract = True

class ContentBlock(AssignedContent):
    key = models.SlugField(max_length=160, unique=True)
    page = models.CharField(max_length=80, db_index=True)
    label = models.CharField(max_length=240)
    kind = models.CharField(max_length=12, choices=[("text", "Text"), ("link", "Link"), ("image", "Image")], default="text")
    value = models.TextField(blank=True)
    image = models.ImageField(upload_to="content/%Y/%m/", blank=True, validators=IMAGE_VALIDATORS)
    class Meta:
        ordering = ["page", "key"]
    def __str__(self):
        return f"{self.page}: {self.label}"
    def clean(self):
        if self.kind in {"link", "image"}:
            validate_link(self.value)

class HeroSlide(AssignedContent):
    CATEGORY_CHOICES = [("photo", "Photograph or custom slide"), ("opportunities", "All opportunities"), ("programs", "All programs"), ("events", "All events")]
    title = models.CharField(max_length=160, help_text="Internal label and accessible image description")
    image = models.ImageField(upload_to="hero/%Y/%m/", blank=True, validators=IMAGE_VALIDATORS)
    image_path = models.CharField(max_length=500, blank=True, validators=[validate_link], help_text="Existing image path or URL; upload takes priority")
    position = models.CharField(max_length=80, default="center center", help_text="CSS background-position, e.g. center 45%")
    order = models.PositiveIntegerField(default=0)
    original_position = models.PositiveSmallIntegerField(null=True, blank=True, unique=True, editable=False,
        choices=[(number, str(number)) for number in range(1, 10)],
        help_text="The fixed position of this original slideshow image.")
    homepage_placements = GenericRelation("website.HomepagePlacement")
    is_active = models.BooleanField(default=True)
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES, default="photo",
        help_text="Category flyers appear once, while matching published content is available.")
    link = models.CharField(max_length=500, blank=True, validators=[validate_link],
        help_text="Optional destination for a custom slide. Category flyers use their listing automatically.")
    is_flyer = models.BooleanField(default=False,
        help_text="Show the complete image without cropping. Category flyers always use this display.")
    class Meta:
        ordering = ["order", "pk"]
        constraints = [models.CheckConstraint(condition=models.Q(original_position__isnull=True) |
            models.Q(original_position__gte=1, original_position__lte=9), name="homepage_original_position_range")]
    def clean(self):
        if self.original_position is not None and self.category != "photo":
            raise ValidationError("An original slideshow image must remain a photograph or custom slide.")
        if not self.image and not self.image_path:
            raise ValidationError("Upload an image or provide its path.")
    def __str__(self):
        return self.title

class TeamMember(AssignedContent):
    name = models.CharField(max_length=180)
    role = models.CharField(max_length=180)
    section = models.CharField(max_length=16, choices=[("board", "Governing board"), ("team", "Executive team"), ("advisory", "Advisory board")])
    photo = models.ImageField(upload_to="people/%Y/%m/", blank=True, validators=IMAGE_VALIDATORS)
    photo_path = models.CharField(max_length=500, blank=True, validators=[validate_link])
    photo_id = models.SlugField(blank=True, help_text="Existing CSS hook, normally leave unchanged")
    biography = models.TextField(blank=True)
    profile_link = models.CharField(max_length=500, blank=True, validators=[validate_link])
    order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    class Meta:
        ordering = ["order", "pk"]
    def __str__(self):
        return self.name

class NavigationLink(models.Model):
    location = models.CharField(max_length=12, choices=[("header", "Header"), ("footer", "Footer quick links"), ("social", "Social links")])
    label = models.CharField(max_length=120)
    url = models.CharField(max_length=500, blank=True, validators=[validate_link])
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.CASCADE, related_name="children")
    route = models.SlugField(blank=True, help_text="Existing section anchor, if applicable")
    order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    is_disabled = models.BooleanField(default=False)
    new_tab = models.BooleanField(default=False)
    class Meta:
        ordering = ["order", "pk"]
    def clean(self):
        if self.parent_id and (self.parent_id == self.pk or self.parent.parent_id or self.parent.location != self.location):
            raise ValidationError("Choose a top-level parent in the same menu.")
    def __str__(self):
        return f"{self.location}: {self.label}"

class PublishedContent(AssignedContent):
    title = models.CharField(max_length=240)
    slug = models.SlugField(max_length=260, unique=True)
    summary = models.TextField(blank=True)
    is_featured = models.BooleanField(default=False)
    is_published = models.BooleanField(default=False)
    show_on_homepage = models.BooleanField(default=False, verbose_name="Show separately in homepage slideshow",
        help_text="Replace the original image at the chosen position while this record is published and available.")
    homepage_placements = GenericRelation("website.HomepagePlacement")
    homepage_image = models.ImageField(upload_to="homepage/%Y/%m/", blank=True, validators=IMAGE_VALIDATORS,
        verbose_name="Homepage flyer")
    homepage_image_path = models.CharField(max_length=500, blank=True, validators=[validate_link],
        verbose_name="Existing homepage flyer path or URL", help_text="An upload takes priority. Otherwise the existing cover/event image is used.")
    created_at = models.DateTimeField(auto_now_add=True)
    legacy_id = models.PositiveBigIntegerField(null=True, blank=True, unique=True, editable=False)
    class Meta:
        abstract = True
        ordering = ["-is_featured", "-created_at"]
    def __str__(self):
        return self.title
    def clean(self):
        super().clean()
        if self.show_on_homepage and not any(getattr(self, field, None) for field in
                ("homepage_image", "homepage_image_path", "cover", "cover_path", "cover_image", "image")):
            from .program_models import Program
            from .program_flyers import program_image_for
            if not isinstance(self, Program) or not program_image_for(self):
                raise ValidationError("Upload a homepage flyer or choose an existing image before showing this item on the homepage.")

class Publication(PublishedContent):
    publication_type = models.CharField(max_length=20, choices=[(v, v) for v in ["Blog", "Newsletter", "Report"]])
    full_content = models.TextField(blank=True, help_text="Formatted HTML: paragraphs, headings, lists, emphasis and links")
    author = models.CharField(max_length=180, blank=True)
    publication_date = models.DateField(null=True, blank=True)
    cover = models.ImageField(upload_to="publications/%Y/%m/", blank=True, validators=IMAGE_VALIDATORS)
    cover_image = models.CharField(max_length=500, blank=True, validators=[validate_link])
    document_link = models.CharField(max_length=500, blank=True, validators=[validate_link])
    class Meta(PublishedContent.Meta):
        permissions = [("publish_publication", "Can publish publications")]

class PublicationImage(models.Model):
    publication = models.ForeignKey(Publication, on_delete=models.CASCADE, related_name="images")
    image = models.ImageField(upload_to="publications/gallery/%Y/%m/", blank=True, validators=IMAGE_VALIDATORS)
    image_path = models.CharField(max_length=500, blank=True, validators=[validate_link])
    order = models.PositiveIntegerField(default=0)
    class Meta:
        ordering = ["order", "pk"]
    def clean(self):
        if not self.image and not self.image_path:
            raise ValidationError("Upload an image or provide its path.")
    def __str__(self):
        return f"{self.publication}: image {self.order + 1}"

class Opportunity(PublishedContent):
    category = models.CharField(max_length=40, choices=[(v, v) for v in ["Scholarship", "Fellowship", "Internship", "Grant", "Conference", "Training", "Job", "Research Opportunity", "Other"]])
    full_description = models.TextField(blank=True)
    deadline = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=[(v, v) for v in ["Open", "Closing Soon", "Closed"]], default="Open")
    country = models.CharField(max_length=180, blank=True)
    host_organization = models.CharField(max_length=240, blank=True)
    application_link = models.CharField(max_length=500, blank=True, validators=[validate_link])
    is_latest = models.BooleanField(default=False, help_text="Show a Latest badge on this opportunity.")
    class Meta(PublishedContent.Meta):
        verbose_name_plural = "Opportunities"
        permissions = [("publish_opportunity", "Can publish opportunities")]

    @property
    def badges(self):
        badges = []
        today = timezone.localdate()

        if self.is_latest:
            badges.append({"label": "Latest", "kind": "latest"})
        elif self.created_at and timezone.now() - self.created_at <= timedelta(days=14):
            badges.append({"label": "New", "kind": "new"})

        if self.deadline:
            days_left = (self.deadline - today).days
            if days_left < 0 or self.status == "Closed":
                badges.append({"label": "Closed", "kind": "closed"})
            elif days_left <= 7 or self.status == "Closing Soon":
                badges.append({"label": "Closing soon", "kind": "closing"})
        elif self.status == "Closed":
            badges.append({"label": "Closed", "kind": "closed"})
        elif self.status == "Closing Soon":
            badges.append({"label": "Closing soon", "kind": "closing"})

        if self.is_featured:
            badges.append({"label": "Featured", "kind": "featured"})

        return badges

class FounderStory(models.Model):
    founder_name = models.CharField(max_length=180)
    role_title = models.CharField(max_length=180, blank=True)
    photo = models.ImageField(upload_to="founder/%Y/%m/", blank=True, validators=IMAGE_VALIDATORS)
    photo_url = models.CharField(max_length=500, blank=True, validators=[validate_link])
    is_published = models.BooleanField(default=False)
    def __str__(self):
        return self.founder_name

class StorySection(models.Model):
    story = models.ForeignKey(FounderStory, on_delete=models.CASCADE, related_name="sections")
    heading = models.CharField(max_length=240, blank=True)
    body = models.TextField(blank=True)
    order = models.PositiveIntegerField(default=0)
    class Meta:
        ordering = ["order", "pk"]
    def __str__(self):
        return self.heading or "Story section"

class Event(PublishedContent):
    body = models.TextField(blank=True)
    starts_at = models.DateTimeField(null=True, blank=True)
    location = models.CharField(max_length=240, blank=True)
    image = models.ImageField(upload_to="events/%Y/%m/", blank=True, validators=IMAGE_VALIDATORS)
    registration_link = models.CharField(max_length=500, blank=True, validators=[validate_link])
    class Meta(PublishedContent.Meta):
        permissions = [("publish_event", "Can publish events")]

class ContactMessage(models.Model):
    full_name = models.CharField(max_length=180)
    email = models.EmailField()
    subject = models.CharField(max_length=240, blank=True)
    message = models.TextField()
    is_read = models.BooleanField(default=False)
    is_archived = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    legacy_id = models.PositiveBigIntegerField(null=True, blank=True, unique=True, editable=False)
    class Meta:
        ordering = ["-created_at"]
    def __str__(self):
        return f"{self.full_name}: {self.email}"

class NewsletterSubscriber(models.Model):
    email = models.EmailField(unique=True)
    subscribed_at = models.DateTimeField(auto_now_add=True)
    def __str__(self):
        return self.email

class Survey(models.Model):
    slug = models.SlugField(unique=True, default="mentorship")
    title = models.CharField(max_length=240)
    subtitle = models.CharField(max_length=240, blank=True)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    def __str__(self):
        return self.title

class SurveyQuestion(models.Model):
    survey = models.ForeignKey(Survey, on_delete=models.CASCADE, related_name="questions")
    key = models.SlugField(max_length=32)
    number = models.PositiveIntegerField()
    title = models.CharField(max_length=600)
    help = models.TextField(blank=True)
    type = models.CharField(max_length=12, choices=[(v, v) for v in ["radio", "checkbox", "text", "textarea", "scale"]])
    required = models.BooleanField(default=False)
    options = models.JSONField(default=list, blank=True, validators=[validate_choices])
    other = models.BooleanField(default=False)
    other_label = models.CharField(max_length=120, default="Other (please specify)")
    other_maxlength = models.PositiveIntegerField(default=300)
    maxlength = models.PositiveIntegerField(default=2000)
    min = models.IntegerField(default=1)
    max = models.IntegerField(default=10)
    min_label = models.CharField(max_length=120, blank=True)
    max_label = models.CharField(max_length=120, blank=True)
    class Meta:
        ordering = ["number", "pk"]
        constraints = [models.UniqueConstraint(fields=["survey", "key"], name="unique_survey_key")]
    def clean(self):
        if self.max < self.min or self.max - self.min > 100:
            raise ValidationError("Scale must have between 1 and 101 values.")
        if self.type in {"radio", "checkbox"} and not self.options:
            raise ValidationError("Choice questions need options.")
    def __str__(self):
        return f"{self.number}. {self.title}"

class SurveyResponse(models.Model):
    survey = models.ForeignKey(Survey, on_delete=models.PROTECT, related_name="responses")
    answers = models.JSONField(default=dict)
    question_snapshot = models.JSONField(default=list, help_text="Question wording at submission time")
    submitted_at = models.DateTimeField(auto_now_add=True)
    legacy_id = models.PositiveBigIntegerField(null=True, blank=True, unique=True, editable=False)
    class Meta:
        ordering = ["-submitted_at"]
    def __str__(self):
        return f"Response {self.pk} — {self.submitted_at:%Y-%m-%d}"


# Keep the feature implementations separate while exposing one Django model registry.
from .donation_models import DonationSettings, Donation, DonationWebhookEvent
from .program_models import Program, ResearchProject, Plant, PlantImage, PlantRevision
from .workspace_models import ProgramWorkspaceAccess
from .homepage_models import HomepagePlacement, HomepageSlideshowState

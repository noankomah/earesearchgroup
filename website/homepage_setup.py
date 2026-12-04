"""Apply the requested homepage defaults once, preserving subsequent edits."""
from django.db import transaction

from .models import ContentBlock, HeroSlide, HomepagePlacement


INITIAL_CONTENT_MARKER = "system-initial-content-seeded"
HOMEPAGE_MARKER = "system-homepage-highlights-v1"
ORIGINAL_FOOTER_LOGO = "assets/images/earg-logo.png"
ROUND_FOOTER_LOGO = "assets/images/ea-logo-round-footer.png"
HOMEPAGE_SLOTS_MARKER = "system-homepage-slots-v1"
REPLACEABLE_POSITIONS = (3, 5, 6, 7, 8)
ORIGINAL_SLIDES = (
    ("assets/images/hero_images/ea-logo-green.jpg", "center 45%"),
    ("assets/images/hero_images/image1.jpg", "center 45%"),
    ("assets/images/hero_images/image2.jpg", "center 20%"),
    ("assets/images/hero_images/stake-holders6.jpg", "center center"),
    ("assets/images/hero_images/image3.jpg", "center 20%"),
    ("assets/images/hero_images/stake-holders2.jpg", "center center"),
    ("assets/images/hero_images/stake-holders3.jpg", "center 30%"),
    ("assets/images/hero_images/stake-holders5.jpg", "center 28%"),
    ("assets/images/hero_images/stake-holders4.jpg", "center 30%"),
)
GENERAL_FLYERS = (
    ("opportunities", "Scholarships and opportunities", "opportunities.svg", 50),
    ("programs", "Programs", "programs.svg", 51),
    ("events", "Events", "events.svg", 52),
)


def static_path_variants(path):
    """Match only known local paths, never another site's similarly named image."""
    return (path, f"/{path}", f"static/{path}", f"/static/{path}")


@transaction.atomic
def setup_homepage_defaults():
    """Return whether defaults were applied; seed_site owns initial site creation."""
    if not ContentBlock.objects.filter(key=INITIAL_CONTENT_MARKER).exists():
        return False
    _, first_setup = ContentBlock.objects.get_or_create(key=HOMEPAGE_MARKER, defaults={
        "page": "system", "label": "Homepage highlights configured", "value": "1",
    })
    if not first_setup:
        return False

    footer = ContentBlock.objects.filter(key="footer-image-001", image="",
        value__in=static_path_variants(ROUND_FOOTER_LOGO)).first()
    if footer:
        changes = {"value": ORIGINAL_FOOTER_LOGO}
        if footer.label in static_path_variants(ROUND_FOOTER_LOGO):
            changes["label"] = ORIGINAL_FOOTER_LOGO
        ContentBlock.objects.filter(pk=footer.pk).update(**changes)

    for category, title, filename, order in GENERAL_FLYERS:
        # Respect an existing category flyer, including an intentionally disabled one.
        if not HeroSlide.objects.filter(category=category).exists():
            HeroSlide.objects.create(category=category, title=title,
                image_path=f"assets/images/homepage/{filename}", order=order,
                is_flyer=True, is_active=True)
    return True


@transaction.atomic
def setup_homepage_slots():
    """Give the nine original slides fixed positions and migrate selected flyers once.

    The photos remain available as fallbacks. A placement replaces one permitted
    position; selecting more content never appends extra slides.
    """
    from django.contrib.contenttypes.models import ContentType
    from .models import Event, Opportunity, Program, Publication, ResearchProject

    if not ContentBlock.objects.filter(key=INITIAL_CONTENT_MARKER).exists():
        return False
    _, first_setup = ContentBlock.objects.get_or_create(key=HOMEPAGE_SLOTS_MARKER, defaults={
        "page": "system", "label": "Fixed homepage slideshow positions configured", "value": "1",
    })
    if not first_setup:
        return False

    photos = HeroSlide.objects.filter(category="photo")
    for number, (path, position) in enumerate(ORIGINAL_SLIDES, 1):
        original = photos.filter(original_position=number).first()
        if not original:
            candidates = photos.filter(original_position__isnull=True)
            original = candidates.filter(image_path__in=static_path_variants(path)).order_by("pk").first()
            if not original:
                original = candidates.filter(title=f"Homepage slide {number}", order=number - 1).order_by("pk").first()
            if original:
                photos.filter(pk=original.pk).update(original_position=number)
            else:
                original = HeroSlide.objects.create(title=f"Homepage slide {number}", image_path=path,
                    position=position, order=number - 1, original_position=number, is_active=True)
        # Undo only migration 0007's known photograph removals, preserving uploads
        # and any unrelated custom images or intentional disabled records.
        if (number in REPLACEABLE_POSITIONS and not original.image
                and original.image_path in static_path_variants(path)):
            photos.filter(pk=original.pk).update(is_active=True)

    occupied = set(HomepagePlacement.objects.values_list("position", flat=True))
    placed = set(HomepagePlacement.objects.values_list("content_type_id", "object_id"))

    def place(item, preferred=None):
        content_type = ContentType.objects.get_for_model(item, for_concrete_model=False)
        identity = (content_type.pk, item.pk)
        if identity in placed:
            return
        free = [number for number in REPLACEABLE_POSITIONS if number not in occupied]
        if not free:
            return
        number = preferred if preferred in free else free[0]
        HomepagePlacement.objects.create(position=number, content_type=content_type, object_id=item.pk)
        occupied.add(number)
        placed.add(identity)

    selected = []
    for model in (Opportunity, Program, ResearchProject, Publication, Event):
        selected.extend(model.objects.filter(show_on_homepage=True))
    selected.sort(key=lambda item: (-item.created_at.timestamp(), item._meta.model_name, -item.pk))
    for item in selected:
        place(item)
    for category, preferred in (("opportunities", 3), ("programs", 5), ("events", 6)):
        flyer = HeroSlide.objects.filter(category=category, is_active=True).order_by("order", "pk").first()
        if flyer:
            place(flyer, preferred)
    return True

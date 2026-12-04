"""Restore nine fixed fallback slides and place legacy selections without appending."""
from django.db import migrations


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


def static_path_variants(path):
    return (path, f"/{path}", f"static/{path}", f"/static/{path}")


def configure_homepage_slots(apps, schema_editor):
    # Frozen historical models and paths keep this upgrade independent of later code.
    alias = schema_editor.connection.alias
    ContentBlock = apps.get_model("website", "ContentBlock")
    HeroSlide = apps.get_model("website", "HeroSlide")
    HomepagePlacement = apps.get_model("website", "HomepagePlacement")
    ContentType = apps.get_model("contenttypes", "ContentType")
    Opportunity = apps.get_model("website", "Opportunity")
    Program = apps.get_model("website", "Program")
    ResearchProject = apps.get_model("website", "ResearchProject")
    Publication = apps.get_model("website", "Publication")
    Event = apps.get_model("website", "Event")
    blocks = ContentBlock.objects.using(alias)
    slides = HeroSlide.objects.using(alias)
    placements = HomepagePlacement.objects.using(alias)
    content_types = ContentType.objects.using(alias)
    if not blocks.filter(key="system-initial-content-seeded").exists():
        return
    _, first_setup = blocks.get_or_create(key="system-homepage-slots-v1", defaults={
        "page": "system", "label": "Fixed homepage slideshow positions configured", "value": "1",
    })
    if not first_setup:
        return

    photos = slides.filter(category="photo")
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
                original = slides.create(title=f"Homepage slide {number}", image_path=path,
                    position=position, order=number - 1, original_position=number, is_active=True)
        # Undo only migration 0007's known photograph removals, preserving uploads
        # and any unrelated custom images or intentional disabled records.
        if (number in REPLACEABLE_POSITIONS and not original.image
                and original.image_path in static_path_variants(path)):
            photos.filter(pk=original.pk).update(is_active=True)

    occupied = set(placements.values_list("position", flat=True))
    placed = set(placements.values_list("content_type_id", "object_id"))

    def place(item, preferred=None):
        content_type, _ = content_types.get_or_create(app_label="website", model=item._meta.model_name)
        identity = (content_type.pk, item.pk)
        if identity in placed:
            return
        free = [number for number in REPLACEABLE_POSITIONS if number not in occupied]
        if not free:
            return
        number = preferred if preferred in free else free[0]
        placements.create(position=number, content_type=content_type, object_id=item.pk)
        occupied.add(number)
        placed.add(identity)

    selected = []
    for model in (Opportunity, Program, ResearchProject, Publication, Event):
        selected.extend(model.objects.using(alias).filter(show_on_homepage=True))
    selected.sort(key=lambda item: (-item.created_at.timestamp(), item._meta.model_name, -item.pk))
    for item in selected:
        place(item)
    for category, preferred in (("opportunities", 3), ("programs", 5), ("events", 6)):
        flyer = slides.filter(category=category, is_active=True).order_by("order", "pk").first()
        if flyer:
            place(flyer, preferred)


class Migration(migrations.Migration):
    dependencies = [("website", "0008_homepage_slots")]
    operations = [migrations.RunPython(configure_homepage_slots, migrations.RunPython.noop)]

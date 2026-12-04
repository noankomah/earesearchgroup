"""One-time homepage presentation defaults for sites that already contain content."""
from django.db import migrations


def configure_homepage(apps, schema_editor):
    # Keep this data migration independent of future application code and model methods.
    ContentBlock = apps.get_model("website", "ContentBlock")
    HeroSlide = apps.get_model("website", "HeroSlide")
    alias = schema_editor.connection.alias
    blocks = ContentBlock.objects.using(alias)
    slides = HeroSlide.objects.using(alias)
    if not blocks.filter(key="system-initial-content-seeded").exists():
        return
    _, first_setup = blocks.get_or_create(key="system-homepage-highlights-v1", defaults={
        "page": "system", "label": "Homepage highlights configured", "value": "1",
    })
    if not first_setup:
        return

    def variants(path):
        return (path, f"/{path}", f"static/{path}", f"/static/{path}")

    retired_paths = []
    for path in (
        "assets/images/hero_images/image2.jpg",
        "assets/images/hero_images/image3.jpg",
        "assets/images/hero_images/stake-holders2.jpg",
        "assets/images/hero_images/stake-holders3.jpg",
        "assets/images/hero_images/stake-holders5.jpg",
    ):
        retired_paths.extend(variants(path))
    slides.filter(image="", image_path__in=retired_paths).update(is_active=False)

    original_logo = "assets/images/earg-logo.png"
    round_logo_paths = variants("assets/images/ea-logo-round-footer.png")
    footer = blocks.filter(key="footer-image-001", image="", value__in=round_logo_paths).first()
    if footer:
        changes = {"value": original_logo}
        if footer.label in round_logo_paths:
            changes["label"] = original_logo
        blocks.filter(pk=footer.pk).update(**changes)

    for category, title, filename, order in (
        ("opportunities", "Scholarships and opportunities", "opportunities.svg", 50),
        ("programs", "Programs", "programs.svg", 51),
        ("events", "Events", "events.svg", 52),
    ):
        if not slides.filter(category=category).exists():
            slides.create(category=category, title=title,
                image_path=f"assets/images/homepage/{filename}", order=order,
                is_flyer=True, is_active=True)


class Migration(migrations.Migration):
    dependencies = [("website", "0006_homepage_highlights")]
    operations = [migrations.RunPython(configure_homepage, migrations.RunPython.noop)]

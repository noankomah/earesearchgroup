"""Public homepage slides with bounded replacements and an editable display order."""
from datetime import datetime, time
from urllib.parse import urlencode, urlsplit

from django.db.models import Q
from django.utils import timezone

from . import models
from .content import image_url, public_url
from .seo import stable_internal_link
from .program_visibility import available_programs


CATEGORY_DESTINATIONS = {
    "opportunities": "/publications.php#scholarship-opportunities",
    "programs": "/programs.php",
    "events": "/events.php",
}
REPLACEABLE_POSITIONS = frozenset({3, 5, 6, 7, 8})


def _safe_image(file=None, path=""):
    """Resolve uploaded and existing images through the normal content helpers."""
    value = public_url(image_url(file, path))
    return value if urlsplit(value).scheme in {"", "http", "https"} else ""


def _slide(src, title, *, slot, url="", position="center center", flyer=False):
    return {
        "src": src,
        "position": position,
        "alt": title,
        "title": title,
        "url": stable_internal_link(public_url(url)),
        "is_flyer": flyer,
        "fit": "contain" if flyer else "cover",
        "slot": slot,
    }


def homepage_image_for(item):
    """Return a selected flyer or the record's existing public cover, if any."""
    if isinstance(item, models.Program):
        from .program_flyers import program_image_for
        return program_image_for(item)
    if isinstance(item, models.ResearchProject):
        # Programs use one image for their page and their homepage promotion.
        # Retain older flyer-only records until an editor uploads a cover.
        return _safe_image(item.cover, item.cover_path) or _safe_image(item.homepage_image, item.homepage_image_path)
    selected = _safe_image(item.homepage_image, item.homepage_image_path)
    if selected:
        return selected
    if isinstance(item, models.Publication):
        return _safe_image(item.cover, item.cover_image)
    if isinstance(item, models.Event):
        return _safe_image(item.image)
    return ""


def _promotion_destination(item):
    if isinstance(item, models.Opportunity):
        return "/opportunity.php?" + urlencode({"slug": item.slug})
    if isinstance(item, models.Publication):
        return "/publication.php?" + urlencode({"slug": item.slug})
    if isinstance(item, models.Event):
        return f"/events.php#event-{item.pk}"
    return item.get_absolute_url()


def build_homepage_slides():
    """Return at most nine slides in the team's chosen display order.

    Each promotion keeps its original photograph as a fallback. Moving a slide
    moves that pair together, and unavailable promotions restore their original
    photograph at the pair's current display position. A selection flag alone
    never adds slides.
    """
    from .homepage_positions import slideshow_order

    today = timezone.localdate()
    day_start = timezone.make_aware(datetime.combine(today, time.min))
    opportunities = models.Opportunity.objects.filter(is_published=True).exclude(
        status="Closed"
    ).filter(Q(deadline__isnull=True) | Q(deadline__gte=today))
    programs = available_programs()
    events = models.Event.objects.filter(is_published=True).filter(
        Q(starts_at__isnull=True) | Q(starts_at__gte=day_start)
    )
    eligible_content = {
        models.Opportunity: opportunities,
        models.Program: programs,
        models.Event: events,
        models.ResearchProject: models.ResearchProject.objects.filter(
            is_published=True, program__is_published=True
        ),
        models.Publication: models.Publication.objects.filter(is_published=True),
    }
    category_content = {
        "opportunities": opportunities,
        "programs": programs,
        "events": events,
    }
    originals = {
        saved.original_position: saved
        for saved in models.HeroSlide.objects.filter(
            is_active=True, category="photo", original_position__range=(1, 9)
        )
    }
    replacements = {
        saved.position: saved.content_object
        for saved in models.HomepagePlacement.objects.filter(
            position__in=REPLACEABLE_POSITIONS
        ).select_related("content_type")
    }

    def replacement_slide(item, slot):
        if isinstance(item, models.HeroSlide):
            if not item.is_active:
                return None
            if item.category != "photo":
                queryset = category_content.get(item.category)
                if queryset is None or not queryset.exists():
                    return None
            src = _safe_image(item.image, item.image_path)
            if src:
                return _slide(src, item.title, slot=slot,
                              url=CATEGORY_DESTINATIONS.get(item.category, item.link),
                              position=item.position, flyer=item.category != "photo" or item.is_flyer)
        else:
            queryset = eligible_content.get(type(item))
            if (queryset is None or not item.show_on_homepage
                    or not queryset.filter(pk=item.pk).exists()):
                return None
            src = homepage_image_for(item)
            if src:
                return _slide(src, item.title, slot=slot,
                              url=_promotion_destination(item), flyer=True)
        return None

    anchor_slides = {}
    included_categories = set()
    for slot in range(1, 10):
        replacement = replacements.get(slot) if slot in REPLACEABLE_POSITIONS else None
        slide = replacement_slide(replacement, slot) if replacement is not None else None
        if slide is not None and isinstance(replacement, models.HeroSlide) and replacement.category != "photo":
            if replacement.category in included_categories:
                slide = None
            else:
                included_categories.add(replacement.category)
        if slide is None:
            original = originals.get(slot)
            if original is None:
                continue
            src = _safe_image(original.image, original.image_path)
            if not src:
                continue
            slide = _slide(src, original.title, slot=slot, url=original.link,
                           position=original.position, flyer=original.is_flyer)
        anchor_slides[slot] = slide

    slides = []
    for display_position, anchor in enumerate(slideshow_order(), start=1):
        slide = anchor_slides.get(anchor)
        if slide is not None:
            slide["slot"] = display_position
            slides.append(slide)
    return slides

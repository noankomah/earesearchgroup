import re
from html import unescape

from django import template
from django.templatetags.static import static
from django.utils.html import strip_tags
from website.content import public_url, rich_text, image_url
from website.program_flyers import program_image_for
from website.plant_languages import OTHER_LANGUAGE, parse_local_names
register = template.Library()

@register.simple_tag(takes_context=True)
def editable(context, key):
    return context.get("content", {}).get(key, "")

register.filter("public_url", public_url)
register.filter("rich_text", rich_text)
register.filter("program_image", program_image_for)

@register.simple_tag
def picture(file, fallback=""):
    return image_url(file, fallback)


@register.simple_tag(takes_context=True)
def impact_stats(context):
    """Only recorded, positive impact counts belong on the public homepage."""
    content = context.get("content", {})
    items = []
    for key, label in (
        ("index-counter-partners", "Partners"),
        ("index-counter-grants-won", "Grants won"),
        ("index-counter-fellows", "Fellows"),
        ("index-counter-mentorships", "Mentorships"),
        ("index-counter-trainings", "Trainings"),
    ):
        value = str(content.get(key, "") or "").strip()
        try:
            target = int(value.replace(",", "").removesuffix("+").strip())
        except ValueError:
            continue
        if target > 0:
            items.append({"label": label, "value": f"{target:,}+", "target": target})
    return items


@register.filter
def logo_url(value):
    """Refresh the cropped legacy logo while preserving custom logo URLs."""
    if value == static("assets/images/earg-logo-transparent.png"):
        return f"{value}?v=2"
    return value


@register.filter
def local_name_labels(value):
    """Display language/name rows without losing custom labels or legacy names."""
    return [
        {
            "language": (row["custom_language"] or "Local name")
            if row["language"] == OTHER_LANGUAGE else row["language"],
            "name": row["name"],
        }
        for row in parse_local_names(value)
    ]


@register.filter
def plain_text(value):
    """Readable summary text; ordinary strings remain escaped by the template."""
    separated = re.sub(
        r"</(?:address|article|aside|blockquote|div|dl|dt|dd|fieldset|figcaption|figure|footer|form|h[1-6]|header|li|main|nav|ol|p|pre|section|table|tbody|td|th|thead|tr|ul)\s*>|<br\b[^>]*>",
        " ", str(value or ""), flags=re.IGNORECASE,
    )
    return " ".join(unescape(strip_tags(separated)).split())

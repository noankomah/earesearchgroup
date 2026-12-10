from django import template
from django.templatetags.static import static
from website.content import public_url, rich_text, image_url
from website.program_flyers import program_image_for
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

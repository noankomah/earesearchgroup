from urllib.parse import urlsplit
from .models import ContentBlock, NavigationLink, DonationSettings
from .content import image_url, public_url
from .seo import canonical_path, stable_internal_link
from .program_visibility import available_programs

def site_content(request):
    if request.path.startswith("/admin/"):
        return {}
    blocks = {}
    for block in ContentBlock.objects.all():
        blocks[block.key] = image_url(block.image, block.value) if block.kind == "image" else (stable_internal_link(public_url(block.value)) if block.kind == "link" else block.value)
    links = list(NavigationLink.objects.filter(is_active=True))
    available_slugs = set(available_programs().values_list("slug", flat=True))
    current_host = request.get_host().lower()
    def program_target(link):
        parsed = urlsplit(link.public_url)
        if parsed.netloc and parsed.netloc.lower() != current_host:
            return None
        parts = parsed.path.strip("/").split("/")
        if len(parts) == 2 and parts[0] == "programs":
            return parts[1]
        if parsed.path.rstrip("/") in {"/programs", "/programs.php"}:
            return ""
        return None
    for link in links:
        link.public_url = stable_internal_link(public_url(link.url)) or "#"
    targets = {link.pk: program_target(link) for link in links}
    original_children = {link.pk: [child for child in links if child.parent_id == link.pk] for link in links}
    links = [link for link in links if targets[link.pk] is None
             or (targets[link.pk] == "" and available_slugs)
             or targets[link.pk] in available_slugs]
    # A blank-url Programs parent should disappear with its last available
    # child, while other editable menus and external links remain independent.
    links = [link for link in links if not (
        original_children[link.pk]
        and all(targets[child.pk] is not None for child in original_children[link.pk])
        and not any(child.parent_id == link.pk for child in links)
        and link.public_url == "#"
    )]
    for link in links:
        link.items = [child for child in links if child.parent_id == link.pk]
    path = canonical_path(request)
    donation_settings = DonationSettings.objects.filter(pk=1).first()
    donations_enabled = bool(donation_settings and donation_settings.is_available())
    return {"canonical_url": request.build_absolute_uri(path) if path else None, "content": blocks, "header_links": [x for x in links if x.location == "header" and not x.parent_id],
            "footer_links": [x for x in links if x.location == "footer" and not x.parent_id],
            "social_links": [x for x in links if x.location == "social" and not x.parent_id],
            "donations_enabled": donations_enabled,
            "donate_button_label": blocks.get("donate-button-label", "Donate") or "Donate"}

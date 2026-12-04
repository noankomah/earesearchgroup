"""General program artwork, used until a team member supplies an image."""
from urllib.parse import urlsplit

from .content import image_url, public_url


DEFAULT_PROGRAM_FLYERS = {
    "mentorship-and-fellowship": "assets/images/homepage/program-mentorship-and-fellowship.svg",
    "research-capacity": "assets/images/homepage/program-research-capacity.svg",
    "community-research": "assets/images/homepage/program-community-research.svg",
    "consultancy-and-partnerships": "assets/images/homepage/program-consultancy-and-partnerships.svg",
}


def _image(file=None, path=""):
    try:
        value = public_url(image_url(file, path))
    except (OSError, ValueError):
        return ""
    return value if urlsplit(value).scheme in {"", "http", "https"} else ""


def program_image_for(program):
    """Use an uploaded image first, otherwise the program's general template.

    Specific projects intentionally do not use these general program images.
    Legacy homepage-only images remain usable until a new image is uploaded.
    """
    image = _image(program.cover, program.cover_path) or _image(
        program.homepage_image, program.homepage_image_path
    )
    if image:
        return image
    path = DEFAULT_PROGRAM_FLYERS.get(program.slug, "assets/images/homepage/programs.svg")
    return public_url(path)

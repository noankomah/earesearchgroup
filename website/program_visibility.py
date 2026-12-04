"""Public program listings require published work; the editing space stays open."""
from .program_models import Program, ResearchProject


def available_programs():
    """A published project makes its published parent program available.

    A repository is itself a project and counts before plants are added. The
    subquery avoids duplicate cards when a program contains several projects.
    """
    return Program.objects.filter(
        is_published=True,
        pk__in=ResearchProject.objects.filter(is_published=True).values("program_id"),
    )

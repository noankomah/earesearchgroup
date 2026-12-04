"""Initial programme descriptions from the existing site; no invented plant data."""
from .program_models import Program, ResearchProject

PROGRAM_DEFAULTS = [
    ("mentorship-and-fellowship", "Mentorship and Fellowship", "Structured support for final-year students, graduates and emerging researchers interested in academic and research careers."),
    ("research-capacity", "Research Capacity", "Research methods, data collection and analysis, scientific writing, research ethics and academic professionalism."),
    ("community-research", "Community Research", "Research and community engagement in public health, medicinal plants, biodiversity conservation and environmental sustainability."),
    ("consultancy-and-partnerships", "Consultancy and Partnerships", "Research, evaluation and advisory services supporting evidence-based decisions, scholarships and programmes."),
]


def seed_programs():
    programs = []
    for order, (slug, title, summary) in enumerate(PROGRAM_DEFAULTS):
        program, _ = Program.objects.get_or_create(slug=slug, defaults={"title": title, "summary": summary, "body": f"<p>{summary}</p>", "order": order, "is_published": True})
        programs.append(program)
    community = next(program for program in programs if program.slug == "community-research")
    ResearchProject.objects.get_or_create(slug="medicinal-plant-repository", defaults={
        "program": community, "title": "Medicinal Plant Repository", "kind": ResearchProject.PLANT_REPOSITORY,
        "summary": "A developing reference collection for documented information about medicinal plants.",
        "body": "<p>This repository is being developed to organise plant names, photographs, documented uses and references. Plant records are added and reviewed by the research team. The collection can be searched as records become available.</p>",
        "is_published": True,
    })
    return programs

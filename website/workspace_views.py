"""Small, permission-scoped entry points for the team workspace."""
import re
from html import unescape
from urllib.parse import urlencode

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.html import strip_tags
from django.views.decorators.http import require_GET

from .access import assigned_to
from .homepage_views import annotate_homepage_controls
from .models import ContentBlock, HeroSlide, TeamMember
from .search import matching_items
from .workspace_access import program_workspace_home, restricted_program_access


SECTION_DETAILS = {
    "publications": ("Publications", "Write and manage blogs, reports and newsletters."),
    "opportunities": ("Opportunities", "Manage scholarships, fellowships and other opportunities."),
    "events": ("Events", "Manage upcoming events and registrations."),
    "home": ("Home", "Manage the homepage slideshow and its images."),
    "content": ("Page content", "Edit the text, images and links on each page."),
    "people": ("Team profiles", "Edit assigned team and board profiles."),
}
PAGE_LABELS = {
    "index": "Home page", "about": "About us", "programs": "Programs page",
    "publications": "Publications page", "publication": "Publication details",
    "opportunity": "Opportunity details", "events": "Events page",
    "footer": "Footer", "header": "Header", "shared": "Shared content",
    "contact": "Contact us", "survey": "Survey page", "founder-story": "Founder's story",
}


def _types():
    # views retains the shared form/permission configuration used by its edit view.
    from .views import TEAM_TYPES
    return TEAM_TYPES


def _can_read(user, model):
    return user.is_authenticated and user.is_active and (
        user.has_perm(f"website.view_{model._meta.model_name}")
        or user.has_perm(f"website.change_{model._meta.model_name}"))


def _can_edit(user, model):
    return user.is_authenticated and user.is_active and user.has_perm(
        f"website.change_{model._meta.model_name}")


def _has_program_access(user):
    from .program_models import Program, ResearchProject, Plant
    from .program_views import can_read, has_access
    return any(can_read(user, model) or has_access(user, model, "add")
               for model in (Program, ResearchProject, Plant))


def _query(request):
    return " ".join(request.GET.get("q", "").split())[:200]


def _panel(section, count=None):
    title, description = SECTION_DETAILS[section]
    return {"key": section, "title": title, "description": description,
            "url": reverse("team-section", args=[section]), "count": count}


def _panels(user):
    from .program_views import workspace_programs
    panels = []
    if _has_program_access(user):
        panels.append({"key": "programs", "title": "Programs",
            "description": "Open your programs, research projects and collections.",
            "url": reverse("team-programs"), "count": workspace_programs(user).count()})
    for kind in ("publications", "opportunities", "events"):
        model, _, allow_create = _types()[kind]
        if _can_read(user, model) or (allow_create and user.has_perm(f"website.add_{model._meta.model_name}")):
            count = assigned_to(user, model).count() if _can_read(user, model) else 0
            panels.append(_panel(kind, count))
    if _can_read(user, HeroSlide):
        panels.append(_panel("home"))
    if _can_read(user, ContentBlock) or _can_read(user, TeamMember):
        panels.append(_panel("content"))
    return panels


def _prepare_items(user, items, kind):
    model = _types()[kind][0]
    items = annotate_homepage_controls(user, items, kind)
    editable = _can_edit(user, model)
    for item in items:
        item.workspace_title = item.label if kind == "content" else str(item)
        item.workspace_edit_url = reverse("team-edit", args=[kind, item.pk]) if editable else ""
        item.workspace_open_url = ""
        item.workspace_open_label = ""
        if getattr(item, "is_published", False):
            if kind == "publications":
                item.workspace_open_url = reverse("publication-detail", args=[item.slug])
                item.workspace_open_label = "Open publication"
            elif kind == "opportunities":
                item.workspace_open_url = reverse("opportunity-detail", args=[item.slug])
                item.workspace_open_label = "Open opportunity"
            elif kind == "events":
                item.workspace_open_url = reverse("events") + f"#event-{item.pk}"
                item.workspace_open_label = "Open event"
    return items


def _program_matches(items, query, fields):
    pattern = re.compile(r"(?<!\w)" + re.escape(query) + r"(?!\w)", re.IGNORECASE)
    result = []
    for item in items:
        for field in fields:
            text = " ".join(unescape(strip_tags(str(getattr(item, field, "") or ""))).split())
            match = pattern.search(text)
            if match:
                start, end = max(0, match.start() - 60), min(len(text), match.end() + 100)
                item.search_excerpt = ("…" if start else "") + text[start:end] + ("…" if end < len(text) else "")
                result.append(item)
                break
    return result


def _program_search_sections(user, query):
    from .program_models import Program, ResearchProject, Plant
    from .program_views import workspace_programs, workspace_projects, scoped_plants, editable_projects, has_access
    configs = [
        ("programs", "Programs", Program, workspace_programs(user), ("title", "summary", "body", "slug")),
        ("projects", "Research projects", ResearchProject, workspace_projects(user), ("title", "summary", "body", "slug")),
        ("plants", "Plant records", Plant, scoped_plants(user),
         ("common_name", "botanical_name", "local_names", "family", "description", "documented_uses", "habitat", "references")),
    ]
    sections = []
    for kind, title, model, records, fields in configs:
        items = _program_matches(records, query, fields)
        if not items:
            continue
        editable_ids = set(assigned_to(user, model).values_list("pk", flat=True)) if has_access(user, model, "change") else set()
        if kind == "projects":
            editable_ids = set(editable_projects(user).values_list("pk", flat=True))
        for item in items:
            item.workspace_title = str(item)
            item.workspace_edit_url = ""
            item.workspace_open_label = ""
            if kind == "programs":
                item.workspace_open_url = reverse("team-projects", args=[item.pk])
                item.workspace_open_label = "Open program"
                if item.pk in editable_ids:
                    item.workspace_edit_url = reverse("team-program-edit", args=[item.pk])
            elif kind == "projects":
                item.workspace_open_url = reverse("team-project-preview", args=[item.pk])
                item.workspace_open_label = "Preview project"
                if item.pk in editable_ids:
                    item.workspace_edit_url = reverse("team-project-edit", args=[item.pk])
            else:
                item.workspace_open_url = reverse("team-plant-preview", args=[item.pk])
                item.workspace_open_label = "Preview plant"
                if has_access(user, model, "change"):
                    item.workspace_edit_url = reverse("team-plant-edit", args=[item.pk])
        if kind != "plants":
            items = annotate_homepage_controls(user, items, kind)
        sections.append({"kind": kind, "label": title, "items": items, "can_add": False})
    return sections


@login_required
@require_GET
def team_dashboard(request):
    if restricted_program_access(request.user) is not None:
        return redirect(program_workspace_home(request.user))
    query = _query(request)
    sections = []
    if query:
        for kind, (model, _, allow_create) in _types().items():
            if not _can_read(request.user, model):
                continue
            items = assigned_to(request.user, model)
            if kind == "content":
                items = items.exclude(page="system")
            items = matching_items(items, kind, query)
            if items:
                sections.append({"kind": kind, "label": "Home" if kind == "hero" else
                    ("Page content" if kind == "content" else str(model._meta.verbose_name_plural).title()),
                    "items": _prepare_items(request.user, items, kind), "can_add": False})
        sections.extend(_program_search_sections(request.user, query))
    return render(request, "team/dashboard.html", {
        "panels": _panels(request.user) if not query else [], "sections": sections,
        "query": query, "result_count": sum(len(section["items"]) for section in sections),
        "has_program_access": _has_program_access(request.user),
    })


@login_required
@require_GET
def team_section(request, section):
    if restricted_program_access(request.user) is not None:
        raise PermissionDenied
    if section not in SECTION_DETAILS:
        raise Http404
    if section == "content":
        return _page_content(request)
    kind = {"home": "hero"}.get(section, section)
    model, _, allow_create = _types()[kind]
    can_add = allow_create and request.user.has_perm(f"website.add_{model._meta.model_name}")
    if not _can_read(request.user, model) and not can_add:
        raise PermissionDenied
    items = assigned_to(request.user, model) if _can_read(request.user, model) else model.objects.none()
    query = _query(request)
    if query:
        items = matching_items(items, kind, query)
    page = Paginator(items, 24).get_page(request.GET.get("page"))
    page.object_list = _prepare_items(request.user, page.object_list, kind)
    title, description = SECTION_DETAILS[section]
    return render(request, "team/section.html", {
        "title": title, "description": description, "section": section, "kind": kind,
        "items": page, "query": query, "can_add": can_add,
    })


def _page_content(request):
    can_content = _can_read(request.user, ContentBlock)
    can_people = _can_read(request.user, TeamMember)
    if not (can_content or can_people):
        raise PermissionDenied
    records = assigned_to(request.user, ContentBlock).exclude(page="system") if can_content else ContentBlock.objects.none()
    page_key = request.GET.get("content_page", "")
    query = _query(request)
    if page_key:
        records = records.filter(page=page_key)
        if not records.exists():
            raise Http404
        if query:
            records = matching_items(records, "content", query)
        page = Paginator(records, 24).get_page(request.GET.get("page"))
        page.object_list = _prepare_items(request.user, page.object_list, "content")
        return render(request, "team/section.html", {
            "title": PAGE_LABELS.get(page_key, page_key.replace("-", " ").title()),
            "description": "Edit the assigned text, links and images for this page.",
            "section": "content", "kind": "content", "items": page, "query": query,
            "content_page": page_key, "can_add": False,
        })
    pages = []
    for row in records.values("page").annotate(count=Count("pk")).order_by("page"):
        pages.append({"key": row["page"], "title": PAGE_LABELS.get(row["page"], row["page"].replace("-", " ").title()),
            "count": row["count"], "url": reverse("team-section", args=["content"]) + "?" + urlencode({"content_page": row["page"]})})
    return render(request, "team/page_content.html", {"pages": pages, "can_people": can_people})

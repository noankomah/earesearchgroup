import copy
import mimetypes
from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Prefetch, Q
from django.forms import inlineformset_factory
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST
from django.utils.cache import patch_vary_headers
from .access import assigned_to, can_publish
from .workspace_access import program_action_allowed, restricted_program_access
from .homepage_positions import HomepagePositionError, lock_slideshow_state
from .content import public_url
from .program_forms import ProgramForm, ResearchProjectForm, PlantForm, PlantImageForm, PLANT_TEXT_FIELDS, IMAGE_META_FIELDS, MAX_PLANT_IMAGES
from .program_models import Program, ResearchProject, Plant, PlantImage, PlantRevision
from .plant_languages import LocalNameFormSet, parse_local_names, serialize_local_names
from .plant_images import prepare_plant_image
from .program_visibility import available_programs


def has_access(user, model, action="view"):
    student_action = program_action_allowed(user, model, action)
    if student_action is not None:
        return student_action
    return user.is_authenticated and user.is_active and (user.is_superuser or user.has_perm(f"website.{action}_{model._meta.model_name}"))


def can_read(user, model):
    return has_access(user, model) or has_access(user, model, "change")


def assigned_projects(user):
    if not user.is_authenticated or not user.is_active:
        return ResearchProject.objects.none()
    return ResearchProject.objects.filter(Q(pk__in=assigned_to(user, ResearchProject).values("pk")) | Q(program_id__in=assigned_to(user, Program).values("pk"))).distinct()


def editable_projects(user):
    return assigned_projects(user) if has_access(user, ResearchProject, "change") else ResearchProject.objects.none()


def scoped_plants(user):
    if not can_read(user, Plant):
        return Plant.objects.none()
    return Plant.objects.filter(Q(pk__in=assigned_to(user, Plant).values("pk")) | Q(project_id__in=assigned_projects(user).values("pk"))).select_related("project__program").distinct()


def workspace_projects(user):
    ids = ResearchProject.objects.none().values("pk")
    if can_read(user, ResearchProject) or can_read(user, Plant) or has_access(user, Plant, "add"):
        ids = assigned_projects(user).values("pk")
    plant_ids = scoped_plants(user).values("project_id")
    return ResearchProject.objects.filter(Q(pk__in=ids) | Q(pk__in=plant_ids)).select_related("program").distinct()


def workspace_programs(user):
    """Programs visible through a program, project or plant assignment."""
    direct = assigned_to(user, Program).values("pk") if can_read(user, Program) else Program.objects.none().values("pk")
    return Program.objects.filter(Q(pk__in=direct) | Q(pk__in=workspace_projects(user).values("program_id"))).distinct()


def public_plants():
    return Plant.objects.filter(is_published=True, project__is_published=True, project__program__is_published=True, project__kind=ResearchProject.PLANT_REPOSITORY).select_related("project__program")


def add_access_fields(form, user):
    if user.is_superuser and restricted_program_access(user) is None:
        form.fields["owner"] = forms.ModelChoiceField(get_user_model().objects.filter(is_active=True), required=False, initial=form.instance.owner_id, help_text="The assigned team member may edit this record when their account has its editing permission.")
        form.fields["editor_group"] = forms.ModelChoiceField(Group.objects.all(), required=False, initial=form.instance.editor_group_id, help_text="Members of this group may edit this record with the relevant permission.")


def assign_access(obj, data, user):
    if user.is_superuser and restricted_program_access(user) is None:
        obj.owner = data.get("owner")
        obj.editor_group = data.get("editor_group")


def save_program_content(obj, form, user):
    if restricted_program_access(user) is not None and not obj._state.adding:
        # A publisher may have changed hidden promotion fields since this form
        # was opened. A student save only writes fields the student can edit.
        model_fields = {field.name for field in obj._meta.concrete_fields}
        editable_fields = set(form.fields) & model_fields
        obj.save(update_fields=editable_fields | {"is_published", "updated_at"})
    else:
        obj.save()


@require_GET
def program_index(request):
    programs = available_programs()
    return render(request, "programs/index.html", {"programs": programs, "noindex": not programs.exists()})


@require_GET
def program_detail(request, slug):
    program = get_object_or_404(Program, slug=slug, is_published=True)
    return render(request, "programs/detail.html", {"program": program, "projects": program.research_projects.filter(is_published=True), "preview": False})


def project_context(project, request, plants=None, preview=False):
    plants = public_plants().filter(project=project) if plants is None else plants
    query = " ".join(request.GET.get("q", "").split())[:150]
    if query:
        plants = plants.filter(Q(common_name__icontains=query) | Q(botanical_name__icontains=query) | Q(local_names__icontains=query) | Q(family__icontains=query))
    # One gallery query for the visible page; pending photos never enter a
    # public popup. Private saved-record views use the same staged record as
    # the editor, including pending photo removals and replacements.
    photos = PlantImage.objects.all() if preview else PlantImage.objects.filter(revision__isnull=True)
    plants = plants.prefetch_related(Prefetch("images", queryset=photos, to_attr="repository_images"))
    if preview:
        plants = plants.select_related("pending_revision")
    page = Paginator(plants, 24).get_page(request.GET.get("page"))
    records = []
    for plant in page.object_list:
        revision = getattr(plant, "pending_revision", None) if preview else None
        record = staged_plant(plant, revision) if preview else plant
        removed_ids = set(revision.data.get("_delete_image_ids", [])) if revision else set()
        record.repository_image = next((photo for photo in plant.repository_images if photo.pk not in removed_ids), None)
        records.append(record)
    page.object_list = records
    return {"project": project, "program": project.program, "query": query, "plants": page, "preview": preview}


@require_GET
def research_project_detail(request, program_slug, slug):
    project = get_object_or_404(ResearchProject.objects.select_related("program"), program__slug=program_slug, slug=slug, is_published=True, program__is_published=True)
    return render(request, "programs/project.html", project_context(project, request))


@require_GET
def plant_detail(request, program_slug, project_slug, slug):
    plant = get_object_or_404(public_plants(), slug=slug, project__slug=project_slug, project__program__slug=program_slug)
    return render(request, "programs/plant_detail.html", {"plant": plant, "project": plant.project, "program": plant.project.program, "images": plant.images.filter(revision__isnull=True), "preview": False})


@require_GET
def plant_image(request, pk):
    image = get_object_or_404(PlantImage.objects.select_related("plant__project__program", "revision"), pk=pk)
    plant = image.plant
    is_public = image.revision_id is None and public_plants().filter(pk=plant.pk).exists()
    if not is_public and not scoped_plants(request.user).filter(pk=plant.pk).exists():
        raise Http404
    if image.image:
        try:
            response = FileResponse(image.image.open("rb"), content_type=mimetypes.guess_type(image.image.name)[0] or "application/octet-stream")
        except (OSError, ValueError):
            raise Http404
    else:
        target = public_url(image.image_path)
        if not target:
            raise Http404
        response = redirect(target)
    response["Cache-Control"] = "public, max-age=60" if is_public else "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Security-Policy"] = "default-src 'none'; sandbox"
    patch_vary_headers(response, ["Cookie"])
    return response


@login_required
@require_GET
def team_programs(request):
    query = " ".join(request.GET.get("q", "").split())[:150]
    programs = workspace_programs(request.user)
    if query:
        programs = programs.filter(Q(title__icontains=query) | Q(summary__icontains=query) | Q(body__icontains=query))
    return render(request, "team/program_index.html", {"programs": programs, "query": query, "can_add": has_access(request.user, Program, "add")})


@login_required
def team_program_edit(request, pk=None):
    action = "change" if pk else "add"
    if not has_access(request.user, Program, action):
        raise PermissionDenied
    program = get_object_or_404(assigned_to(request.user, Program), pk=pk) if pk else Program(owner=request.user)
    form = ProgramForm(request.POST or None, request.FILES or None, instance=program)
    if restricted_program_access(request.user) is not None:
        for field in ("show_on_homepage", "homepage_position", "homepage_image", "homepage_image_path"):
            form.fields.pop(field, None)
    add_access_fields(form, request.user)
    publisher = can_publish(request.user, Program)
    if publisher:
        form.fields["is_published"] = forms.BooleanField(required=False, initial=program.is_published, label="Publish programme")
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                if "homepage_position" in form.fields:
                    lock_slideshow_state()
                program = form.save(commit=False)
                program.is_published = bool(form.cleaned_data.get("is_published")) if publisher else False
                assign_access(program, form.cleaned_data, request.user)
                save_program_content(program, form, request.user)
                form.save_homepage_position()
        except HomepagePositionError as error:
            form.add_error("homepage_position", error)
        else:
            messages.success(request, "Programme saved." if program.is_published else "Programme saved as a draft for publishing review.")
            return redirect("team-projects", program_pk=program.pk)
    return render(request, "team/program_edit.html", {"form": form, "program": program, "draft_only": not publisher})


@login_required
@require_GET
def team_projects(request, program_pk):
    program = get_object_or_404(workspace_programs(request.user), pk=program_pk)
    query = " ".join(request.GET.get("q", "").split())[:150]
    projects = workspace_projects(request.user).filter(program=program)
    if query:
        projects = projects.filter(Q(title__icontains=query) | Q(summary__icontains=query) | Q(body__icontains=query))
    can_add = has_access(request.user, ResearchProject, "add") and assigned_to(request.user, Program).filter(pk=program.pk).exists()
    can_edit_program = has_access(request.user, Program, "change") and assigned_to(request.user, Program).filter(pk=program.pk).exists()
    return render(request, "team/research_projects.html", {"program": program, "projects": projects, "query": query, "can_add": can_add, "can_edit_program": can_edit_program})


@login_required
def team_project_edit(request, pk=None, program_pk=None):
    action = "change" if pk else "add"
    if not has_access(request.user, ResearchProject, action):
        raise PermissionDenied
    if pk:
        project = get_object_or_404(editable_projects(request.user), pk=pk)
        programs = Program.objects.filter(Q(pk__in=assigned_to(request.user, Program).values("pk")) | Q(pk=project.program_id)).distinct()
    else:
        program = get_object_or_404(assigned_to(request.user, Program), pk=program_pk)
        project = ResearchProject(owner=request.user, program=program)
        programs = Program.objects.filter(pk=program.pk)
    form = ResearchProjectForm(request.POST or None, request.FILES or None, instance=project, programs=programs)
    if restricted_program_access(request.user) is not None:
        for field in ("show_on_homepage", "homepage_position", "homepage_image", "homepage_image_path"):
            form.fields.pop(field, None)
    add_access_fields(form, request.user)
    publisher = can_publish(request.user, ResearchProject)
    if publisher:
        form.fields["is_published"] = forms.BooleanField(required=False, initial=project.is_published, label="Publish project")
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                if "homepage_position" in form.fields:
                    lock_slideshow_state()
                project = form.save(commit=False)
                project.is_published = bool(form.cleaned_data.get("is_published")) if publisher else False
                assign_access(project, form.cleaned_data, request.user)
                save_program_content(project, form, request.user)
                form.save_homepage_position()
        except HomepagePositionError as error:
            form.add_error("homepage_position", error)
        else:
            messages.success(request, "Research project saved." if project.is_published else "Research project saved as a draft for publishing review.")
            return redirect("team-project-home", pk=project.pk)
    return render(request, "team/research_project_edit.html", {"form": form, "project": project, "draft_only": not publisher})


@login_required
@require_GET
def team_program_preview(request, pk):
    program = get_object_or_404(workspace_programs(request.user), pk=pk)
    response = render(request, "programs/detail.html", {"program": program, "projects": workspace_projects(request.user).filter(program=program), "preview": True, "preview_base": "team/research_preview_base.html"})
    response["Cache-Control"] = "private, no-store"
    return response


@login_required
@require_GET
def team_project_preview(request, pk):
    project = get_object_or_404(workspace_projects(request.user), pk=pk)
    context = project_context(project, request, scoped_plants(request.user).filter(project=project), preview=True)
    context["preview_base"] = "team/research_preview_base.html"
    response = render(request, "programs/project.html", context)
    response["Cache-Control"] = "private, no-store"
    return response


@login_required
@require_GET
def team_project_home(request, pk):
    project = get_object_or_404(workspace_projects(request.user), pk=pk)
    if project.kind == ResearchProject.PLANT_REPOSITORY:
        return team_plants(request, project_pk=project.pk)
    return render(request, "team/project_workspace.html", {
        "project": project, "program": project.program,
        "can_edit_project": editable_projects(request.user).filter(pk=project.pk).exists(),
    })


@login_required
@require_GET
def team_plants(request, project_pk):
    project = get_object_or_404(workspace_projects(request.user), pk=project_pk, kind=ResearchProject.PLANT_REPOSITORY)
    plants = scoped_plants(request.user).filter(project=project).select_related("pending_revision")
    pending_count = plants.filter(Q(pending_revision__isnull=False) | Q(is_published=False)).count()
    query = " ".join(request.GET.get("q", "").split())[:150]
    if query:
        plants = plants.filter(Q(common_name__icontains=query) | Q(botanical_name__icontains=query) | Q(local_names__icontains=query) | Q(pending_revision__data__common_name__icontains=query) | Q(pending_revision__data__botanical_name__icontains=query) | Q(pending_revision__data__local_names__icontains=query))
    return render(request, "team/plant_index.html", {
        "project": project, "program": project.program,
        "plants": Paginator(plants, 30).get_page(request.GET.get("page")), "query": query,
        "can_add": has_access(request.user, Plant, "add") and assigned_projects(request.user).filter(pk=project.pk).exists(),
        "can_edit": has_access(request.user, Plant, "change"),
        "can_edit_project": editable_projects(request.user).filter(pk=project.pk).exists(),
        "can_publish_all": can_publish(request.user, Plant) and has_access(request.user, Plant, "change"),
        "pending_count": pending_count,
    })


@login_required
@require_POST
def team_project_publish_all(request, project_pk):
    if not can_publish(request.user, Plant) or not has_access(request.user, Plant, "change"):
        raise PermissionDenied
    project = get_object_or_404(workspace_projects(request.user), pk=project_pk, kind=ResearchProject.PLANT_REPOSITORY)
    try:
        with transaction.atomic():
            # Plant edits use the same lock order so an upload cannot race a batch.
            ResearchProject.objects.select_for_update().get(pk=project.pk)
            plant_ids = scoped_plants(request.user).filter(project=project).values("pk")
            plants = list(Plant.objects.filter(pk__in=plant_ids).select_for_update().order_by("pk"))
            count = 0
            for plant in plants:
                revision = PlantRevision.objects.select_for_update().filter(plant=plant).first()
                if revision:
                    approve_revision(plant, revision, True)
                    count += 1
                elif not plant.is_published:
                    validate_plant_gallery(plant, None)
                    plant.is_published = True
                    plant.full_clean()
                    plant.save(update_fields=["is_published", "updated_at"])
                    count += 1
    except ValidationError:
        messages.error(request, "Nothing was published. One of the saved records needs attention; check its details and try again. All drafts and existing public records have been kept.")
    else:
        messages.success(request, f"{count} plant record{'s' if count != 1 else ''} published." if count else "All saved plant records are already published.")
        if not project.is_published or not project.program.is_published:
            messages.info(request, "The records will appear publicly when this project and its programme are published.")
    return redirect("team-project-home", pk=project.pk)


def pending_gallery(plant, revision):
    gallery = plant.images.filter(Q(revision__isnull=True) | Q(revision=revision)) if revision else plant.images.filter(revision__isnull=True)
    return gallery.exclude(pk__in=revision.data.get("_delete_image_ids", [])) if revision else gallery


def validate_plant_gallery(plant, revision, image_forms=None, upload_count=0):
    """Validate the resulting gallery while the caller holds the plant lock.

    Count every current and staged photo, including those omitted from a stale
    or forged formset. Replacements keep a slot; explicit removals release one.
    No existing photo is ever removed just to satisfy the limit.
    """
    image_ids = set(pending_gallery(plant, revision).values_list("pk", flat=True)) if plant and plant.pk else set()
    total = len(image_ids) + upload_count
    seen_ids = set()
    if image_forms is not None:
        for image_form in image_forms.forms:
            cleaned = image_form.cleaned_data
            if not cleaned:
                continue
            image = image_form.instance
            if image.pk:
                if image.pk in seen_ids:
                    raise ValidationError("Each existing plant photo must appear only once. Reload this page before saving again.")
                seen_ids.add(image.pk)
                if image.pk not in image_ids:
                    raise ValidationError("The plant photos have changed. Reload this page before saving again.")
                if cleaned.get("DELETE"):
                    total -= 1
            elif not cleaned.get("DELETE") and any(cleaned.get(field) for field in ("image", "image_path")):
                total += 1
    if total > MAX_PLANT_IMAGES:
        raise ValidationError(f"A plant can have up to {MAX_PLANT_IMAGES} images. Remove an existing image before adding another.")


def staged_plant(plant, revision):
    result = copy.copy(plant)
    if revision:
        for field in PLANT_TEXT_FIELDS:
            if field in revision.data:
                setattr(result, field, revision.data[field])
    return result


def approve_revision(plant, revision, publish=True):
    """Apply text and gallery together. Caller holds a transaction/row lock."""
    validate_plant_gallery(plant, revision)
    for field in PLANT_TEXT_FIELDS:
        if field in revision.data:
            setattr(plant, field, revision.data[field])
    for field in ("owner_id", "editor_group_id"):
        if "_" + field in revision.data:
            setattr(plant, field, revision.data["_" + field])
    plant.is_published = publish
    plant.full_clean()
    plant.save()
    plant.images.filter(revision__isnull=True, pk__in=revision.data.get("_delete_image_ids", [])).delete()
    for pk, changes in revision.data.get("_image_updates", {}).items():
        safe_changes = {key: value for key, value in changes.items() if key in IMAGE_META_FIELDS}
        plant.images.filter(pk=pk, revision__isnull=True).update(**safe_changes)
    revision.images.update(revision=None)
    revision.delete()


@login_required
def team_plant_edit(request, pk=None, project_pk=None):
    action = "change" if pk else "add"
    if not has_access(request.user, Plant, action):
        raise PermissionDenied
    if pk:
        plant = get_object_or_404(scoped_plants(request.user), pk=pk)
        project = plant.project
        revision = PlantRevision.objects.filter(plant=plant).first()
    else:
        project = get_object_or_404(assigned_projects(request.user), pk=project_pk, kind=ResearchProject.PLANT_REPOSITORY)
        plant, revision = Plant(owner=request.user, project=project), None
    projects = ResearchProject.objects.filter(pk=project.pk)
    initial = {field: revision.data[field] for field in PLANT_TEXT_FIELDS if revision and field in revision.data}
    # Existing public links stay stable, including when an older draft proposed
    # a link change. Local names have their own language/name formset.
    initial.pop("slug", None)
    form = PlantForm(request.POST or None, request.FILES or None, instance=plant, initial=initial, projects=projects)
    local_text = initial.get("local_names", plant.local_names)
    has_local_rows = request.method == "POST" and "localnames-TOTAL_FORMS" in request.POST
    local_names = LocalNameFormSet(request.POST if has_local_rows else None, initial=parse_local_names(local_text), prefix="localnames")
    # Bound both the simple uploader and compatible legacy formset uploads
    # before Pillow decodes any file. An invalid batch never reaches storage.
    upload_errors = []
    incoming_files = [upload for _, uploads in request.FILES.lists() for upload in uploads]
    if len(incoming_files) > MAX_PLANT_IMAGES:
        upload_errors.append(f"A plant can have up to {MAX_PLANT_IMAGES} images. Add no more than {MAX_PLANT_IMAGES} new images at a time.")
    elif sum(upload.size for upload in incoming_files) > 25 * 1024 * 1024:
        upload_errors.append("Keep the new images under 25 MB in total per save.")
    ImageFormSet = inlineformset_factory(Plant, PlantImage, form=PlantImageForm, extra=1, can_delete=True)
    images = ImageFormSet(request.POST or None, None if upload_errors else request.FILES or None, instance=plant, queryset=pending_gallery(plant, revision) if plant.pk else PlantImage.objects.none(), prefix="images")
    if request.method != "POST" and revision:
        for image_form in images.initial_forms:
            changes = revision.data.get("_image_updates", {}).get(str(image_form.instance.pk), {})
            image_form.initial.update(changes)
    if request.method == "POST":
        valid_form = form.is_valid()
        valid_images = images.is_valid() if not upload_errors else False
        valid_names = local_names.is_valid() if has_local_rows else True
        uploaded_images = request.FILES.getlist("plant_images")
        prepared_images = []
        if not upload_errors:
            # Validate the whole batch before saving a plant, revision or file.
            for upload in uploaded_images:
                try:
                    prepared_images.append(prepare_plant_image(upload))
                except ValidationError as error:
                    upload_errors.extend(f"{upload.name}: {message}" for message in error.messages)
        if valid_form and valid_images and valid_names and not upload_errors:
            names_text = serialize_local_names(local_names) if has_local_rows else request.POST.get("local_names", local_text)
            try:
                with transaction.atomic():
                    ResearchProject.objects.select_for_update().get(pk=project.pk)
                    locked = Plant.objects.select_for_update().get(pk=plant.pk) if plant.pk else None
                    current_revision = PlantRevision.objects.select_for_update().filter(plant=locked).first() if locked else None
                    # Recheck after obtaining the locks: another editor may have
                    # added a staged photo since this form was opened/validated.
                    validate_plant_gallery(locked, current_revision, images, len(prepared_images))
                    if locked is None:
                        form.ensure_slug()
                        plant = form.save(commit=False)
                        plant.local_names = names_text
                        plant.is_published = False
                        plant.save()
                        locked = Plant.objects.select_for_update().get(pk=plant.pk)
                    revision, _ = PlantRevision.objects.get_or_create(plant=locked)
                    # Fields removed from the team form retain their latest saved
                    # values, including safety notes in a historical revision.
                    data = {field: form.cleaned_data[field] if field in form.cleaned_data else revision.data.get(field, getattr(locked, field)) for field in PLANT_TEXT_FIELDS}
                    data["slug"] = locked.slug
                    data["local_names"] = names_text
                    data["_delete_image_ids"] = list(revision.data.get("_delete_image_ids", []))
                    data["_image_updates"] = dict(revision.data.get("_image_updates", {}))
                    revision.data, revision.submitted_by = data, request.user
                    revision.save()
                    images.instance = locked
                    changed_images = images.save(commit=False)
                    for deleted in images.deleted_objects:
                        if deleted.revision_id:
                            deleted.delete()
                        else:
                            data["_delete_image_ids"].append(deleted.pk)
                    for image in changed_images:
                        if image.pk and image.revision_id is None:
                            image_form = next(f for f in images.initial_forms if f.instance.pk == image.pk)
                            if "image" in image_form.changed_data or "image_path" in image_form.changed_data:
                                data["_delete_image_ids"].append(image.pk)
                                image = PlantImage(plant=locked, revision=revision, image=image.image, image_path=image.image_path, **{field: getattr(image, field) for field in IMAGE_META_FIELDS})
                                image.save()
                            else:
                                data["_image_updates"][str(image.pk)] = {field: getattr(image, field) for field in IMAGE_META_FIELDS}
                        else:
                            image.plant, image.revision = locked, revision
                            image.save()
                    next_order = max(locked.images.values_list("order", flat=True), default=-1) + 1
                    for offset, image in enumerate(prepared_images):
                        PlantImage.objects.create(plant=locked, revision=revision, image=image, order=next_order + offset)
                    revision.data = data
                    revision.save(update_fields=["data", "updated_at"])
            except ValidationError as error:
                upload_errors.extend(error.messages)
            else:
                messages.success(request, "Plant saved. Use Publish all in the repository when the saved records are ready." if can_publish(request.user, Plant) else "Plant saved for review. Your publisher can publish the saved records from the repository.")
                return redirect("team-plants", project_pk=project.pk)
    return render(request, "team/plant_edit.html", {"plant": plant, "project": project, "form": form, "images": images, "local_names": local_names, "pending": revision, "upload_errors": upload_errors, "max_plant_images": MAX_PLANT_IMAGES})


@login_required
@require_GET
def team_plant_preview(request, pk):
    plant = get_object_or_404(scoped_plants(request.user), pk=pk)
    revision = PlantRevision.objects.filter(plant=plant).first()
    images = list(pending_gallery(plant, revision))
    if revision:
        for image in images:
            for field, value in revision.data.get("_image_updates", {}).get(str(image.pk), {}).items():
                if field in IMAGE_META_FIELDS:
                    setattr(image, field, value)
    response = render(request, "programs/plant_detail.html", {"plant": staged_plant(plant, revision), "project": plant.project, "program": plant.project.program, "images": images, "preview": True, "preview_base": "team/research_preview_base.html"})
    response["Cache-Control"] = "private, no-store"
    return response


@login_required
@require_POST
def team_plant_review(request, pk):
    if not can_publish(request.user, Plant) or not has_access(request.user, Plant, "change"):
        raise PermissionDenied
    plant = get_object_or_404(scoped_plants(request.user), pk=pk)
    try:
        with transaction.atomic():
            ResearchProject.objects.select_for_update().get(pk=plant.project_id)
            locked = Plant.objects.select_for_update().get(pk=plant.pk)
            revision = get_object_or_404(PlantRevision, plant=locked)
            if request.POST.get("action") == "reject":
                revision.delete()
                messages.success(request, "Pending changes discarded. The existing record was kept.")
            elif request.POST.get("action") == "publish":
                approve_revision(locked, revision, True)
                messages.success(request, "Reviewed plant record published.")
            else:
                raise PermissionDenied
    except ValidationError:
        messages.error(request, "These changes could not be published. Review the plant fields for a conflicting link or other validation error; the current published record was kept.")
        return redirect("team-plant-edit", pk=plant.pk)
    return redirect("team-plants", project_pk=plant.project_id)

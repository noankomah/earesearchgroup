"""Administrator controls for accounts limited to selected programme workspaces."""

from django import forms
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.models import User
from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.forms.models import BaseInlineFormSet

from .workspace_models import ProgramWorkspaceAccess


class ProgramWorkspaceAccessForm(forms.ModelForm):
    class Meta:
        model = ProgramWorkspaceAccess
        fields = (
            "restricted_to_programs", "programs", "can_edit_programs",
            "can_edit_projects", "can_add_projects", "can_edit_plants", "can_add_plants",
        )
        labels = {
            "restricted_to_programs": "Limit this account to selected programs",
            "programs": "Allowed programs",
            "can_edit_programs": "Edit program details",
            "can_edit_projects": "Edit project details",
            "can_add_projects": "Add projects",
            "can_edit_plants": "Edit plant records",
            "can_add_plants": "Add plant records",
        }
        help_texts = {
            "restricted_to_programs": (
                "Use for student accounts. This replaces their normal team access, even if they "
                "belong to other groups. Keep Staff status and Superuser status unchecked. "
                "They sign in at /team/login/ and cannot publish changes."
            ),
            "programs": (
                "Only these programs and their projects and plant records appear in this account's "
                "workspace. Leave empty to withhold all content access until a program is assigned. "
                "No group membership or individual content ownership is required."
            ),
            "can_edit_programs": (
                "Enable only when needed. Saving a published program makes it a draft and hides "
                "the program and all its projects and plant pages from visitors until a reviewer republishes it."
            ),
            "can_edit_projects": (
                "Enable only when needed. Saving a published project makes it a draft and hides "
                "the project and its plant pages from visitors until a reviewer republishes it. "
                "Plant record editing alone does not require this permission."
            ),
            "can_add_projects": "Allow new draft projects within the selected programs.",
            "can_edit_plants": "Allow draft or pending changes to plant records within the selected programs.",
            "can_add_plants": "Allow new draft plant records within repositories in the selected programs.",
        }


class ProgramWorkspaceAccessFormSet(BaseInlineFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return
        # The parent User form has already updated this instance before inline validation.
        # Consult the saved profile too when inline management data omits its row.
        restricted = None
        for form in self.forms:
            if form.cleaned_data:
                restricted = form.cleaned_data.get("restricted_to_programs", False)
        if restricted is None and self.instance.pk:
            restricted = ProgramWorkspaceAccess.objects.filter(
                user_id=self.instance.pk, restricted_to_programs=True,
            ).exists()
        if restricted and (self.instance.is_staff or self.instance.is_superuser):
            raise ValidationError(
                "Student program accounts cannot have Staff status or Superuser status. "
                "Clear those account permissions, or remove the program restriction to use a normal account."
            )


class ProgramWorkspaceAccessInline(admin.StackedInline):
    model = ProgramWorkspaceAccess
    form = ProgramWorkspaceAccessForm
    formset = ProgramWorkspaceAccessFormSet
    verbose_name = "Student program access"
    verbose_name_plural = "Student program access"
    extra = 1
    max_num = 1
    can_delete = False
    filter_horizontal = ("programs",)
    fieldsets = (
        (None, {
            "fields": ("restricted_to_programs", "programs"),
            "description": (
                "Select the programs this student may work on, then choose the actions below. "
                "The restriction takes priority over normal group permissions. Turning it off restores "
                "the account's existing group and ownership based access."
            ),
        }),
        ("Allowed actions", {
            "fields": (
                "can_edit_programs", ("can_edit_projects", "can_add_projects"),
                ("can_edit_plants", "can_add_plants"),
            ),
            "description": (
                "All actions start switched off: assigned programs are read-only until you enable an action. "
                "Students can only use these actions in their assigned programs. Publishing stays with reviewers."
            ),
        }),
    )


class StudentProgramAccessFilter(admin.SimpleListFilter):
    title = "student program access"
    parameter_name = "student_program_access"

    def lookups(self, request, model_admin):
        return (("restricted", "Restricted to programs"), ("normal", "Normal team access"))

    def queryset(self, request, queryset):
        if self.value() == "restricted":
            return queryset.filter(program_workspace_access__restricted_to_programs=True)
        if self.value() == "normal":
            return queryset.exclude(program_workspace_access__restricted_to_programs=True)
        return queryset


class WorkspaceUserAdmin(UserAdmin):
    inlines = (ProgramWorkspaceAccessInline,)
    list_display = (*UserAdmin.list_display, "student_program_access")
    list_filter = (*UserAdmin.list_filter, StudentProgramAccessFilter)
    add_fieldsets = (
        *UserAdmin.add_fieldsets,
        ("Personal info", {"fields": ("first_name", "last_name", "email")}),
        ("Account permissions", {
            "fields": ("is_active", "is_staff", "is_superuser"),
            "description": "For student accounts, keep Active checked and Staff status and Superuser status unchecked.",
        }),
    )

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("program_workspace_access").prefetch_related(
            "program_workspace_access__programs",
        )

    @admin.display(description="Student program access")
    def student_program_access(self, obj):
        try:
            access = obj.program_workspace_access
        except ObjectDoesNotExist:
            return "Normal team access"
        if not access.restricted_to_programs:
            return "Normal team access"
        names = [program.title for program in access.programs.all()]
        return ", ".join(names) if names else "Restricted — awaiting program assignment"


def register_workspace_admin(site):
    """Replace the site's standard User registration without importing its AdminSite."""
    if site.is_registered(User):
        site.unregister(User)
    site.register(User, WorkspaceUserAdmin)

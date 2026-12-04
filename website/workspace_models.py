"""Administrator-managed access to a limited program workspace."""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


class ProgramWorkspaceAccess(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name="program_workspace_access")
    restricted_to_programs = models.BooleanField(default=False,
        verbose_name="Limit this account to selected programs",
        help_text="Use for students. This replaces all other team access with the selected programs and actions below.")
    programs = models.ManyToManyField("website.Program", blank=True,
        related_name="student_workspace_access", verbose_name="Allowed programs",
        help_text="Only these programs and their projects and plant records are available. No selection means no program access.")
    can_edit_programs = models.BooleanField(default=False, verbose_name="Edit program details",
        help_text="Program edits are saved as drafts for an administrator to review.")
    can_edit_projects = models.BooleanField(default=False, verbose_name="Edit research projects",
        help_text="Project edits are saved as drafts for an administrator to review.")
    can_add_projects = models.BooleanField(default=False, verbose_name="Add research projects")
    can_edit_plants = models.BooleanField(default=False, verbose_name="Edit plant records")
    can_add_plants = models.BooleanField(default=False, verbose_name="Add plant records",
        help_text="Plant changes require publishing review. Students cannot publish, delete programs or change access.")

    class Meta:
        verbose_name = "Student program access"
        verbose_name_plural = "Student program access"

    def clean(self):
        if self.restricted_to_programs and self.user_id and (self.user.is_staff or self.user.is_superuser):
            raise ValidationError("Student accounts must have staff status and superuser status switched off.")

    def __str__(self):
        return f"Program workspace: {self.user}"


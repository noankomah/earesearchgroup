from django.contrib.auth.models import Group, Permission, User
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import ContentBlock, Event, HeroSlide, Opportunity, Publication, TeamMember
from .program_models import Program, ResearchProject, Plant
from .workspace_models import ProgramWorkspaceAccess


@override_settings(SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False)
class WorkspaceSectionsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.editor = User.objects.create_user("workspace-editor")
        cls.other = User.objects.create_user("workspace-other")
        names = ("publication", "opportunity", "event", "heroslide", "contentblock", "teammember", "program", "researchproject", "plant")
        cls.editor.user_permissions.add(*Permission.objects.filter(
            content_type__app_label="website", codename__in=[f"change_{name}" for name in names]))
        cls.publication = Publication.objects.create(owner=cls.editor, title="An assigned publication", slug="assigned-publication", publication_type="Blog", is_published=True)
        cls.private_publication = Publication.objects.create(owner=cls.other, title="Private publication title", slug="private-publication", publication_type="Blog")
        cls.draft = Publication.objects.create(owner=cls.editor, title="Draft publication", slug="draft-publication", publication_type="Blog")
        cls.opportunity = Opportunity.objects.create(owner=cls.editor, title="An assigned scholarship", slug="assigned-scholarship", category="Scholarship", is_published=True)
        cls.event = Event.objects.create(owner=cls.editor, title="An assigned event", slug="assigned-event", is_published=True)
        cls.hero = HeroSlide.objects.create(owner=cls.editor, title="An assigned slideshow image", image_path="assets/images/hero_images/image1.jpg")
        cls.content = ContentBlock.objects.create(owner=cls.editor, key="workspace-about", page="about", label="About introduction", value="Support for research capacity.")
        ContentBlock.objects.create(owner=cls.editor, key="workspace-home", page="index", label="Home introduction", value="Welcome to our homepage.")
        ContentBlock.objects.create(owner=cls.other, key="workspace-private", page="private-page", label="Private page label", value="Secret research capacity.")
        ContentBlock.objects.create(owner=cls.editor, key="system-test-marker", page="system", label="Internal system marker", value="1")
        cls.person = TeamMember.objects.create(owner=cls.editor, name="An assigned colleague", role="Coordinator", section="team")
        cls.program = Program.objects.create(owner=cls.editor, title="Community research", slug="community-research", summary="Support for research capacity.")
        cls.project = ResearchProject.objects.create(owner=cls.editor, program=cls.program, title="Medicinal plants", slug="medicinal-plants", kind=ResearchProject.PLANT_REPOSITORY)
        cls.plant = Plant.objects.create(owner=cls.editor, project=cls.project, common_name="Test plant", botanical_name="Example botanical name", slug="test-plant")

    def setUp(self):
        self.client.force_login(self.editor)

    def section(self, name, **query):
        return self.client.get(reverse("team-section", args=[name]), query)

    def test_dashboard_has_categories_instead_of_unfiltered_records(self):
        response = self.client.get(reverse("team-dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual([panel["key"] for panel in response.context["panels"]],
            ["programs", "publications", "opportunities", "events", "home", "content"])
        self.assertEqual(response.context["sections"], [])
        for record in (self.publication, self.private_publication, self.hero, self.content, self.person, self.program):
            self.assertNotContains(response, str(record))
        self.assertContains(response, "Search my content")
        self.assertContains(response, reverse("team-programs"))

    def test_publication_section_is_scoped_and_has_real_open_and_edit_links(self):
        response = self.section("publications")
        self.assertContains(response, self.publication.title)
        self.assertContains(response, self.draft.title)
        self.assertNotContains(response, self.private_publication.title)
        self.assertContains(response, reverse("publication-detail", args=[self.publication.slug]))
        self.assertNotContains(response, reverse("publication-detail", args=[self.draft.slug]))
        self.assertContains(response, reverse("team-edit", args=["publications", self.publication.pk]))

    def test_opportunity_and_event_open_links_reach_the_published_content(self):
        self.assertContains(self.section("opportunities"), reverse("opportunity-detail", args=[self.opportunity.slug]))
        self.assertContains(self.section("events"), f'/events/#event-{self.event.pk}')

    def test_home_section_only_lists_accessible_slideshow_images(self):
        response = self.section("home")
        self.assertContains(response, self.hero.title)
        self.assertNotContains(response, self.content.label)
        self.assertNotContains(response, self.publication.title)
        self.assertContains(response, reverse("team-edit", args=["hero", self.hero.pk]))

    def test_page_content_first_groups_pages_then_lists_only_the_selected_page(self):
        response = self.section("content")
        self.assertEqual([page["key"] for page in response.context["pages"]], ["about", "index"])
        self.assertContains(response, "Team profiles")
        self.assertNotContains(response, self.content.value)
        self.assertNotContains(response, "Private page label")
        self.assertNotContains(response, "Internal system marker")
        page = self.section("content", content_page="about")
        self.assertContains(page, self.content.label)
        self.assertContains(page, self.content.value)
        self.assertNotContains(page, "Home introduction")
        self.assertContains(page, reverse("team-edit", args=["content", self.content.pk]))
        self.assertEqual(self.section("content", content_page="private-page").status_code, 404)
        self.assertEqual(self.section("content", content_page="system").status_code, 404)

    def test_team_profiles_remain_available_inside_page_content(self):
        response = self.section("people")
        self.assertContains(response, self.person.name)
        self.assertContains(response, reverse("team-edit", args=["people", self.person.pk]))

    def test_global_search_keeps_exact_words_and_scoped_edit_links(self):
        response = self.client.get(reverse("team-dashboard"), {"q": "RESEARCH capacity"})
        self.assertEqual(response.context["result_count"], 2)
        self.assertContains(response, self.content.label)
        self.assertContains(response, self.program.title)
        self.assertNotContains(response, "Secret research capacity")
        self.assertContains(response, reverse("team-edit", args=["content", self.content.pk]))
        self.assertContains(response, reverse("team-program-edit", args=[self.program.pk]))
        self.assertEqual(response.context["panels"], [])
        self.assertEqual(self.client.get(reverse("team-dashboard"), {"q": "researc"}).context["result_count"], 0)
        self.assertEqual(self.client.get(reverse("team-dashboard"), {"q": ".*"}).context["result_count"], 0)

    def test_search_can_find_plant_botanical_name(self):
        response = self.client.get(reverse("team-dashboard"), {"q": "botanical"})
        self.assertEqual(response.context["result_count"], 1)
        self.assertContains(response, reverse("team-plant-edit", args=[self.plant.pk]))

    def test_category_lists_are_paginated_and_keep_the_filter(self):
        for number in range(29):
            ContentBlock.objects.create(owner=self.editor, key=f"page-many-{number:02d}", page="about", label=f"Many item {number:02d}", value="Shared phrase")
        first = self.section("content", content_page="about", q="Shared phrase")
        self.assertEqual(len(first.context["items"]), 24)
        self.assertEqual(first.context["items"].paginator.count, 29)
        self.assertContains(first, "content_page=about")
        self.assertContains(first, "q=Shared%20phrase")
        second = self.section("content", content_page="about", q="Shared phrase", page="2")
        self.assertEqual(len(second.context["items"]), 5)
        self.assertNotContains(second, "About introduction")

    def test_model_permission_without_assignment_does_not_reveal_records(self):
        viewer = User.objects.create_user("workspace-viewer")
        viewer.user_permissions.add(Permission.objects.get(content_type__app_label="website", codename="view_publication"))
        self.client.force_login(viewer)
        dashboard = self.client.get(reverse("team-dashboard"))
        self.assertEqual([panel["key"] for panel in dashboard.context["panels"]], ["publications"])
        response = self.section("publications")
        self.assertEqual(response.context["items"].paginator.count, 0)
        self.assertNotContains(response, self.publication.title)
        self.assertEqual(self.section("home").status_code, 403)
        self.assertEqual(self.section("content").status_code, 403)

    def test_group_assigned_view_only_records_have_no_edit_link(self):
        viewer = User.objects.create_user("workspace-group-viewer")
        group = Group.objects.create(name="Workspace viewers")
        group.permissions.add(Permission.objects.get(content_type__app_label="website", codename="view_publication"))
        viewer.groups.add(group)
        self.publication.editor_group = group
        self.publication.save()
        self.client.force_login(viewer)
        response = self.section("publications")
        self.assertContains(response, self.publication.title)
        self.assertNotContains(response, reverse("team-edit", args=["publications", self.publication.pk]))
        self.assertNotContains(response, self.draft.title)

    def test_restricted_student_cannot_enter_any_general_section(self):
        access = ProgramWorkspaceAccess.objects.create(user=self.editor, restricted_to_programs=True)
        access.programs.add(self.program)
        self.assertRedirects(self.client.get(reverse("team-dashboard")), reverse("team-projects", args=[self.program.pk]))
        for section in ("publications", "opportunities", "events", "home", "content", "people"):
            with self.subTest(section=section):
                self.assertEqual(self.section(section).status_code, 403)

    def test_section_routes_require_login_and_reject_unknown_sections(self):
        self.assertEqual(self.section("unrecognized").status_code, 404)
        self.assertEqual(self.client.post(reverse("team-section", args=["home"])).status_code, 405)
        self.client.logout()
        self.assertRedirects(self.section("publications"), reverse("login") + "?next=" + reverse("team-section", args=["publications"]), fetch_redirect_response=False)

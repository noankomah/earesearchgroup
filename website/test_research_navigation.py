"""The research workspace opens one level at a time without exposing controls."""
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree

from django.contrib.auth.models import Permission, User
from django.test import TestCase, override_settings
from django.urls import reverse

from .homepage import homepage_image_for
from .models import Plant, Program, ProgramWorkspaceAccess, ResearchProject
from .program_flyers import DEFAULT_PROGRAM_FLYERS, program_image_for


class ArticleParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.cards = []
        self.current = None

    def handle_starttag(self, tag, attrs):
        if tag == "article":
            self.current = {"text": [], "links": [], "controls": []}
        elif self.current is not None:
            attributes = dict(attrs)
            if tag == "a":
                self.current["links"].append(attributes.get("href"))
            if tag in {"form", "input", "select", "button"}:
                self.current["controls"].append(tag)

    def handle_data(self, data):
        if self.current is not None:
            self.current["text"].append(data)

    def handle_endtag(self, tag):
        if tag == "article" and self.current is not None:
            self.current["text"] = " ".join(" ".join(self.current["text"]).split())
            self.cards.append(self.current)
            self.current = None


@override_settings(SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False)
class ResearchWorkspaceNavigationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.manager = User.objects.create_superuser("research-navigation-manager", "manager@example.org", None)
        cls.program = Program.objects.create(title="Community Research", slug="community-research",
            summary="A long summary belongs inside the editor", is_published=True)
        cls.repository = ResearchProject.objects.create(program=cls.program, title="Medicinal Plant Repository",
            slug="medicinal-plant-repository", kind=ResearchProject.PLANT_REPOSITORY)
        cls.project = ResearchProject.objects.create(program=cls.program, title="Community listening project",
            slug="community-listening", summary="Specific project details belong inside the editor")
        cls.plant = Plant.objects.create(project=cls.repository, common_name="Existing specimen",
            botanical_name="Specimen example", slug="existing-specimen")
        cls.other_program = Program.objects.create(title="Private other program", slug="private-other")
        cls.other_project = ResearchProject.objects.create(program=cls.other_program,
            title="Private other project", slug="private-other-project")

    def cards(self, response):
        parser = ArticleParser()
        parser.feed(response.content.decode())
        return parser.cards

    def test_program_cards_only_open_their_program(self):
        self.client.force_login(self.manager)
        response = self.client.get(reverse("team-programs"))
        card = next(card for card in self.cards(response) if self.program.title in card["text"])
        self.assertEqual(card["text"], "Community Research Open program")
        self.assertEqual(card["links"], [reverse("team-projects", args=[self.program.pk])])
        self.assertEqual(card["controls"], [])
        self.assertNotContains(response, 'name="homepage_position"')

    def test_program_hub_has_details_and_add_project_but_project_cards_only_open(self):
        self.client.force_login(self.manager)
        response = self.client.get(reverse("team-projects", args=[self.program.pk]))
        self.assertContains(response, reverse("team-program-edit", args=[self.program.pk]))
        self.assertContains(response, reverse("team-project-create", args=[self.program.pk]))
        self.assertNotContains(response, 'name="homepage_position"')
        cards = self.cards(response)
        self.assertEqual(len(cards), 2)
        for project in (self.repository, self.project):
            card = next(card for card in cards if project.title in card["text"])
            self.assertEqual(card["text"], project.title + " Open project")
            self.assertEqual(card["links"], [reverse("team-project-home", args=[project.pk])])
            self.assertEqual(card["controls"], [])

    def test_generic_project_opens_a_small_hub_before_editing(self):
        self.client.force_login(self.manager)
        response = self.client.get(reverse("team-project-home", args=[self.project.pk]))
        self.assertTemplateUsed(response, "team/project_workspace.html")
        self.assertContains(response, "Edit project details")
        self.assertContains(response, reverse("team-project-edit", args=[self.project.pk]))
        self.assertContains(response, reverse("team-projects", args=[self.program.pk]))
        self.assertNotContains(response, 'name="homepage_position"')
        self.assertNotContains(response, "Add plant")
        self.assertNotContains(response, "Publish all")

    def test_repository_hub_keeps_all_plant_actions_and_one_publish_action_together(self):
        self.client.force_login(self.manager)
        for url in (reverse("team-project-home", args=[self.repository.pk]),
                    reverse("team-plants", args=[self.repository.pk])):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertTemplateUsed(response, "team/plant_index.html")
                self.assertContains(response, "Edit project details")
                self.assertContains(response, reverse("team-plant-create", args=[self.repository.pk]))
                self.assertContains(response, "Existing specimen")
                self.assertContains(response, '>Publish all</button>', count=1)
                self.assertContains(response, reverse("team-project-publish-all", args=[self.repository.pk]))
                self.assertNotContains(response, reverse("team-plant-review", args=[self.plant.pk]))
                self.assertNotContains(response, 'name="homepage_position"')

    def test_student_hierarchy_stays_scoped_and_hides_publishing(self):
        student = User.objects.create_user("research-navigation-student")
        student.user_permissions.set(Permission.objects.filter(content_type__app_label="website"))
        access = ProgramWorkspaceAccess.objects.create(user=student, restricted_to_programs=True,
            can_edit_projects=True, can_edit_plants=True, can_add_plants=True)
        access.programs.add(self.program)
        self.client.force_login(student)
        response = self.client.get(reverse("team-programs"))
        self.assertContains(response, self.program.title)
        self.assertNotContains(response, self.other_program.title)
        response = self.client.get(reverse("team-project-home", args=[self.repository.pk]))
        self.assertContains(response, "Edit project details")
        self.assertContains(response, "Add plant")
        self.assertNotContains(response, "Publish all")
        self.assertNotContains(response, ">Administration<")
        self.assertEqual(self.client.get(reverse("team-project-home", args=[self.other_project.pk])).status_code, 404)

    def test_direct_plant_assignment_opens_only_its_records_without_project_editing(self):
        editor = User.objects.create_user("research-navigation-plant-editor")
        editor.user_permissions.set(Permission.objects.filter(content_type__app_label="website",
            codename__in=["view_plant", "change_plant"]))
        self.plant.owner = editor
        self.plant.save(update_fields=["owner"])
        Plant.objects.create(project=self.repository, common_name="Unassigned sibling", slug="unassigned-sibling")
        self.client.force_login(editor)
        response = self.client.get(reverse("team-project-home", args=[self.repository.pk]))
        self.assertContains(response, "Existing specimen")
        self.assertNotContains(response, "Unassigned sibling")
        self.assertNotContains(response, "Edit project details")
        self.assertNotContains(response, "Add plant")
        self.assertNotContains(response, "Publish all")

    def test_project_hub_requires_login_and_assignment_and_cannot_mutate_on_post(self):
        url = reverse("team-project-home", args=[self.project.pk])
        self.assertEqual(self.client.get(url).status_code, 302)
        outsider = User.objects.create_user("research-navigation-outsider")
        outsider.user_permissions.set(Permission.objects.filter(content_type__app_label="website"))
        self.client.force_login(outsider)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.manager)
        self.assertEqual(self.client.post(url, {"title": "Attempted change"}).status_code, 405)
        self.project.refresh_from_db()
        self.assertEqual(self.project.title, "Community listening project")

    def test_editors_have_breadcrumbs_back_to_their_open_program_or_project(self):
        self.client.force_login(self.manager)
        program_edit = self.client.get(reverse("team-program-edit", args=[self.program.pk]))
        self.assertContains(program_edit, reverse("team-projects", args=[self.program.pk]))
        project_edit = self.client.get(reverse("team-project-edit", args=[self.repository.pk]))
        self.assertContains(project_edit, reverse("team-project-home", args=[self.repository.pk]))


@override_settings(SECURE_SSL_REDIRECT=False)
class ProgramTemplateImageTests(TestCase):
    def test_each_seeded_program_has_a_valid_dedicated_template_without_storing_or_selecting_it(self):
        sources = set()
        for slug, path in DEFAULT_PROGRAM_FLYERS.items():
            with self.subTest(slug=slug):
                program = Program.objects.create(title=slug.replace("-", " "), slug=slug, is_published=True)
                source = program_image_for(program)
                self.assertEqual(source, "/static/" + path)
                self.assertEqual(homepage_image_for(program), source)
                sources.add(source)
                asset = Path(__file__).resolve().parent.parent / "static" / path
                self.assertEqual(ElementTree.parse(asset).getroot().tag, "{http://www.w3.org/2000/svg}svg")
                program.refresh_from_db()
                self.assertFalse(program.cover)
                self.assertFalse(program.cover_path)
                self.assertFalse(program.show_on_homepage)
        self.assertEqual(len(sources), 4)
        self.assertEqual(self.client.get("/api/hero/").json(), [])

    def test_uploaded_or_existing_program_images_take_priority_and_projects_need_their_own(self):
        program = Program(title="Community", slug="community-research", cover_path="assets/images/custom-cover.png",
            homepage_image_path="assets/images/older-homepage.png")
        self.assertEqual(program_image_for(program), "/static/assets/images/custom-cover.png")
        program.cover_path = ""
        self.assertEqual(program_image_for(program), "/static/assets/images/older-homepage.png")
        program.cover.name = "research/programs/uploaded.webp"
        self.assertTrue(program_image_for(program).endswith("research/programs/uploaded.webp"))
        project = ResearchProject(program=program, title="Specific work", slug="specific-work")
        self.assertEqual(homepage_image_for(project), "")

    def test_other_programs_get_general_artwork_and_public_cards_use_the_same_image(self):
        custom = Program.objects.create(title="New programme", slug="new-programme", is_published=True)
        self.assertEqual(program_image_for(custom), "/static/assets/images/homepage/programs.svg")
        known = Program.objects.create(title="Research Capacity", slug="research-capacity", is_published=True)
        for program in (custom, known):
            ResearchProject.objects.create(program=program, title="Published programme work",
                slug="published-work-" + program.slug, is_published=True)
        response = self.client.get(reverse("programs-home"))
        self.assertContains(response, program_image_for(custom))
        self.assertContains(response, program_image_for(known))

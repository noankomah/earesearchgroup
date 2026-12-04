"""Public discovery requires a published project; team access stays independent."""
from xml.etree import ElementTree

from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import HeroSlide, HomepagePlacement, NavigationLink, Plant, Program, ResearchProject


@override_settings(SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False)
class ProgramVisibilityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.available = Program.objects.create(title="Visible community programme", slug="community-research",
            is_published=True, order=4)
        cls.repository = ResearchProject.objects.create(program=cls.available, title="Empty but published collection",
            slug="empty-published-collection", kind=ResearchProject.PLANT_REPOSITORY, is_published=True)
        cls.empty = Program.objects.create(title="Empty mentorship programme", slug="mentorship-and-fellowship",
            is_published=True, order=1)
        cls.draft_only = Program.objects.create(title="Capacity with a draft project", slug="research-capacity",
            is_published=True, order=2)
        cls.draft_project = ResearchProject.objects.create(program=cls.draft_only, title="Unfinished capacity project",
            slug="unfinished-capacity-project", is_published=False)
        cls.draft_parent = Program.objects.create(title="Private draft programme", slug="private-draft-programme",
            is_published=False)
        ResearchProject.objects.create(program=cls.draft_parent, title="Published child of private programme",
            slug="child-of-private", is_published=True)
        cls.manager = User.objects.create_superuser("program-visibility-manager", "manager@example.org", None)
        cls.menu = NavigationLink.objects.create(location="header", label="Our programs", url="#")
        for program in (cls.available, cls.empty, cls.draft_only, cls.draft_parent):
            NavigationLink.objects.create(location="header", parent=cls.menu,
                label=program.title, url=program.get_absolute_url())
        cls.program_directory = NavigationLink.objects.create(location="footer", label="Program directory", url="/programs.php")
        cls.other_link = NavigationLink.objects.create(location="header", label="Contact our group", url="/about.php#contact-us")
        for number in range(1, 10):
            HeroSlide.objects.create(title=f"Original image {number}", original_position=number,
                image_path=f"assets/images/original-{number}.jpg")

    def index_programs(self):
        return list(self.client.get(reverse("programs-home")).context["programs"])

    def place(self, item, position):
        HomepagePlacement.objects.create(position=position,
            content_type=ContentType.objects.get_for_model(item), object_id=item.pk)

    def slides(self):
        response = self.client.get(reverse("hero-slides"))
        self.assertEqual(response.status_code, 200)
        return {item["slot"]: item for item in response.json()}

    def locations(self):
        response = self.client.get("/sitemap.xml")
        self.assertEqual(response.status_code, 200)
        return [item.text for item in ElementTree.fromstring(response.content).findall("{*}url/{*}loc")]

    def test_program_index_omits_empty_draft_only_and_unpublished_parents_on_both_addresses(self):
        for path in (reverse("programs-home"), "/programs.php"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(list(response.context["programs"]), [self.available])
                self.assertContains(response, self.available.title)
                for unavailable in (self.empty, self.draft_only, self.draft_parent):
                    self.assertNotContains(response, unavailable.title)

    def test_publishing_or_unpublishing_a_project_changes_discovery_without_a_program_toggle(self):
        self.assertNotIn(self.draft_only, self.index_programs())
        self.draft_project.is_published = True
        self.draft_project.save(update_fields=["is_published"])
        self.assertEqual(self.index_programs(), [self.draft_only, self.available])
        self.draft_project.is_published = False
        self.draft_project.save(update_fields=["is_published"])
        self.assertEqual(self.index_programs(), [self.available])
        self.draft_only.refresh_from_db()
        self.assertTrue(self.draft_only.is_published)

    def test_published_repository_counts_without_plant_records_and_multiple_projects_do_not_duplicate_program(self):
        self.assertFalse(Plant.objects.filter(project=self.repository).exists())
        ResearchProject.objects.create(program=self.available, title="Another published project",
            slug="second-published-project", is_published=True)
        self.assertEqual(self.index_programs(), [self.available])

    def test_empty_programs_remain_available_for_team_editing(self):
        self.client.force_login(self.manager)
        response = self.client.get(reverse("team-programs"))
        self.assertCountEqual(list(response.context["programs"]),
            [self.available, self.empty, self.draft_only, self.draft_parent])
        self.assertContains(response, self.empty.title)
        self.assertEqual(self.client.get(reverse("team-projects", args=[self.empty.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("team-program-edit", args=[self.empty.pk])).status_code, 200)

    def test_existing_published_empty_program_addresses_keep_working(self):
        for program in (self.empty, self.draft_only):
            with self.subTest(program=program.slug):
                self.assertEqual(self.client.get(program.get_absolute_url()).status_code, 200)
        self.assertEqual(self.client.get(self.draft_parent.get_absolute_url()).status_code, 404)

    def test_selected_empty_program_does_not_replace_a_homepage_image_until_its_project_is_published(self):
        self.draft_only.show_on_homepage = True
        self.draft_only.save(update_fields=["show_on_homepage"])
        self.place(self.draft_only, 3)
        self.assertEqual(self.slides()[3]["title"], "Original image 3")
        self.draft_project.is_published = True
        self.draft_project.save(update_fields=["is_published"])
        self.assertEqual(self.slides()[3]["title"], self.draft_only.title)
        self.draft_project.is_published = False
        self.draft_project.save(update_fields=["is_published"])
        self.assertEqual(self.slides()[3]["title"], "Original image 3")
        self.draft_only.refresh_from_db()
        self.assertTrue(self.draft_only.show_on_homepage)
        self.assertEqual(HomepagePlacement.objects.count(), 1)

    def test_individual_available_program_promotion_requires_its_parent_publication_too(self):
        self.available.show_on_homepage = True
        self.available.save(update_fields=["show_on_homepage"])
        self.place(self.available, 5)
        self.assertEqual(self.slides()[5]["title"], self.available.title)
        self.available.is_published = False
        self.available.save(update_fields=["is_published"])
        self.assertEqual(self.slides()[5]["title"], "Original image 5")

    def test_general_programs_homepage_flyer_requires_at_least_one_available_program(self):
        flyer = HeroSlide.objects.create(title="General programs flyer", category="programs",
            image_path="assets/images/homepage/programs.svg")
        self.place(flyer, 5)
        self.assertEqual(self.slides()[5]["title"], flyer.title)
        self.repository.is_published = False
        self.repository.save(update_fields=["is_published"])
        self.assertEqual(self.slides()[5]["title"], "Original image 5")
        self.assertEqual(len(self.slides()), 9)

    def test_sitemap_discovers_only_available_programs_and_their_published_projects(self):
        locations = self.locations()
        self.assertIn("http://testserver/programs.php", locations)
        self.assertIn("http://testserver" + self.available.get_absolute_url(), locations)
        self.assertIn("http://testserver" + self.repository.get_absolute_url(), locations)
        for unavailable in (self.empty, self.draft_only, self.draft_parent):
            self.assertNotIn("http://testserver" + unavailable.get_absolute_url(), locations)
        self.repository.is_published = False
        self.repository.save(update_fields=["is_published"])
        locations = self.locations()
        self.assertNotIn("http://testserver/programs.php", locations)
        self.assertNotIn("http://testserver" + self.available.get_absolute_url(), locations)

    def test_editable_navigation_shows_only_available_program_targets_and_restores_automatically(self):
        before = list(NavigationLink.objects.values("pk", "url", "label", "is_active", "is_disabled"))
        response = self.client.get("/")
        self.assertContains(response, self.available.title)
        self.assertContains(response, self.other_link.label)
        for unavailable in (self.empty, self.draft_only, self.draft_parent):
            self.assertNotContains(response, unavailable.title)
        self.draft_project.is_published = True
        self.draft_project.save(update_fields=["is_published"])
        self.assertContains(self.client.get("/"), self.draft_only.title)
        self.assertEqual(list(NavigationLink.objects.values("pk", "url", "label", "is_active", "is_disabled")), before)

    def test_navigation_hides_a_now_empty_programs_menu_and_directory_but_keeps_other_links(self):
        self.repository.is_published = False
        self.repository.save(update_fields=["is_published"])
        response = self.client.get("/")
        self.assertNotContains(response, self.menu.label)
        self.assertNotContains(response, self.program_directory.label)
        self.assertContains(response, self.other_link.label)

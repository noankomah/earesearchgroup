"""Public plant tables and private saved-record views preserve reviewed content."""
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from .program_models import Plant, PlantImage, PlantRevision, Program, ResearchProject


@override_settings(SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False)
class PlantPresentationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.program = Program.objects.create(
            title="Community Research", slug="community-research", is_published=True
        )
        cls.project = ResearchProject.objects.create(
            program=cls.program, title="Plant reference collection", slug="plant-reference",
            kind=ResearchProject.PLANT_REPOSITORY, is_published=True,
        )
        cls.plant = Plant.objects.create(
            project=cls.project, common_name="Neem", botanical_name="Azadirachta indica",
            slug="neem", local_names="Asante Twi: Dua gyemire", family="Meliaceae",
            habitat="Dry tropical woodland", description="<p>Compound leaves with serrated edges.</p>",
            documented_uses="<p>Documented medicinal-use information.</p>",
            cultivation="<p>Cultivation information for this specimen.</p>",
            preparation="<p>Preparation information from the cited source.</p>",
            references="https://example.org/verified-plant-source", is_published=True,
        )
        cls.approved_image = PlantImage.objects.create(
            plant=cls.plant, image_path="/static/approved-photo.png",
            alt_text="Approved specimen photograph",
        )
        cls.editor = get_user_model().objects.create_user("plant-record-reader")
        cls.editor.user_permissions.set(Permission.objects.filter(
            content_type__app_label="website",
            codename__in=["view_program", "view_researchproject", "view_plant", "change_plant", "add_plant"],
        ))
        cls.project.owner = cls.editor
        cls.project.save(update_fields=["owner"])

    def pending_changes(self):
        revision = PlantRevision.objects.create(plant=self.plant, data={
            "common_name": "Pending Neem name",
            "description": "<p>Pending physical description.</p>",
            "habitat": "Pending habitat information",
            "_delete_image_ids": [self.approved_image.pk],
        })
        image = PlantImage.objects.create(
            plant=self.plant, revision=revision, image_path="/static/pending-photo.png",
            alt_text="Unreviewed specimen photograph",
        )
        return revision, image

    def test_repository_table_labels_other_names_and_uses_name_for_hover_preview(self):
        response = self.client.get(self.project.get_absolute_url())
        self.assertContains(response, '<table class="plant-table">')
        for heading in ("Name", "Other names", "Full details"):
            self.assertContains(response, f'<th scope="col">{heading}</th>', html=True)
        self.assertContains(response, "<em>Azadirachta indica</em>", html=True)
        self.assertContains(response, '<dl class="plant-other-names">')
        self.assertContains(response, '<div><dt>Common name:</dt><dd>Neem</dd></div>', html=True)
        self.assertContains(response, '<div><dt>Asante Twi:</dt><dd>Dua gyemire</dd></div>', html=True)
        self.assertContains(response, f'href="{self.plant.get_absolute_url()}"', count=3)
        self.assertContains(response, "View all")
        self.assertContains(response, 'data-plant-preview-name')
        self.assertNotContains(response, 'plant-preview-toggle')
        self.assertNotContains(response, 'Quick view')
        self.assertNotContains(response, f'aria-controls="plant-summary-{self.plant.pk}"')
        self.assertContains(response, f'id="plant-summary-{self.plant.pk}" role="region" aria-labelledby="plant-summary-title-{self.plant.pk}" hidden')
        self.assertContains(response, 'aria-label="Close plant preview"')
        self.assertContains(response, f'<a class="plant-popover-details" href="{self.plant.get_absolute_url()}">View full details</a>', html=True)
        self.assertContains(response, f'src="{self.approved_image.get_absolute_url()}"')
        self.assertContains(response, "Dry tropical woodland")
        self.assertContains(response, "Compound leaves with serrated edges.")

    def test_other_names_preserve_custom_languages_legacy_text_and_escape_html(self):
        self.plant.local_names = (
            "Custom dialect: A customary plant name\n"
            "Unlabelled historical plant name\n"
            '<img src=x onerror="alert(3)">: <svg onload="alert(4)">'
        )
        self.plant.save(update_fields=["local_names"])
        response = self.client.get(self.project.get_absolute_url())
        self.assertContains(response, '<div><dt>Custom dialect:</dt><dd>A customary plant name</dd></div>', html=True)
        self.assertContains(response, '<div><dt>Local name:</dt><dd>Unlabelled historical plant name</dd></div>', html=True)
        self.assertContains(response, '&lt;img src=x onerror=&quot;alert(3)&quot;&gt;:')
        self.assertContains(response, '&lt;svg onload=&quot;alert(4)&quot;&gt;')
        self.assertNotContains(response, '<img src=x')
        self.assertNotContains(response, '<svg onload=')

    def test_public_table_uses_approved_record_and_photo_until_pending_changes_are_published(self):
        _, pending_image = self.pending_changes()
        Plant.objects.create(
            project=self.project, common_name="Unpublished private specimen", slug="private-specimen"
        )
        response = self.client.get(self.project.get_absolute_url())
        for approved in ("Neem", "Dry tropical woodland", "Compound leaves with serrated edges."):
            self.assertContains(response, approved)
        self.assertContains(response, f'src="{self.approved_image.get_absolute_url()}"')
        for private in (
            "Pending Neem name", "Pending physical description", "Pending habitat information",
            "Unpublished private specimen", pending_image.get_absolute_url(),
        ):
            self.assertNotContains(response, private)

    def test_hover_snippets_strip_formatting_and_do_not_create_active_html(self):
        self.plant.description = (
            '<p>Narrow <strong>green leaves</strong> &amp; pointed tips.</p><p>Next paragraph.<br>Another line. '
            + "Additional description of the specimen. " * 7
            + 'Distinctive leaf shape at the end.</p><img src=x onerror="alert(1)">'
        )
        self.plant.habitat = (
            '<b>Coastal woodland</b> '
            + "Additional distribution information. " * 3
            + 'Riverbank habitats at the end.<svg onload="alert(2)"></svg>'
        )
        self.plant.save(update_fields=["description", "habitat"])
        response = self.client.get(self.project.get_absolute_url())
        self.assertContains(response, "Narrow green leaves &amp; pointed tips. Next paragraph. Another line.")
        self.assertNotContains(response, "&amp;amp;")
        self.assertContains(response, "Coastal woodland")
        self.assertContains(response, "Distinctive leaf shape at the end.")
        self.assertContains(response, "Riverbank habitats at the end.")
        self.assertNotContains(response, "<strong>green leaves</strong>")
        self.assertNotContains(response, "<b>Coastal woodland</b>")
        self.assertNotContains(response, 'onerror="alert(1)"')
        self.assertNotContains(response, 'onload="alert(2)"')
        self.assertNotContains(response, "<img src=x")

    def test_search_and_pagination_continue_to_work_in_the_table(self):
        for term in ("Azadirachta", "Neem", "Dua gyemire", "Meliaceae"):
            with self.subTest(term=term):
                response = self.client.get(self.project.get_absolute_url(), {"q": term})
                self.assertContains(response, "Azadirachta indica")
                self.assertEqual(response.context["plants"].paginator.count, 1)
        self.assertContains(
            self.client.get(self.project.get_absolute_url(), {"q": "missing specimen"}),
            "No plant records match this search.",
        )
        Plant.objects.bulk_create([
            Plant(project=self.project, common_name=f"Additional specimen {index:02}",
                  slug=f"additional-{index}", order=index + 1, is_published=True)
            for index in range(25)
        ])
        first = self.client.get(self.project.get_absolute_url())
        second = self.client.get(self.project.get_absolute_url(), {"page": 2})
        self.assertEqual(len(first.context["plants"]), 24)
        self.assertEqual(len(second.context["plants"]), 2)
        self.assertContains(second, "Additional specimen 24")
        self.assertContains(first, "Page 1 of 2")
        self.assertContains(second, "Page 2 of 2")

    def test_full_record_places_habitat_after_family_and_cultivation_before_preparation(self):
        response = self.client.get(self.plant.get_absolute_url())
        markup = response.content.decode()
        ordered_sections = [
            "<dt>Family</dt>", "<dt>Habitat</dt>", "<h2>Physical description</h2>",
            "<h2>Medicinal uses</h2>", "<h2>Cultivation</h2>", "<h2>Preparation</h2>",
            "<h2>References</h2>",
        ]
        positions = [markup.index(section) for section in ordered_sections]
        self.assertEqual(positions, sorted(positions))
        self.assertContains(response, "Cultivation information for this specimen.")
        self.assertContains(response, "Preparation information from the cited source.")
        self.assertContains(response, "https://example.org/verified-plant-source")
        self.assertContains(response, "Sources for verifying the information")

    def test_private_saved_record_views_require_assignment_and_use_team_layout(self):
        _, pending_image = self.pending_changes()
        urls = [
            reverse("team-program-preview", args=[self.program.pk]),
            reverse("team-project-preview", args=[self.project.pk]),
            reverse("team-plant-preview", args=[self.plant.pk]),
        ]
        for url in urls:
            with self.subTest(url=url, user="anonymous"):
                self.assertEqual(self.client.get(url).status_code, 302)
        outsider = get_user_model().objects.create_user("unassigned-record-reader")
        outsider.user_permissions.set(self.editor.user_permissions.all())
        self.client.force_login(outsider)
        for url in urls:
            with self.subTest(url=url, user="unassigned"):
                self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.editor)
        for url in urls:
            with self.subTest(url=url, user="assigned"):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response["Cache-Control"], "private, no-store")
                self.assertTemplateUsed(response, "team/research_preview_base.html")
                self.assertContains(response, 'class="team-workspace"')
                self.assertContains(response, 'content="noindex, nofollow"')
                self.assertNotContains(response, '<footer class="site-footer">')
                self.assertNotContains(response, 'href="/programs/"')
        response = self.client.get(urls[-1])
        self.assertContains(response, f'href="{reverse("team-projects", args=[self.program.pk])}"')
        self.assertContains(response, f'href="{reverse("team-project-home", args=[self.project.pk])}"')
        self.assertContains(response, "Pending physical description.")
        self.assertContains(response, f'src="{pending_image.get_absolute_url()}"')
        self.assertNotContains(response, f'src="{self.approved_image.get_absolute_url()}"')

    def test_private_repository_table_uses_staged_text_and_gallery(self):
        _, pending_image = self.pending_changes()
        self.client.force_login(self.editor)
        response = self.client.get(reverse("team-project-preview", args=[self.project.pk]))
        for latest in ("Pending Neem name", "Pending physical description.", "Pending habitat information"):
            self.assertContains(response, latest)
        self.assertContains(response, f'src="{pending_image.get_absolute_url()}"')
        self.assertNotContains(response, f'src="{self.approved_image.get_absolute_url()}"')
        self.assertContains(response, f'href="{reverse("team-plant-preview", args=[self.plant.pk])}"')
        self.assertNotContains(response, f'href="{self.plant.get_absolute_url()}"')

    def test_repository_photo_queries_do_not_grow_per_plant(self):
        self.client.get(self.project.get_absolute_url())  # Warm shared content caches.
        with CaptureQueriesContext(connection) as single:
            one_record = self.client.get(self.project.get_absolute_url())
        self.assertContains(one_record, f'src="{self.approved_image.get_absolute_url()}"')
        images = []
        for index in range(10):
            plant = Plant.objects.create(
                project=self.project, common_name=f"Photographed plant {index}",
                slug=f"photographed-{index}", is_published=True,
            )
            images.append(PlantImage.objects.create(plant=plant, image_path=f"/static/photo-{index}.png"))
        with CaptureQueriesContext(connection) as many:
            many_records = self.client.get(self.project.get_absolute_url())
        self.assertContains(many_records, f'src="{images[-1].get_absolute_url()}"')
        image_query_count = lambda queries: sum("website_plantimage" in item["sql"] for item in queries)
        self.assertGreater(image_query_count(single), 0)
        self.assertEqual(image_query_count(single), image_query_count(many))
        self.assertLessEqual(image_query_count(many), 2)

    def test_editor_sections_follow_requested_order_and_limit_images_to_three(self):
        self.client.force_login(self.editor)
        response = self.client.get(reverse("team-plant-edit", args=[self.plant.pk]))
        self.assertEqual(response.status_code, 200)
        markup = response.content.decode()
        fields = ["family", "habitat", "description", "documented_uses", "cultivation", "preparation", "references", "order"]
        positions = [markup.index(f'for="id_{field}"') for field in fields]
        self.assertEqual(positions, sorted(positions))
        self.assertNotContains(response, 'name="safety_notes"')
        self.assertContains(response, 'data-max-images="3"')
        self.assertContains(response, 'name="plant_images"')
        self.assertContains(response, " multiple ")

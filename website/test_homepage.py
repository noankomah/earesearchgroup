"""Homepage promotions and insertion ordering never add a tenth slide."""
from datetime import datetime, time, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.contenttypes.models import ContentType
from django.test import TestCase, override_settings
from django.utils import timezone

from . import models
from .homepage import build_homepage_slides


@override_settings(SECURE_SSL_REDIRECT=False, STATIC_URL="/static/", MEDIA_URL="/media/")
class HomepageSlidesTests(TestCase):
    def setUp(self):
        self.originals = {
            slot: models.HeroSlide.objects.create(
                title=f"Original {slot}", original_position=slot, order=10 - slot,
                image_path=f"assets/images/hero_images/original-{slot}.jpg")
            for slot in range(1, 10)
        }

    def flyer(self, category="photo", **extra):
        values = {"title": f"General {category}", "category": category,
                  "image_path": f"assets/images/homepage/{category}.svg"}
        values.update(extra)
        return models.HeroSlide.objects.create(**values)

    def place(self, item, position):
        return models.HomepagePlacement.objects.create(position=position,
            content_type=ContentType.objects.get_for_model(item), object_id=item.pk)

    def slides(self):
        return {slide["slot"]: slide for slide in build_homepage_slides()}

    def reorder(self, order):
        models.HomepageSlideshowState.objects.update_or_create(
            pk=1, defaults={"order": order})

    def opportunity(self, **extra):
        values = {"title": "Scholarship", "slug": "scholarship", "category": "Scholarship",
                  "is_published": True, "homepage_image_path": "assets/images/scholarship.png"}
        values.update(extra)
        return models.Opportunity.objects.create(**values)

    def program(self, **extra):
        values = {"title": "Community Research", "slug": "community-research",
                  "is_published": True, "cover_path": "assets/images/program.png"}
        values.update(extra)
        program = models.Program.objects.create(**values)
        models.ResearchProject.objects.create(program=program,
            title="Published work in " + program.title,
            slug="published-work-" + program.slug, is_published=True)
        return program

    def event(self, **extra):
        values = {"title": "Research workshop", "slug": "workshop", "is_published": True,
                  "homepage_image_path": "assets/images/workshop.png"}
        values.update(extra)
        return models.Event.objects.create(**values)

    def test_nine_originals_use_default_order_despite_legacy_order_field(self):
        result = build_homepage_slides()
        self.assertEqual([slide["slot"] for slide in result], list(range(1, 10)))
        self.assertEqual([slide["title"] for slide in result], [f"Original {slot}" for slot in range(1, 10)])
        self.assertTrue(all(slide["fit"] == "cover" for slide in result))
        self.assertEqual(result[0]["src"], "/static/assets/images/hero_images/original-1.jpg")

    def test_moving_seven_to_one_shifts_existing_slides_forward(self):
        item = self.opportunity(show_on_homepage=True)
        self.place(item, 7)
        self.reorder([7, 1, 2, 3, 4, 5, 6, 8, 9])

        result = build_homepage_slides()
        self.assertEqual([slide["slot"] for slide in result], list(range(1, 10)))
        self.assertEqual([slide["title"] for slide in result], [
            item.title, "Original 1", "Original 2", "Original 3", "Original 4",
            "Original 5", "Original 6", "Original 8", "Original 9"])
        self.assertEqual(result[0]["url"], f"/opportunity.php?slug={item.slug}")

    def test_moving_one_to_seven_shifts_intervening_slides_back(self):
        self.reorder([2, 3, 4, 5, 6, 7, 1, 8, 9])

        result = build_homepage_slides()
        self.assertEqual([slide["slot"] for slide in result], list(range(1, 10)))
        self.assertEqual([slide["title"] for slide in result], [
            "Original 2", "Original 3", "Original 4", "Original 5", "Original 6",
            "Original 7", "Original 1", "Original 8", "Original 9"])
        self.assertEqual(len(result), 9)

    def test_unavailable_replacement_falls_back_at_its_reordered_position(self):
        item = self.opportunity(show_on_homepage=True)
        placement = self.place(item, 7)
        self.reorder([7, 1, 2, 3, 4, 5, 6, 8, 9])
        self.assertEqual(self.slides()[1]["title"], item.title)

        item.deadline = timezone.localdate() - timedelta(days=1)
        item.save()
        result = self.slides()
        self.assertEqual(result[1]["title"], "Original 7")
        self.assertEqual(result[2]["title"], "Original 1")
        self.assertEqual(len(result), 9)

        placement.delete()
        self.assertEqual(self.slides()[1]["title"], "Original 7")

    def test_sparse_slideshow_preserves_positions_from_saved_order(self):
        self.reorder([7, 1, 2, 3, 4, 5, 6, 8, 9])
        self.originals[7].is_active = False
        self.originals[7].save()

        result = build_homepage_slides()
        self.assertEqual([slide["slot"] for slide in result], list(range(2, 10)))
        self.assertEqual(result[0]["title"], "Original 1")

    def test_original_links_position_and_fitting_are_preserved(self):
        original = self.originals[1]
        original.link = "about.php#our-team"
        original.position = "center 25%"
        original.is_flyer = True
        original.save()
        slide = self.slides()[1]
        self.assertEqual(slide["url"], "/views/About/our-team.php")
        self.assertEqual(slide["position"], "center 25%")
        self.assertEqual(slide["fit"], "contain")

    def test_all_replaceable_positions_replace_in_place_and_leave_other_images_unchanged(self):
        for position in (3, 5, 6, 7, 8):
            self.place(self.flyer(title=f"Replacement {position}"), position)
        result = self.slides()
        self.assertEqual(len(result), 9)
        for position in range(1, 10):
            title = f"Replacement {position}" if position in {3, 5, 6, 7, 8} else f"Original {position}"
            self.assertEqual(result[position]["title"], title)

    def test_no_appending_even_with_many_selected_records_and_unplaced_custom_slides(self):
        for number in range(15):
            self.opportunity(slug=f"selected-{number}", show_on_homepage=True)
            self.flyer(title=f"Unplaced slide {number}", order=number)
        self.flyer("opportunities")
        self.assertEqual(len(build_homepage_slides()), 9)
        self.assertTrue(all(slide["title"].startswith("Original") for slide in build_homepage_slides()))

    def test_internal_original_identities_ignore_invalid_replacement_anchors(self):
        invalid = [SimpleNamespace(position=position,
            content_object=self.flyer(title="Must not replace an invalid anchor"))
            for position in (1, 2, 4, 9)]
        with patch("website.homepage.models.HomepagePlacement.objects.filter") as placements:
            placements.return_value.select_related.return_value = invalid
            result = self.slides()
        for position in (1, 2, 4, 9):
            self.assertEqual(result[position]["title"], f"Original {position}")
        self.assertEqual(len(result), 9)

    def test_general_flyers_replace_only_when_their_categories_have_available_content(self):
        self.place(self.flyer("opportunities"), 3)
        self.place(self.flyer("programs"), 5)
        self.place(self.flyer("events"), 6)
        self.assertEqual(self.slides()[3]["title"], "Original 3")
        self.assertEqual(self.slides()[5]["title"], "Original 5")
        self.assertEqual(self.slides()[6]["title"], "Original 6")
        self.opportunity()
        self.program()
        self.event()
        result = self.slides()
        self.assertEqual(result[3]["url"], "/publications.php#scholarship-opportunities")
        self.assertEqual(result[5]["url"], "/programs.php")
        self.assertEqual(result[6]["url"], "/events.php")
        self.assertTrue(all(result[position]["fit"] == "contain" for position in (3, 5, 6)))
        self.assertEqual(len(result), 9)

    def test_duplicate_category_flyers_do_not_displace_an_additional_original(self):
        self.opportunity()
        self.place(self.flyer("opportunities", title="Main opportunities"), 3)
        self.place(self.flyer("opportunities", title="Duplicate opportunities"), 8)
        result = self.slides()
        self.assertEqual(result[3]["title"], "Main opportunities")
        self.assertEqual(result[8]["title"], "Original 8")

    def test_general_opportunities_fall_back_for_closed_expired_and_draft_records(self):
        self.place(self.flyer("opportunities"), 3)
        self.opportunity(slug="closed", status="Closed")
        self.opportunity(slug="expired", deadline=timezone.localdate() - timedelta(days=1))
        self.opportunity(slug="draft", is_published=False)
        self.assertEqual(self.slides()[3]["title"], "Original 3")
        self.opportunity(slug="today", status="Closing Soon", deadline=timezone.localdate())
        self.assertEqual(self.slides()[3]["title"], "General opportunities")

    def test_general_events_fall_back_for_past_days_and_drafts_but_include_today(self):
        self.place(self.flyer("events"), 6)
        midnight = timezone.make_aware(datetime.combine(timezone.localdate(), time.min))
        self.event(slug="past", starts_at=midnight - timedelta(seconds=1))
        self.event(slug="draft", is_published=False)
        self.assertEqual(self.slides()[6]["title"], "Original 6")
        self.event(slug="today", starts_at=midnight)
        self.assertEqual(self.slides()[6]["title"], "General events")

    def test_specific_item_and_general_category_can_occupy_separate_positions(self):
        self.place(self.flyer("opportunities"), 3)
        item = self.opportunity(show_on_homepage=True)
        self.place(item, 8)
        result = self.slides()
        self.assertEqual(result[3]["url"], "/publications.php#scholarship-opportunities")
        self.assertEqual(result[8]["url"], f"/opportunity.php?slug={item.slug}")
        self.assertEqual(result[8]["src"], "/static/assets/images/scholarship.png")
        self.assertEqual(result[8]["title"], item.title)
        self.assertTrue(result[8]["is_flyer"])
        self.assertEqual(len(result), 9)

    def test_removing_placement_or_deselecting_target_restores_original(self):
        item = self.opportunity(show_on_homepage=True)
        placement = self.place(item, 7)
        self.assertEqual(self.slides()[7]["title"], item.title)
        item.show_on_homepage = False
        item.save()
        self.assertEqual(self.slides()[7]["title"], "Original 7")
        item.show_on_homepage = True
        item.save()
        placement.delete()
        self.assertEqual(self.slides()[7]["title"], "Original 7")

    def test_expired_closed_draft_and_deleted_targets_restore_originals(self):
        cases = (
            self.opportunity(slug="draft", is_published=False, show_on_homepage=True),
            self.opportunity(slug="expired", deadline=timezone.localdate() - timedelta(days=1), show_on_homepage=True),
            self.opportunity(slug="closed", status="Closed", show_on_homepage=True),
            self.event(slug="past", starts_at=timezone.now() - timedelta(days=2), show_on_homepage=True),
            self.program(is_published=False, show_on_homepage=True),
        )
        for position, item in zip((3, 5, 6, 7, 8), cases):
            self.place(item, position)
        self.assertTrue(all(slide["title"].startswith("Original") for slide in build_homepage_slides()))
        cases[0].delete()
        self.assertEqual(self.slides()[3]["title"], "Original 3")

    def test_project_requires_published_ancestor_and_published_project(self):
        program = self.program(is_published=False)
        project = models.ResearchProject.objects.create(
            program=program, title="Selected project", slug="selected-project", is_published=True,
            show_on_homepage=True, cover_path="assets/images/project.png")
        self.place(project, 7)
        self.assertEqual(self.slides()[7]["title"], "Original 7")
        program.is_published = True
        program.save()
        self.assertEqual(self.slides()[7]["url"], project.get_absolute_url())
        project.is_published = False
        project.save()
        self.assertEqual(self.slides()[7]["title"], "Original 7")

    def test_program_project_publication_and_event_use_individual_destinations(self):
        program = self.program(show_on_homepage=True)
        project = models.ResearchProject.objects.create(
            program=program, title="Selected project", slug="selected-project", is_published=True,
            show_on_homepage=True, cover_path="assets/images/project.png")
        publication = models.Publication.objects.create(
            title="Research report", slug="research-report", publication_type="Report", is_published=True,
            show_on_homepage=True, cover_image="assets/images/report.png")
        event = self.event(show_on_homepage=True)
        for position, item in zip((3, 5, 6, 7), (program, project, publication, event)):
            self.place(item, position)
        result = self.slides()
        self.assertEqual(result[3]["url"], program.get_absolute_url())
        self.assertEqual(result[5]["url"], project.get_absolute_url())
        self.assertEqual(result[6]["url"], "/publication.php?slug=research-report")
        self.assertEqual(result[7]["url"], f"/events.php#event-{event.pk}")
        self.assertEqual(result[3]["src"], "/static/assets/images/program.png")
        self.assertEqual(result[5]["src"], "/static/assets/images/project.png")
        self.assertEqual(result[6]["src"], "/static/assets/images/report.png")

    def test_single_program_image_priority_and_existing_image_fallbacks(self):
        program = self.program(show_on_homepage=True, homepage_image="homepage/selected.png",
                               homepage_image_path="assets/images/ignored.png")
        event = self.event(show_on_homepage=True, homepage_image_path="", image="events/existing.png")
        self.place(program, 7)
        self.place(event, 8)
        result = self.slides()
        self.assertEqual(result[7]["src"], "/static/assets/images/program.png")
        self.assertEqual(result[8]["src"], "/media/events/existing.png")
        program.cover_path = ""
        program.save()
        self.assertEqual(self.slides()[7]["src"], "/media/homepage/selected.png")
        program.cover = "research/programs/new-image.png"
        program.save()
        self.assertEqual(self.slides()[7]["src"], "/media/research/programs/new-image.png")

    def test_missing_image_disabled_flyer_or_unknown_target_restores_original(self):
        self.place(self.opportunity(show_on_homepage=True, homepage_image_path=""), 3)
        self.place(self.flyer("opportunities", is_active=False), 5)
        program = self.program(cover_path="")
        project = models.ResearchProject.objects.create(program=program, title="Project without an image",
            slug="no-project-image", is_published=True, show_on_homepage=True)
        self.place(project, 6)
        self.place(models.ContentBlock.objects.create(key="private", page="system", label="Private", value="secret"), 7)
        self.assertTrue(all(slide["title"].startswith("Original") for slide in build_homepage_slides()))

    def test_unsafe_image_and_link_values_do_not_reach_browser(self):
        self.place(self.flyer(title="Invalid image", image_path="javascript:alert(1)"), 3)
        self.place(self.flyer(title="Invalid link", link="javascript:alert(1)"), 5)
        self.place(self.opportunity(show_on_homepage=True, homepage_image_path="tel:12345"), 7)
        result = self.slides()
        self.assertEqual(result[3]["title"], "Original 3")
        self.assertEqual(result[5]["title"], "Invalid link")
        self.assertEqual(result[5]["url"], "")
        self.assertEqual(result[7]["title"], "Original 7")

    def test_eligible_replacement_can_render_without_original_fixture(self):
        models.HeroSlide.objects.all().delete()
        item = self.opportunity(show_on_homepage=True)
        self.place(item, 3)
        result = build_homepage_slides()
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["slot"], 3)
        self.assertEqual(result[0]["title"], item.title)
        item.is_published = False
        item.save()
        self.assertEqual(build_homepage_slides(), [])

    def test_missing_original_never_causes_an_extra_append(self):
        self.originals[2].is_active = False
        self.originals[2].save()
        self.originals[4].image_path = ""
        self.originals[4].save()
        self.originals[9].delete()
        self.opportunity(show_on_homepage=True)
        self.assertEqual([slide["slot"] for slide in build_homepage_slides()], [1, 3, 5, 6, 7, 8])

    def test_public_hero_endpoint_returns_fixed_positions_and_no_drafts(self):
        self.place(self.flyer("opportunities"), 3)
        self.place(self.opportunity(show_on_homepage=True), 7)
        self.place(self.opportunity(slug="draft", is_published=False, show_on_homepage=True), 8)
        response = self.client.get("/api/hero/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), build_homepage_slides())
        self.assertEqual(len(response.json()), 9)
        self.assertEqual(response.json()[7]["title"], "Original 8")

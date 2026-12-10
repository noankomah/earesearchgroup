"""Fixed homepage defaults preserve the original nine slides and editorial choices."""
import importlib
import io
from types import SimpleNamespace

from django.contrib.contenttypes.models import ContentType
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.loader import MigrationLoader
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from .homepage_setup import (
    HOMEPAGE_MARKER, HOMEPAGE_SLOTS_MARKER, ORIGINAL_SLIDES,
    REPLACEABLE_POSITIONS, setup_homepage_defaults, setup_homepage_slots,
)
from .models import ContentBlock, HeroSlide, HomepagePlacement, Opportunity


class HomepageSetupTests(TestCase):
    def mark_seeded(self):
        ContentBlock.objects.create(key="system-initial-content-seeded", page="system",
            label="Initial content seeded", value="1")

    def original_slides(self):
        return [HeroSlide.objects.create(title=f"Original {number}",
            image_path=("/static/" if number % 2 else "") + path,
            position=position, order=number - 1, is_active=number not in REPLACEABLE_POSITIONS)
            for number, (path, position) in enumerate(ORIGINAL_SLIDES, 1)]

    def opportunity(self, number, **extra):
        values = {"title": f"Scholarship {number}", "slug": f"scholarship-{number}",
            "category": "Scholarship", "show_on_homepage": True,
            "homepage_image_path": f"assets/scholarship-{number}.png"}
        values.update(extra)
        return Opportunity.objects.create(**values)

    def run_slot_migration(self):
        migration = importlib.import_module("website.migrations.0009_fixed_homepage_defaults")
        apps = MigrationLoader(connection).project_state([("website", "0008_homepage_slots")]).apps
        migration.configure_homepage_slots(apps, SimpleNamespace(connection=connection))

    def test_migration_waits_for_seed_then_fresh_site_has_nine_fallbacks(self):
        self.run_slot_migration()
        self.assertFalse(HeroSlide.objects.exists())
        self.assertFalse(ContentBlock.objects.filter(key=HOMEPAGE_SLOTS_MARKER).exists())
        call_command("seed_site", stdout=io.StringIO())
        photos = HeroSlide.objects.filter(category="photo")
        self.assertEqual(photos.count(), 9)
        self.assertEqual(photos.filter(is_active=True).count(), 9)
        self.assertEqual(set(photos.values_list("original_position", flat=True)), set(range(1, 10)))
        self.assertEqual({row.position: row.content_object.category
            for row in HomepagePlacement.objects.all()}, {3: "opportunities", 5: "programs", 6: "events"})
        self.assertEqual(ContentBlock.objects.get(key="footer-image-001").value,
            "assets/images/earg-logo.png")

    def test_original_path_variants_receive_positions_and_removed_photos_are_restored(self):
        self.mark_seeded()
        originals = self.original_slides()
        self.assertTrue(setup_homepage_slots())
        self.assertEqual(HeroSlide.objects.filter(category="photo").count(), 9)
        for number, original in enumerate(originals, 1):
            original.refresh_from_db()
            self.assertEqual(original.original_position, number)
            self.assertTrue(original.is_active)
        self.assertFalse(HomepagePlacement.objects.exists())

    def test_missing_originals_are_recreated_only_during_first_slot_setup(self):
        self.mark_seeded()
        setup_homepage_slots()
        self.assertEqual(HeroSlide.objects.count(), 9)
        original = HeroSlide.objects.get(original_position=4)
        original.delete()
        self.assertFalse(setup_homepage_slots())
        self.assertFalse(HeroSlide.objects.filter(original_position=4).exists())

    def test_existing_uploads_and_unrelated_photos_are_preserved(self):
        self.mark_seeded()
        originals = self.original_slides()
        uploaded = originals[2]
        uploaded.image = "hero/my-approved-replacement.png"
        uploaded.save()
        external = HeroSlide.objects.create(title="Custom photograph", is_active=False,
            image_path="https://example.org/assets/images/hero_images/image3.jpg")
        footer = ContentBlock.objects.create(key="footer-image-001", page="footer", label="Our logo",
            kind="image", value="assets/images/ea-logo-round-footer.png", image="content/custom-logo.png")
        setup_homepage_defaults()
        setup_homepage_slots()
        uploaded.refresh_from_db()
        external.refresh_from_db()
        footer.refresh_from_db()
        self.assertEqual(uploaded.original_position, 3)
        self.assertEqual(uploaded.image.name, "hero/my-approved-replacement.png")
        self.assertFalse(uploaded.is_active)
        self.assertIsNone(external.original_position)
        self.assertFalse(external.is_active)
        self.assertEqual(footer.image.name, "content/custom-logo.png")
        self.assertEqual(footer.value, "assets/images/ea-logo-round-footer.png")
        self.assertEqual(footer.label, "Our logo")
        self.assertEqual(HeroSlide.objects.filter(category="photo").count(), 10)

    def test_original_title_and_order_identify_upload_with_replaced_path(self):
        self.mark_seeded()
        uploaded = HeroSlide.objects.create(title="Homepage slide 2", order=1,
            image="hero/custom-logo.png", image_path="", is_active=True)
        setup_homepage_slots()
        uploaded.refresh_from_db()
        self.assertEqual(uploaded.original_position, 2)
        self.assertEqual(uploaded.image.name, "hero/custom-logo.png")
        self.assertEqual(HeroSlide.objects.filter(category="photo").count(), 9)

    def test_inactive_category_and_custom_footer_are_not_overwritten(self):
        self.mark_seeded()
        footer = ContentBlock.objects.create(key="footer-image-001", page="footer", label="Approved branding",
            kind="image", value="https://example.org/our-logo.png")
        custom = HeroSlide.objects.create(title="Our programs flyer", category="programs",
            image_path="assets/custom-programs.png", is_active=False, order=4)
        setup_homepage_defaults()
        setup_homepage_slots()
        custom.refresh_from_db()
        footer.refresh_from_db()
        self.assertFalse(custom.is_active)
        self.assertEqual(custom.image_path, "assets/custom-programs.png")
        self.assertEqual(footer.value, "https://example.org/our-logo.png")
        self.assertEqual(HeroSlide.objects.filter(category="programs").count(), 1)
        self.assertNotIn(custom.pk, [placement.object_id for placement in
            HomepagePlacement.objects.filter(content_type=ContentType.objects.get_for_model(HeroSlide))])

    def test_legacy_specific_selections_take_priority_and_overflow_stays_unplaced(self):
        self.mark_seeded()
        setup_homepage_defaults()
        selections = [self.opportunity(number) for number in range(6)]
        # Equal timestamps exercise stable model/pk tie-breaking rather than relying
        # on platform clock precision. Draft selections remain drafts after upgrade.
        Opportunity.objects.update(created_at=timezone.now())
        setup_homepage_slots()
        self.assertEqual(list(HomepagePlacement.objects.order_by("position").values_list(
            "position", "object_id")), list(zip(REPLACEABLE_POSITIONS, [item.pk for item in reversed(selections[1:])])))
        self.assertEqual(Opportunity.objects.filter(show_on_homepage=True).count(), 6)
        self.assertEqual(Opportunity.objects.filter(is_published=True).count(), 0)
        self.assertEqual(HomepagePlacement.objects.count(), 5)
        self.assertEqual(HeroSlide.objects.filter(category="photo").count(), 9)

    def test_categories_use_free_positions_when_specific_selection_occupies_preference(self):
        self.mark_seeded()
        setup_homepage_defaults()
        specific = self.opportunity(1)
        setup_homepage_slots()
        self.assertEqual(HomepagePlacement.objects.get(position=3).content_object, specific)
        self.assertEqual({placement.position: placement.content_object.category
            for placement in HomepagePlacement.objects.exclude(position=3)},
            {5: "opportunities", 6: "programs", 7: "events"})

    def test_preexisting_placement_and_disabled_protected_photos_are_preserved(self):
        self.mark_seeded()
        originals = self.original_slides()
        protected = originals[0]
        protected.is_active = False
        protected.save()
        setup_homepage_defaults()
        specific = self.opportunity(1)
        placement = HomepagePlacement.objects.create(position=8,
            content_type=ContentType.objects.get_for_model(specific), object_id=specific.pk)
        setup_homepage_slots()
        placement.refresh_from_db()
        protected.refresh_from_db()
        self.assertEqual(placement.position, 8)
        self.assertEqual(placement.content_object, specific)
        self.assertFalse(protected.is_active)
        self.assertEqual(HomepagePlacement.objects.count(), 4)
        self.assertFalse(HomepagePlacement.objects.filter(position__in=(1, 2, 4, 9)).exists())

    def test_existing_placement_and_later_editor_choices_survive_reseeding(self):
        call_command("seed_site", stdout=io.StringIO())
        event = HeroSlide.objects.get(category="events")
        HomepagePlacement.objects.filter(position=6).delete()
        event.delete()
        opportunities = HeroSlide.objects.get(category="opportunities")
        opportunities.is_active = False
        opportunities.save()
        original = HeroSlide.objects.get(original_position=3)
        original.is_active = False
        original.save()
        HeroSlide.objects.filter(original_position=8).delete()
        footer = ContentBlock.objects.get(key="footer-image-001")
        footer.value = "assets/images/ea-logo-round-footer.png"
        footer.save()
        before_placements = list(HomepagePlacement.objects.values_list("position", "object_id"))
        before_count = HeroSlide.objects.count()
        call_command("seed_site", stdout=io.StringIO())
        self.assertFalse(setup_homepage_defaults())
        self.assertFalse(setup_homepage_slots())
        self.assertEqual(HeroSlide.objects.count(), before_count)
        self.assertEqual(list(HomepagePlacement.objects.values_list("position", "object_id")), before_placements)
        self.assertFalse(HeroSlide.objects.filter(category="events").exists())
        self.assertFalse(HeroSlide.objects.filter(original_position=8).exists())
        original.refresh_from_db()
        opportunities.refresh_from_db()
        footer.refresh_from_db()
        self.assertFalse(original.is_active)
        self.assertFalse(opportunities.is_active)
        self.assertEqual(footer.value, "assets/images/ea-logo-round-footer.png")

    def test_historical_slot_function_is_idempotent(self):
        self.mark_seeded()
        setup_homepage_defaults()
        specific = self.opportunity(1)
        self.run_slot_migration()
        self.assertEqual(HomepagePlacement.objects.get(position=3).object_id, specific.pk)
        HeroSlide.objects.filter(original_position=7).delete()
        HomepagePlacement.objects.filter(position=3).delete()
        self.run_slot_migration()
        self.assertFalse(HeroSlide.objects.filter(original_position=7).exists())
        self.assertFalse(HomepagePlacement.objects.filter(position=3).exists())
        self.assertEqual(HeroSlide.objects.filter(original_position__isnull=False).count(), 8)


class HistoricalHomepageUpgradeTests(TransactionTestCase):
    """Exercise the actual 0007-to-0009 database upgrade, not only current models."""

    def migrate_homepage_to(self, migration):
        # Moving back along the homepage branch leaves the independent partner
        # branch applied. Include it in the historical state so model fields
        # agree with the database schema (including Opportunity.is_latest).
        targets = [
            ("website", migration),
            ("website", "0005_partner_navigation"),
        ]
        executor = MigrationExecutor(connection)
        executor.migrate(targets)
        return executor.loader.project_state(targets).apps

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

    def test_0007_upgrade_restores_nine_originals_and_places_selected_content_first(self):
        apps = self.migrate_homepage_to("0007_homepage_defaults")
        Block = apps.get_model("website", "ContentBlock")
        Hero = apps.get_model("website", "HeroSlide")
        Opportunity = apps.get_model("website", "Opportunity")
        for key in ("system-initial-content-seeded", HOMEPAGE_MARKER):
            Block.objects.create(key=key, page="system", label=key, value="1")
        originals = [Hero.objects.create(title=f"Homepage slide {number}",
            image_path=path, position=position, order=number - 1,
            is_active=number not in REPLACEABLE_POSITIONS)
            for number, (path, position) in enumerate(ORIGINAL_SLIDES, 1)]
        originals[0].image = "hero/approved-opening-logo.jpg"
        originals[0].save()
        footer = Block.objects.create(key="footer-image-001", page="footer", label="Approved logo",
            value="assets/custom-footer.png", image="content/custom-footer.png")
        for category in ("opportunities", "programs", "events"):
            Hero.objects.create(title=category, category=category, image_path=f"assets/{category}.png")
        specific = Opportunity.objects.create(title="Selected scholarship", slug="selected-scholarship",
            category="Scholarship", show_on_homepage=True, homepage_image_path="assets/scholarship.png")
        self.assertEqual(Hero.objects.filter(category="photo", is_active=False).count(), 5)

        apps = self.migrate_homepage_to("0009_fixed_homepage_defaults")
        Hero = apps.get_model("website", "HeroSlide")
        Placement = apps.get_model("website", "HomepagePlacement")
        Block = apps.get_model("website", "ContentBlock")
        self.assertEqual(Hero.objects.filter(category="photo", is_active=True).count(), 9)
        self.assertEqual(set(Hero.objects.filter(category="photo").values_list("original_position", flat=True)),
            set(range(1, 10)))
        self.assertEqual(Hero.objects.get(original_position=1).image.name, "hero/approved-opening-logo.jpg")
        self.assertEqual(Block.objects.get(pk=footer.pk).image.name, "content/custom-footer.png")
        self.assertEqual(Placement.objects.get(position=3).object_id, specific.pk)
        self.assertEqual(Placement.objects.count(), 4)
        self.assertFalse(Placement.objects.filter(position__in=(1, 2, 4, 9)).exists())

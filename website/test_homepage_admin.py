"""Django admin exposes and enforces fixed homepage replacement positions."""
from unittest.mock import patch

from django.contrib.auth.models import User
from django.contrib.messages import get_messages
from django.test import TestCase, override_settings
from django.urls import reverse

from . import models
from .homepage_positions import HomepagePositionError, assign_homepage_position, placement_position


@override_settings(SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False)
class HomepageAdminTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.administrator = User.objects.create_superuser("homepage-admin", "admin@example.org", "test-only-password")
        cls.original = models.HeroSlide.objects.create(title="Original first image", original_position=1,
            image_path="assets/images/original-first.jpg")
        cls.hero = models.HeroSlide.objects.create(title="Custom flyer", image_path="assets/images/custom-flyer.png")
        cls.opportunity = models.Opportunity.objects.create(title="Scholarship", slug="scholarship",
            category="Scholarship", is_published=True, homepage_image_path="assets/images/scholarship.png")

    def setUp(self):
        self.client.force_login(self.administrator)

    def change_url(self, item):
        return reverse(f"admin:website_{item._meta.model_name}_change", args=[item.pk])

    def hero_data(self, item=None, **changes):
        item = item or self.hero
        values = {"title": item.title, "image_path": item.image_path, "position": item.position,
                  "order": item.order, "category": item.category, "is_active": "on",
                  "homepage_position": "", "_save": "Save"}
        values.update(changes)
        return values

    def opportunity_data(self, **changes):
        values = {"title": self.opportunity.title, "slug": self.opportunity.slug,
                  "category": self.opportunity.category, "status": self.opportunity.status,
                  "is_published": "on", "homepage_image_path": self.opportunity.homepage_image_path,
                  "homepage_position": "", "_save": "Save"}
        values.update(changes)
        return values

    def test_hero_admin_can_save_move_and_clear_placement(self):
        url = self.change_url(self.hero)
        response = self.client.post(url, self.hero_data(homepage_position=3, title="Updated flyer", category="opportunities"))
        self.assertEqual(response.status_code, 302)
        self.hero.refresh_from_db()
        self.assertEqual(self.hero.title, "Updated flyer")
        self.assertEqual(self.hero.category, "opportunities")
        self.assertEqual(placement_position(self.hero), 3)
        response = self.client.post(url, self.hero_data(homepage_position=8))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(placement_position(self.hero), 8)
        self.assertEqual(models.HomepagePlacement.objects.count(), 1)
        response = self.client.post(url, self.hero_data(homepage_position=""))
        self.assertEqual(response.status_code, 302)
        self.assertIsNone(placement_position(self.hero))
        self.assertTrue(models.HeroSlide.objects.filter(pk=self.hero.pk, is_active=True).exists())

    def test_opportunity_admin_can_save_move_and_clear_placement(self):
        url = self.change_url(self.opportunity)
        response = self.client.post(url, self.opportunity_data(
            show_on_homepage="on", homepage_position=5, title="Selected scholarship"))
        self.assertEqual(response.status_code, 302)
        self.opportunity.refresh_from_db()
        self.assertEqual(self.opportunity.title, "Selected scholarship")
        self.assertTrue(self.opportunity.show_on_homepage)
        self.assertEqual(placement_position(self.opportunity), 5)
        response = self.client.post(url, self.opportunity_data(show_on_homepage="on", homepage_position=7))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(placement_position(self.opportunity), 7)
        self.assertEqual(models.HomepagePlacement.objects.count(), 1)
        response = self.client.post(url, self.opportunity_data(homepage_position=""))
        self.assertEqual(response.status_code, 302)
        self.opportunity.refresh_from_db()
        self.assertFalse(self.opportunity.show_on_homepage)
        self.assertTrue(self.opportunity.is_published)
        self.assertIsNone(placement_position(self.opportunity))

    def test_occupied_display_positions_shift_without_evicting_content(self):
        occupied = models.HeroSlide.objects.create(title="Existing selection", image_path="assets/images/existing.png")
        assign_homepage_position(occupied, 3)
        for item, data in (
            (self.hero, self.hero_data(homepage_position=3, title="Selected flyer")),
            (self.opportunity, self.opportunity_data(show_on_homepage="on", homepage_position=3, title="Selected scholarship")),
        ):
            with self.subTest(model=item._meta.model_name):
                response = self.client.post(self.change_url(item), data)
                self.assertEqual(response.status_code, 302)
                item.refresh_from_db()
                self.assertEqual(item.title, data["title"])
                self.assertEqual(placement_position(item), 3)
        self.assertEqual(placement_position(occupied), 5)
        self.assertEqual(models.HomepagePlacement.objects.count(), 3)

    def test_original_admin_form_allows_reordering_and_preserves_fallback(self):
        response = self.client.get(self.change_url(self.original))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["adminform"].form.fields["homepage_position"].disabled)
        self.assertFalse(response.context["has_delete_permission"])
        delete_url = reverse("admin:website_heroslide_delete", args=[self.original.pk])
        self.assertEqual(self.client.get(delete_url).status_code, 403)
        self.assertEqual(self.client.post(delete_url, {"post": "yes"}).status_code, 403)
        self.assertTrue(models.HeroSlide.objects.filter(pk=self.original.pk, original_position=1).exists())
        response = self.client.post(self.change_url(self.original),
            self.hero_data(self.original, homepage_position=3, title="Original retained"))
        self.assertEqual(response.status_code, 302)
        self.original.refresh_from_db()
        self.assertEqual(self.original.original_position, 1)
        self.assertEqual(placement_position(self.original), 3)

    def test_race_after_validation_rolls_back_content_and_preserves_previous_placement(self):
        self.opportunity.show_on_homepage = True
        self.opportunity.save()
        assign_homepage_position(self.hero, 7)
        assign_homepage_position(self.opportunity, 8)
        for item, data, previous_position in (
            (self.hero, self.hero_data(homepage_position=5, title="Must roll back"), 7),
            (self.opportunity, self.opportunity_data(show_on_homepage="on", homepage_position=5,
                                                    title="Must roll back"), 8),
        ):
            with self.subTest(model=item._meta.model_name):
                previous_title = item.title
                with patch("website.homepage_positions.assign_homepage_position",
                           side_effect=HomepagePositionError("Another editor took this position.")):
                    response = self.client.post(self.change_url(item), data)
                self.assertEqual(response.status_code, 302)
                self.assertEqual(response.url, self.change_url(item))
                self.assertTrue(any("changes were not saved" in str(message)
                                    for message in get_messages(response.wsgi_request)))
                item.refresh_from_db()
                self.assertEqual(item.title, previous_title)
                self.assertEqual(placement_position(item), previous_position)
        self.assertFalse(models.HomepagePlacement.objects.filter(position=5).exists())
        self.assertTrue(self.opportunity.show_on_homepage)

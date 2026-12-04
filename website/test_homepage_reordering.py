"""The nine image identities move by insertion, including occupied positions."""
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from . import models
from .forms import HeroSlideForm, OpportunityForm
from .homepage_positions import (
    DISPLAY_POSITIONS, REPLACEABLE_POSITIONS, HomepagePositionError,
    assign_homepage_position, clear_homepage_position, placement_position,
    slideshow_order, validate_position,
)


class HomepageReorderingTests(TestCase):
    def setUp(self):
        self.originals = {
            number: models.HeroSlide.objects.create(title=f"Original {number}", original_position=number,
                image_path=f"assets/images/original-{number}.png")
            for number in DISPLAY_POSITIONS
        }

    def flyer(self, number):
        return models.Opportunity.objects.create(title=f"Flyer {number}", slug=f"flyer-{number}",
            homepage_image_path="assets/images/flyer.png", show_on_homepage=True, is_published=True)

    def test_seven_to_one_shifts_one_through_six_right(self):
        assign_homepage_position(self.originals[7], 1)
        self.assertEqual(slideshow_order(), [7, 1, 2, 3, 4, 5, 6, 8, 9])
        self.assertEqual(placement_position(self.originals[7]), 1)
        self.assertEqual(placement_position(self.originals[1]), 2)
        self.assertEqual(placement_position(self.originals[6]), 7)
        self.assertEqual(models.HomepagePlacement.objects.count(), 0)

    def test_one_to_seven_shifts_two_through_seven_left(self):
        assign_homepage_position(self.originals[1], 7)
        self.assertEqual(slideshow_order(), [2, 3, 4, 5, 6, 7, 1, 8, 9])
        self.assertEqual(placement_position(self.originals[2]), 1)
        self.assertEqual(placement_position(self.originals[1]), 7)
        self.originals[1].refresh_from_db()
        self.assertEqual(self.originals[1].original_position, 1)

    def test_previously_protected_positions_accept_new_flyers(self):
        flyer = self.flyer(1)
        for position in (1, 2, 4, 9):
            with self.subTest(position=position):
                self.assertEqual(validate_position(flyer, position), position)
                assign_homepage_position(flyer, position)
                self.assertEqual(placement_position(flyer), position)
                self.assertEqual(len(slideshow_order()), 9)
                self.assertEqual(set(slideshow_order()), set(DISPLAY_POSITIONS))
        self.assertEqual(models.HomepagePlacement.objects.count(), 1)

    def test_moving_to_occupied_position_shifts_existing_selection_without_eviction(self):
        first, second = self.flyer(1), self.flyer(2)
        assign_homepage_position(first, 3)
        assign_homepage_position(second, 7)
        first_anchor = models.HomepagePlacement.objects.get(object_id=first.pk).position
        second_anchor = models.HomepagePlacement.objects.get(object_id=second.pk).position
        assign_homepage_position(second, 3)
        self.assertEqual(placement_position(second), 3)
        self.assertEqual(placement_position(first), 4)
        self.assertEqual(models.HomepagePlacement.objects.get(object_id=first.pk).position, first_anchor)
        self.assertEqual(models.HomepagePlacement.objects.get(object_id=second.pk).position, second_anchor)
        self.assertEqual(models.HomepagePlacement.objects.count(), 2)

    def test_new_flyer_uses_free_anchor_and_inserts_at_occupied_display_position(self):
        first, second = self.flyer(1), self.flyer(2)
        assign_homepage_position(first, 3)
        assign_homepage_position(second, 3)
        self.assertEqual(placement_position(second), 3)
        self.assertEqual(placement_position(first), 4)
        self.assertEqual(slideshow_order(), [1, 2, 5, 3, 4, 6, 7, 8, 9])
        self.assertEqual(set(models.HomepagePlacement.objects.values_list("position", flat=True)), {3, 5})

    def test_new_flyer_prefers_the_free_anchor_already_at_target(self):
        flyer = self.flyer(1)
        assign_homepage_position(flyer, 7)
        self.assertEqual(slideshow_order(), list(DISPLAY_POSITIONS))
        self.assertEqual(models.HomepagePlacement.objects.get(object_id=flyer.pk).position, 7)

    def test_new_flyer_at_occupied_six_uses_later_fallback_and_pushes_existing_right(self):
        first, second = self.flyer(1), self.flyer(2)
        assign_homepage_position(first, 6)
        assign_homepage_position(second, 6)
        self.assertEqual(placement_position(second), 6)
        self.assertEqual(placement_position(first), 7)
        self.assertEqual(models.HomepagePlacement.objects.get(object_id=second.pk).position, 7)
        self.assertEqual(slideshow_order(), [1, 2, 3, 4, 5, 7, 6, 8, 9])

    def test_new_flyer_at_end_uses_closest_free_fallback_before_target(self):
        flyer = self.flyer(1)
        assign_homepage_position(flyer, 9)
        self.assertEqual(placement_position(flyer), 9)
        self.assertEqual(models.HomepagePlacement.objects.get(object_id=flyer.pk).position, 8)
        self.assertEqual(slideshow_order(), [1, 2, 3, 4, 5, 6, 7, 9, 8])

    def test_capacity_error_preserves_all_five_selections_and_order(self):
        flyers = [self.flyer(number) for number in range(1, 7)]
        for flyer, position in zip(flyers, REPLACEABLE_POSITIONS):
            assign_homepage_position(flyer, position)
        before = slideshow_order()
        with self.assertRaisesMessage(HomepagePositionError, "five flyer spaces"):
            assign_homepage_position(flyers[-1], 1)
        with self.assertRaises(HomepagePositionError):
            validate_position(flyers[-1], 9)
        self.assertEqual(models.HomepagePlacement.objects.count(), 5)
        self.assertEqual(slideshow_order(), before)
        self.assertIsNone(placement_position(flyers[-1]))
        # Existing flyers and original images remain movable even at capacity.
        assign_homepage_position(flyers[0], 9)
        self.assertEqual(placement_position(flyers[0]), 9)
        assign_homepage_position(self.originals[1], 8)
        self.assertEqual(placement_position(self.originals[1]), 8)
        self.assertEqual(models.HomepagePlacement.objects.count(), 5)

    def test_remove_restores_the_fallback_at_its_current_display_position(self):
        flyer = self.flyer(1)
        assign_homepage_position(flyer, 1)
        before = slideshow_order()
        anchor = models.HomepagePlacement.objects.get(object_id=flyer.pk).position
        clear_homepage_position(flyer)
        self.assertIsNone(placement_position(flyer))
        self.assertEqual(slideshow_order(), before)
        self.assertEqual(placement_position(self.originals[anchor]), 1)
        self.assertEqual(models.HomepagePlacement.objects.count(), 0)
        with self.assertRaises(HomepagePositionError):
            clear_homepage_position(self.originals[anchor])

    def test_transaction_rollback_restores_both_order_and_new_placement(self):
        flyer = self.flyer(1)
        with self.assertRaisesMessage(RuntimeError, "undo all"):
            with transaction.atomic():
                assign_homepage_position(self.originals[7], 1)
                assign_homepage_position(flyer, 2)
                raise RuntimeError("undo all")
        self.assertEqual(slideshow_order(), list(DISPLAY_POSITIONS))
        self.assertEqual(models.HomepagePlacement.objects.count(), 0)

    def test_same_position_is_idempotent_and_order_does_not_alias_stored_json(self):
        flyer = self.flyer(1)
        assign_homepage_position(flyer, 4)
        before = slideshow_order()
        assign_homepage_position(flyer, 4)
        self.assertEqual(slideshow_order(), before)
        before.reverse()
        self.assertNotEqual(slideshow_order(), before)
        self.assertEqual(models.HomepagePlacement.objects.count(), 1)

    def test_original_form_moves_instead_of_disabling_position(self):
        original = self.originals[7]
        form = HeroSlideForm(instance=original, data={"title": original.title,
            "image_path": original.image_path, "position": "center center", "homepage_position": 1})
        self.assertFalse(form.fields["homepage_position"].disabled)
        self.assertEqual([int(value) for value, _ in form.fields["homepage_position"].choices if value], list(DISPLAY_POSITIONS))
        self.assertTrue(form.is_valid(), form.errors)
        with transaction.atomic():
            form.save()
            form.save_homepage_position()
        self.assertEqual(placement_position(original), 1)
        self.assertEqual(models.HomepagePlacement.objects.count(), 0)

    def test_original_form_requires_position(self):
        original = self.originals[1]
        form = HeroSlideForm(instance=original, data={"title": original.title,
            "image_path": original.image_path, "position": "center center"})
        self.assertFalse(form.is_valid())
        self.assertIn("homepage_position", form.errors)

    def test_hidden_student_position_field_ignores_forged_value(self):
        flyer = self.flyer(1)
        assign_homepage_position(flyer, 3)
        form = OpportunityForm(instance=flyer, data={"title": flyer.title, "slug": flyer.slug,
            "category": "Scholarship", "status": "Open", "show_on_homepage": "on",
            "homepage_image_path": flyer.homepage_image_path, "homepage_position": 1})
        form.fields.pop("homepage_position")
        self.assertTrue(form.is_valid(), form.errors)
        before = slideshow_order()
        with transaction.atomic():
            form.save()
            form.save_homepage_position()
        self.assertEqual(slideshow_order(), before)
        self.assertEqual(placement_position(flyer), 3)

    def test_invalid_positions_do_not_change_state_or_assignments(self):
        flyer = self.flyer(1)
        for value in (0, 10, -1, True, 3.5, "3.5", "not a position", None, ""):
            with self.subTest(value=value), self.assertRaises(HomepagePositionError):
                assign_homepage_position(flyer, value)
        self.assertEqual(slideshow_order(), list(DISPLAY_POSITIONS))
        self.assertEqual(models.HomepagePlacement.objects.count(), 0)

    def test_state_rejects_invalid_permutations_and_non_singleton_identity(self):
        state = models.HomepageSlideshowState.objects.get(pk=1)
        for value in ([1] * 9, list(range(9)), list(range(1, 9)), [True] + list(range(2, 10)),
                      [1.0] + list(range(2, 10)), {"order": list(DISPLAY_POSITIONS)}):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                state.order = value
                state.save()
        with self.assertRaises(ValidationError):
            models.HomepageSlideshowState.objects.create(pk=2)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                models.HomepageSlideshowState.objects.bulk_create([models.HomepageSlideshowState(pk=2)])
        self.assertEqual(slideshow_order(), list(DISPLAY_POSITIONS))

    def test_missing_or_malformed_state_read_has_no_setup_side_effects(self):
        models.HomepageSlideshowState.objects.all().delete()
        self.assertEqual(slideshow_order(), list(DISPLAY_POSITIONS))
        self.assertFalse(models.HomepageSlideshowState.objects.exists())
        state = models.HomepageSlideshowState.objects.create()
        models.HomepageSlideshowState.objects.filter(pk=state.pk).update(order=[1, 1])
        self.assertEqual(slideshow_order(), list(DISPLAY_POSITIONS))
        self.assertEqual(models.HomepageSlideshowState.objects.get(pk=1).order, [1, 1])
        assign_homepage_position(self.originals[9], 1)
        self.assertEqual(slideshow_order(), [9, 1, 2, 3, 4, 5, 6, 7, 8])

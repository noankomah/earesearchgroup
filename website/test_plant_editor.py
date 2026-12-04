"""Plant entry stays compact while retaining old links and local-name data."""
import io
from django.core.files.uploadedfile import SimpleUploadedFile
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.test import SimpleTestCase, TestCase, override_settings
from PIL import Image
from .plant_languages import GHANA_LANGUAGE_NAMES, LocalNameFormSet, parse_local_names, serialize_local_names
from .program_forms import PlantForm, PlantImageForm
from .program_models import Program, ResearchProject, Plant, PlantImage, PlantRevision


def rows_data(rows, initial=0):
    data = {"localnames-TOTAL_FORMS": len(rows), "localnames-INITIAL_FORMS": initial, "localnames-MIN_NUM_FORMS": 0, "localnames-MAX_NUM_FORMS": 50}
    for index, row in enumerate(rows):
        data.update({f"localnames-{index}-{field}": value for field, value in row.items()})
    return data


class PlantLanguageRowsTests(SimpleTestCase):
    def test_catalog_includes_major_languages_and_less_common_ghana_languages(self):
        self.assertGreater(len(GHANA_LANGUAGE_NAMES), 70)
        for name in ("Asante Twi", "Akuapem Twi", "Fante", "Ga", "Dangme", "Ewe", "Dagbani", "Konkomba", "Avatime", "Tafi", "Buli", "Dagaare", "Nafanan"):
            self.assertIn(name, GHANA_LANGUAGE_NAMES)

    def test_new_rows_serialize_as_searchable_language_and_name(self):
        forms = LocalNameFormSet(rows_data([{"language": "Asante Twi", "name": "Nunum"}, {"language": "Ewe", "name": "A local name"}]))
        self.assertTrue(forms.is_valid(), forms.errors)
        self.assertEqual(serialize_local_names(forms), "Asante Twi: Nunum\nEwe: A local name")

    def test_other_language_accepts_a_dialect_outside_the_catalog(self):
        forms = LocalNameFormSet(rows_data([{"language": "__other__", "custom_language": "Community dialect", "name": "Recorded name"}]))
        self.assertTrue(forms.is_valid(), forms.errors)
        self.assertEqual(serialize_local_names(forms), "Community dialect: Recorded name")

    def test_untouched_free_text_and_unknown_language_formatting_are_preserved_exactly(self):
        original = "  Old free text, including a comment\n\nUnknown language :  old name\nTwi: Known name\n"
        initial = parse_local_names(original)
        forms = LocalNameFormSet(rows_data(initial, len(initial)), initial=initial)
        self.assertTrue(forms.is_valid(), forms.errors)
        self.assertEqual(serialize_local_names(forms), original)

    def test_legacy_rows_remain_when_a_new_language_is_added(self):
        original = "Old free text\nA dialect: Old name"
        initial = parse_local_names(original)
        rows = list(initial) + [{"language": "Ga", "name": "New name"}]
        forms = LocalNameFormSet(rows_data(rows, len(initial)), initial=initial)
        self.assertTrue(forms.is_valid(), forms.errors)
        self.assertEqual(serialize_local_names(forms), original + "\nGa: New name")

    def test_incomplete_legacy_lines_survive_while_another_name_is_added(self):
        original = "Twi:\n: Name without label"
        initial = parse_local_names(original)
        forms = LocalNameFormSet(rows_data(list(initial) + [{"language": "Ewe", "name": "Added"}], len(initial)), initial=initial)
        self.assertTrue(forms.is_valid(), forms.errors)
        self.assertEqual(serialize_local_names(forms), original + "\nEwe: Added")

    def test_local_name_requires_a_language_and_language_requires_a_name(self):
        for row in ({"name": "Name only"}, {"language": "Ga"}, {"language": "__other__", "name": "Unknown"}):
            with self.subTest(row=row):
                self.assertFalse(LocalNameFormSet(rows_data([row])).is_valid())

    def test_blank_optional_rows_are_ignored(self):
        forms = LocalNameFormSet(rows_data([{}, {"language": "Ga", "name": "One name"}, {}]))
        self.assertTrue(forms.is_valid(), forms.errors)
        self.assertEqual(serialize_local_names(forms), "Ga: One name")

    def test_marking_a_row_for_deletion_removes_just_that_name(self):
        initial = parse_local_names("Twi: Original\nGa: Retained")
        rows = [dict(initial[0], DELETE="on"), initial[1]]
        forms = LocalNameFormSet(rows_data(rows, 2), initial=initial)
        self.assertTrue(forms.is_valid(), forms.errors)
        self.assertEqual(serialize_local_names(forms), "Ga: Retained")

    def test_excessive_form_count_is_bounded_before_constructing_forms(self):
        forms = LocalNameFormSet(rows_data([{}] * 51))
        self.assertFalse(forms.is_valid())
        self.assertEqual(len(forms.forms), 50)


class CompactPlantFormTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.program = Program.objects.create(title="Community Research", slug="community-research")
        cls.project = ResearchProject.objects.create(program=cls.program, title="Plant repository", slug="plant-repository", kind=ResearchProject.PLANT_REPOSITORY)
        cls.other_project = ResearchProject.objects.create(program=cls.program, title="Other repository", slug="other-repository", kind=ResearchProject.PLANT_REPOSITORY)

    def form(self, instance=None, **data):
        values = {"project": self.project.pk, "common_name": "Neem", "botanical_name": "Azadirachta indica", "order": 0}
        values.update(data)
        return PlantForm(values, instance=instance or Plant(project=self.project), projects=ResearchProject.objects.all())

    def test_entry_exposes_botanical_fields_without_url_or_access_controls(self):
        form = self.form()
        for field in ("slug", "local_names", "owner", "editor_group", "is_published"):
            self.assertNotIn(field, form.fields)
        self.assertEqual(form.fields["project"].widget.input_type, "hidden")

    def test_new_slug_is_automatic_and_ignores_a_posted_slug(self):
        form = self.form(slug="chosen-technical-link")
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.ensure_slug(), "neem")

    def test_duplicate_names_receive_a_unique_link_in_the_same_repository(self):
        Plant.objects.create(project=self.project, common_name="Existing Neem", slug="neem")
        form = self.form()
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.ensure_slug(), "neem-2")

    def test_slug_is_rechecked_inside_the_save_transaction(self):
        form = self.form()
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.instance.slug, "neem")
        # A second request can take the provisional value before the project
        # lock is obtained. The save hook must calculate its choice again.
        Plant.objects.create(project=self.project, common_name="Other Neem", slug="neem")
        self.assertEqual(form.ensure_slug(), "neem-2")

    def test_existing_slug_stays_stable_when_the_common_name_changes(self):
        plant = Plant.objects.create(project=self.project, common_name="Old name", slug="a-link-already-shared")
        form = self.form(instance=plant, common_name="Updated common name", slug="attempted-change")
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.ensure_slug(), "a-link-already-shared")

    def test_hidden_project_cannot_be_changed_by_overposting(self):
        form = self.form(project=self.other_project.pk)
        self.assertFalse(form.is_valid())
        self.assertIn("project", form.errors)

    def test_blank_optional_order_retains_the_existing_value(self):
        plant = Plant.objects.create(project=self.project, common_name="Retained", slug="retained", order=7)
        form = self.form(instance=plant, order="")
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["order"], 7)

    def test_legacy_single_image_form_converts_the_upload_before_model_validation(self):
        output = io.BytesIO()
        Image.new("RGB", (8, 8), "green").save(output, "PNG")
        upload = SimpleUploadedFile("test.png", output.getvalue(), content_type="image/png")
        plant = Plant.objects.create(project=self.project, common_name="Image plant", slug="image-plant")
        form = PlantImageForm({"order": 0}, {"image": upload}, instance=PlantImage(plant=plant))
        self.assertTrue(form.is_valid(), form.errors)
        self.assertTrue(form.cleaned_data["image"].name.endswith(".webp"))
        self.assertEqual(form.cleaned_data["image"].content_type, "image/webp")


@override_settings(SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False)
class PlantEditorTemplateTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user("plant-workspace-editor", is_superuser=True, is_staff=True)
        cls.program = Program.objects.create(title="Community Research", slug="community-research")
        cls.project = ResearchProject.objects.create(program=cls.program, title="Medicinal Plant Repository", slug="plant-repository", kind=ResearchProject.PLANT_REPOSITORY)
        cls.plant = Plant.objects.create(project=cls.project, common_name="Existing plant", slug="existing-plant", local_names="Twi: Live name")

    def setUp(self):
        self.client.force_login(self.user)

    def test_template_has_compact_optional_sections_and_no_technical_controls(self):
        response = self.client.get(reverse("team-plant-create", args=[self.project.pk]))
        self.assertEqual(response.status_code, 200)
        for field in ("slug", "owner", "editor_group", "is_published"):
            self.assertNotContains(response, f'name="{field}"')
        self.assertContains(response, 'name="common_name"')
        self.assertContains(response, 'name="botanical_name"')
        self.assertContains(response, '<summary>Local names')
        self.assertContains(response, '<summary>Family')
        self.assertContains(response, 'name="plant_images"')
        self.assertContains(response, 'type="file"', count=1)
        self.assertContains(response, reverse("team-project-home", args=[self.project.pk]))
        self.assertNotContains(response, 'class="plant-optional" open')

    def test_existing_image_metadata_is_hidden_and_preserved_in_the_form(self):
        image = PlantImage.objects.create(plant=self.plant, image_path="/static/reference.png", caption="Historical caption", alt_text="Historical description", credit="Original photographer", order=4)
        response = self.client.get(reverse("team-plant-edit", args=[self.plant.pk]))
        self.assertContains(response, f'src="{image.get_absolute_url()}"')
        self.assertContains(response, 'type="hidden" name="images-0-caption" value="Historical caption"')
        self.assertContains(response, 'type="hidden" name="images-0-credit" value="Original photographer"')
        self.assertContains(response, 'name="images-0-DELETE"')
        self.assertNotContains(response, '<label for="id_images-0-caption">')

    def test_pending_local_names_populate_language_rows_before_the_live_values(self):
        PlantRevision.objects.create(plant=self.plant, data={"local_names": "Ga: Pending name"})
        response = self.client.get(reverse("team-plant-edit", args=[self.plant.pk]))
        self.assertContains(response, 'value="Pending name"')
        self.assertNotContains(response, 'value="Live name"')
